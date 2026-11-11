"""Harvest works by journal ISSN with cursor paging, writing raw JSONL and a manifest.

For each journal: ``/works?filter=primary_location.source.issn:<ISSN-L>|<other ISSNs>`` plus a
date filter, ``per_page=100`` (OpenAlex's supported maximum), and ``cursor=*``, following
``meta.next_cursor`` until it is null. Each work is written as one JSON line, exactly as
OpenAlex returned it, to ``<raw>/works/<ISSN-L>/<run_id>.jsonl``. A manifest beside it records
the query, the counts, the cost and whether the harvest finished. Files are created
exclusively and never overwritten.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pyalex
import requests
from pyalex import Works

from commatlas import __version__
from commatlas.client import OpenAlexClient, OpenAlexError, StopHarvest
from commatlas.usage import credits_to_usd, utc_now

DEFAULT_PER_PAGE = 100
MAX_PER_PAGE = 200  # accepted by OpenAlex as deprecated legacy behaviour; 100 is supported


class RawDirUnavailable(RuntimeError):
    """data/raw is a symlink to a drive that is not mounted."""


def ensure_raw_dir(raw: Path) -> Path:
    """Create the raw directory, refusing to write through a dangling symlink."""
    raw = Path(raw)
    if raw.is_symlink() and not raw.exists():
        raise RawDirUnavailable(
            f"{raw} is a symlink to {os.readlink(raw)}, which does not exist. Mount the data "
            "drive (or fix the link) before harvesting."
        )
    raw.mkdir(parents=True, exist_ok=True)
    return raw


def date_filter(
    *, year: int | None = None, from_date: str | None = None, to_date: str | None = None
) -> dict[str, Any]:
    if year is not None and (from_date or to_date):
        raise ValueError("use either year or from_date/to_date, not both")
    if year is not None:
        return {"publication_year": year}
    filters: dict[str, Any] = {}
    if from_date:
        filters["from_publication_date"] = from_date
    if to_date:
        filters["to_publication_date"] = to_date
    return filters


def works_query(issns: Sequence[str], **dates: Any) -> Works:
    """A pyalex Works query for works whose primary location has any of these ISSNs."""
    if not issns:
        raise ValueError("at least one ISSN is needed")
    if len(issns) > 100:
        raise ValueError("OpenAlex allows at most 100 OR values in one filter")
    return Works().filter(
        primary_location={"source": {"issn": "|".join(issns)}}, **date_filter(**dates)
    )


def add_params(url: str, **params: Any) -> str:
    """Append query parameters to a URL that may already have some. ``cursor='*'`` stays as is."""
    sep = "&" if "?" in url else "?"
    return url + sep + urlencode(params, safe="*")


@dataclass
class HarvestResult:
    issn_l: str
    name: str
    run_id: str
    query_url: str
    per_page: int
    jsonl: str
    manifest: str
    started_utc: str
    finished_utc: str = ""
    pages: int = 0
    works: int = 0
    unique_ids: int = 0
    meta_count: int | None = None
    credits: int = 0
    cost_usd: float = 0.0
    elapsed_s: float = 0.0
    complete: bool = False
    stop_reason: str = ""
    next_cursor: str | None = "*"
    jsonl_sha256: str = ""
    versions: dict[str, str] = field(default_factory=dict)

    @property
    def stopped(self) -> bool:
        return not self.complete


def _write_manifest(path: Path, result: HarvestResult) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(result), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def harvest_issns(
    client: OpenAlexClient,
    *,
    issn_l: str,
    name: str,
    issns: Sequence[str],
    raw_dir: Path,
    run_id: str,
    per_page: int = DEFAULT_PER_PAGE,
    max_pages: int | None = None,
    clock: Callable[[], datetime] = utc_now,
    monotonic: Callable[[], float] | None = None,
    **dates: Any,
) -> HarvestResult:
    """Harvest one journal. A budget stop ends the harvest cleanly with complete=False.

    Any other OpenAlexError is recorded in the manifest and raised.
    """
    if not 1 <= per_page <= MAX_PER_PAGE:
        raise ValueError(f"per_page must be between 1 and {MAX_PER_PAGE}")
    tick = monotonic or time.monotonic
    out_dir = ensure_raw_dir(raw_dir) / "works" / issn_l
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl = out_dir / f"{run_id}.jsonl"
    manifest = out_dir / f"{run_id}.manifest.json"
    query_url = works_query(issns, **dates).url
    result = HarvestResult(
        issn_l=issn_l,
        name=name,
        run_id=run_id,
        query_url=query_url,
        per_page=per_page,
        jsonl=jsonl.name,
        manifest=manifest.name,
        started_utc=clock().strftime("%Y-%m-%dT%H:%M:%SZ"),
        versions={
            "commatlas": __version__,
            "pyalex": pyalex.__version__,
            "requests": requests.__version__,
        },
    )
    seen: set[str] = set()
    started = tick()
    cursor: str | None = "*"
    with jsonl.open("x", encoding="utf-8") as out:  # "x": never overwrite a raw file
        _write_manifest(manifest, result)
        try:
            while cursor is not None:
                if max_pages is not None and result.pages >= max_pages:
                    result.stop_reason = f"stopped after max_pages={max_pages}"
                    break
                url = add_params(query_url, per_page=per_page, cursor=cursor)
                payload, record = client.get_json(url, purpose=f"harvest {issn_l}")
                results = payload.get("results") or []
                meta = payload.get("meta") or {}
                for work in results:
                    out.write(json.dumps(work, ensure_ascii=False, sort_keys=True) + "\n")
                    if isinstance(work, dict) and work.get("id"):
                        seen.add(str(work["id"]))
                out.flush()
                result.pages += 1
                result.works += len(results)
                result.credits += record.credits_used
                if result.meta_count is None and meta.get("count") is not None:
                    result.meta_count = int(meta["count"])
                cursor = meta.get("next_cursor") if results else None
                result.next_cursor = cursor
                _write_manifest(manifest, result)
            else:
                result.complete = True
        except StopHarvest as exc:
            result.stop_reason = str(exc)
        except OpenAlexError as exc:
            result.stop_reason = f"error: {exc}"
            raise
        finally:
            result.unique_ids = len(seen)
            result.cost_usd = credits_to_usd(result.credits)
            result.elapsed_s = round(tick() - started, 3)
            result.finished_utc = clock().strftime("%Y-%m-%dT%H:%M:%SZ")
            out.flush()
            result.jsonl_sha256 = _sha256(jsonl)
            _write_manifest(manifest, result)
    return result
