"""Harvest works by journal ISSN with cursor paging, writing gzip JSONL and a manifest.

For each journal: ``/works?filter=primary_location.source.issn:<ISSN-L>|<other ISSNs>`` plus a
date filter, ``per_page=100`` (OpenAlex's supported maximum), and ``cursor=*``, following
``meta.next_cursor`` until it is null. Each work is written as one JSON line, exactly as
OpenAlex returned it, to ``<raw>/works/<ISSN-L>/<run_id>.jsonl.gz``. A manifest beside it
records the query, the counts, the cost and whether the harvest finished. Files are created
exclusively and never overwritten.

The gzip stream is flushed after every page, so a stopped harvest leaves a file that reads up
to its last page. ``latest_manifest`` finds a journal's most recent manifest for a query: a
re-run skips journals whose latest manifest is complete and harvests the others again, from
the start, into a new file. ``check_manifest`` checks a finished harvest. The usage log
records a page's URL with its cursor masked (``logged_url``), since a cursor encodes a work id.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import re
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import IO, Any
from urllib.parse import urlencode

import pyalex
import requests
from pyalex import Works

from commatlas import __version__
from commatlas.client import (
    BudgetExhausted,
    BudgetStop,
    OpenAlexClient,
    OpenAlexError,
    PlanRequired,
    StopHarvest,
)
from commatlas.usage import credits_to_usd, utc_now

DEFAULT_PER_PAGE = 100
MAX_PER_PAGE = 200  # accepted by OpenAlex as deprecated legacy behaviour; 100 is supported
GZIP_LEVEL = 6
RUN_SUFFIX = ".jsonl.gz"
MANIFEST_SUFFIX = ".manifest.json"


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


def journal_dir(raw: Path, issn_l: str) -> Path:
    """Where a journal's runs and manifests live."""
    return Path(raw) / "works" / issn_l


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


def works_query_source(source_id: str, **dates: Any) -> Works:
    """A pyalex Works query for works whose primary location is one OpenAlex source (P18): for
    a journal whose source lists no ISSN."""
    if not source_id:
        raise ValueError("a source id is needed")
    return Works().filter(primary_location={"source": {"id": source_id}}, **date_filter(**dates))


def journal_query(journal: Any, **dates: Any) -> Works:
    """The query that harvests a journal row: by its source id when ``harvest_by=source_id``,
    otherwise by its ISSNs."""
    if getattr(journal, "by_source", False):
        return works_query_source(journal.openalex_source_id, **dates)
    return works_query(journal.harvest_issns, **dates)


#: What the usage log shows for a cursor after the first page: OpenAlex's cursors encode the
#: last work id of the page before, and the tracked log holds no work id.
MASKED_CURSOR = "masked"


_CURSOR_PARAM = re.compile(r"([?&]cursor=)[^&#]*")


def logged_url(url: str, cursor: str | None) -> str:
    """The URL as the usage log records it: the first page's ``cursor=*`` as it is, any later
    cursor masked. The value in the URL is masked whatever its encoding: ``add_params``
    percent-encodes a cursor, so its padding ``=`` is ``%3D`` there."""
    if not cursor or cursor == "*":
        return url
    return _CURSOR_PARAM.sub(rf"\g<1>{MASKED_CURSOR}", url)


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
    dates: dict[str, Any] = field(default_factory=dict)
    compression: str = "gzip"
    pages: int = 0
    works: int = 0
    unique_ids: int = 0
    meta_count: int | None = None
    credits: int = 0
    cost_usd: float = 0.0
    elapsed_s: float = 0.0
    complete: bool = False
    #: "" while running or when complete; else budget, plan, max_pages, error or interrupted
    stop_kind: str = ""
    stop_reason: str = ""
    next_cursor: str | None = "*"
    bytes_uncompressed: int = 0
    bytes_gz: int = 0
    jsonl_sha256: str = ""
    versions: dict[str, str] = field(default_factory=dict)

    @property
    def stopped(self) -> bool:
        return not self.complete


def _write_manifest(path: Path, result: HarvestResult) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(result), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stop_kind(exc: StopHarvest) -> str:
    """budget, plan or stop: what kind of deliberate stop an exception is."""
    if isinstance(exc, (BudgetStop, BudgetExhausted)):
        return "budget"
    if isinstance(exc, PlanRequired):
        return "plan"
    return "stop"


def harvest_issns(
    client: OpenAlexClient,
    *,
    issn_l: str,
    name: str,
    issns: Sequence[str],
    raw_dir: Path,
    run_id: str,
    **kwargs: Any,
) -> HarvestResult:
    """Harvest one journal by its ISSNs into ``<raw>/works/<issn_l>/`` (see ``harvest_query``)."""
    dates = {k: kwargs.pop(k) for k in ("year", "from_date", "to_date") if k in kwargs}
    url = works_query(issns, **dates).url
    return harvest_query(
        client,
        key=issn_l,
        name=name,
        query_url=url,
        raw_dir=raw_dir,
        run_id=run_id,
        dates=dates,
        **kwargs,
    )


def harvest_journal(
    client: OpenAlexClient, journal: Any, *, raw_dir: Path, run_id: str, **kwargs: Any
) -> HarvestResult:
    """Harvest a journal row by ISSN or, for ``harvest_by=source_id``, by its source id."""
    dates = {k: kwargs.pop(k) for k in ("year", "from_date", "to_date") if k in kwargs}
    return harvest_query(
        client,
        key=journal.key,
        name=journal.name,
        query_url=journal_query(journal, **dates).url,
        raw_dir=raw_dir,
        run_id=run_id,
        dates=dates,
        **kwargs,
    )


def harvest_query(
    client: OpenAlexClient,
    *,
    key: str,
    name: str,
    query_url: str,
    raw_dir: Path,
    run_id: str,
    dates: dict[str, Any],
    per_page: int = DEFAULT_PER_PAGE,
    max_pages: int | None = None,
    clock: Callable[[], datetime] = utc_now,
    monotonic: Callable[[], float] | None = None,
) -> HarvestResult:
    """Harvest one query into ``<raw>/works/<key>/<run_id>.jsonl.gz`` and a manifest. The key is
    the journal's ISSN-L, or its source id when it is harvested by source; the manifest's
    ``issn_l`` field holds the key.

    The daily budget is checked first: if the cap is already reached, BudgetStop is raised and
    nothing is written. A budget stop during paging ends the harvest cleanly with
    complete=False. Any other OpenAlexError is recorded in the manifest and raised.
    """
    if not 1 <= per_page <= MAX_PER_PAGE:
        raise ValueError(f"per_page must be between 1 and {MAX_PER_PAGE}")
    tick = monotonic or time.monotonic
    issn_l = key
    client.check_budget()  # before any file exists, so a spent budget leaves nothing behind
    out_dir = journal_dir(ensure_raw_dir(raw_dir), issn_l)
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl = out_dir / f"{run_id}{RUN_SUFFIX}"
    manifest = out_dir / f"{run_id}{MANIFEST_SUFFIX}"
    result = HarvestResult(
        issn_l=issn_l,
        name=name,
        run_id=run_id,
        query_url=query_url,
        per_page=per_page,
        jsonl=jsonl.name,
        manifest=manifest.name,
        started_utc=clock().strftime("%Y-%m-%dT%H:%M:%SZ"),
        dates=date_filter(**dates),
        versions={
            "commatlas": __version__,
            "pyalex": pyalex.__version__,
            "requests": requests.__version__,
        },
    )
    seen: set[str] = set()
    started = tick()
    cursor: str | None = "*"
    with jsonl.open("xb") as raw_handle:  # "x": never overwrite a raw file
        gz = gzip.GzipFile(
            filename="", mode="wb", fileobj=raw_handle, compresslevel=GZIP_LEVEL, mtime=0
        )
        _write_manifest(manifest, result)
        try:
            while cursor is not None:
                if max_pages is not None and result.pages >= max_pages:
                    result.stop_kind = "max_pages"
                    result.stop_reason = f"stopped after max_pages={max_pages}"
                    break
                url = add_params(query_url, per_page=per_page, cursor=cursor)
                payload, record = client.get_json(
                    url, purpose=f"harvest {issn_l}", log_url=logged_url(url, cursor)
                )
                results = payload.get("results") or []
                meta = payload.get("meta") or {}
                for work in results:
                    line = (json.dumps(work, ensure_ascii=False, sort_keys=True) + "\n").encode()
                    gz.write(line)
                    result.bytes_uncompressed += len(line)
                    if isinstance(work, dict) and work.get("id"):
                        seen.add(str(work["id"]))
                gz.flush()  # a sync flush: the file reads up to here even if the run stops
                raw_handle.flush()
                result.pages += 1
                result.works += len(results)
                result.credits += record.credits_used
                if result.meta_count is None and meta.get("count") is not None:
                    result.meta_count = int(meta["count"])
                cursor = meta.get("next_cursor") if results else None
                result.next_cursor = cursor
                result.unique_ids = len(seen)
                _write_manifest(manifest, result)
            else:
                result.complete = True
        except StopHarvest as exc:
            result.stop_kind = stop_kind(exc)
            result.stop_reason = str(exc)
        except OpenAlexError as exc:
            result.stop_kind = "error"
            result.stop_reason = f"error: {exc}"
            raise
        finally:
            gz.close()  # writes the gzip trailer; raw_handle stays open until the with ends
            raw_handle.flush()
            if not result.complete and not result.stop_kind:
                result.stop_kind = "interrupted"
                result.stop_reason = result.stop_reason or "interrupted"
            result.unique_ids = len(seen)
            result.cost_usd = credits_to_usd(result.credits)
            result.elapsed_s = round(tick() - started, 3)
            result.finished_utc = clock().strftime("%Y-%m-%dT%H:%M:%SZ")
            result.bytes_gz = jsonl.stat().st_size
            result.jsonl_sha256 = sha256_file(jsonl)
            _write_manifest(manifest, result)
    return result


# -- reading runs back -------------------------------------------------------------------------


def read_manifests(out_dir: Path) -> list[dict[str, Any]]:
    """Every manifest in a journal's directory, oldest first (by start time, then run id)."""
    out_dir = Path(out_dir)
    if not out_dir.is_dir():
        return []
    manifests = []
    for path in out_dir.glob(f"*{MANIFEST_SUFFIX}"):
        try:
            manifests.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return sorted(manifests, key=lambda m: (str(m.get("started_utc", "")), str(m.get("run_id"))))


def latest_manifest(out_dir: Path, query_url: str) -> dict[str, Any] | None:
    """The most recent manifest in ``out_dir`` for exactly this query, or None."""
    same = [m for m in read_manifests(out_dir) if m.get("query_url") == query_url]
    return same[-1] if same else None


def is_complete(manifest: dict[str, Any] | None, out_dir: Path) -> bool:
    """A manifest that says complete, whose run file is there with the recorded size."""
    if not manifest or manifest.get("complete") is not True:
        return False
    path = Path(out_dir) / str(manifest.get("jsonl", ""))
    if not path.is_file():
        return False
    size = manifest.get("bytes_gz")
    return size is None or path.stat().st_size == size


def open_run(path: Path) -> IO[str]:
    """Open a run file for reading text, gzip (``.jsonl.gz``) or plain (``.jsonl``, from S1)."""
    path = Path(path)
    if path.name.endswith(".gz"):
        return io.TextIOWrapper(gzip.open(path, "rb"), encoding="utf-8")
    return path.open(encoding="utf-8")


def iter_works(path: Path) -> Iterator[dict[str, Any]]:
    """The works in a run file, one parsed JSON object per line."""
    with open_run(path) as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def check_manifest(
    manifest: dict[str, Any] | None, out_dir: Path, *, deep: bool = False
) -> list[str]:
    """Problems with a finished harvest; an empty list means it passed.

    The checks: the manifest exists and says complete; works equal ``meta.count``; unique ids
    equal works; the run file exists with the recorded size and SHA-256. With ``deep``, the
    file is also read: its lines and unique ids must equal the manifest's works.
    """
    if manifest is None:
        return ["no harvest for this query"]
    problems: list[str] = []
    if manifest.get("complete") is not True:
        problems.append(f"incomplete ({manifest.get('stop_reason') or 'no stop reason'})")
    works, count, unique = (manifest.get(k) for k in ("works", "meta_count", "unique_ids"))
    if works != count:
        problems.append(f"works {works} != meta.count {count}")
    if unique != works:
        problems.append(f"unique ids {unique} != works {works}")
    path = Path(out_dir) / str(manifest.get("jsonl", ""))
    if not path.is_file():
        return [*problems, f"the run file {path.name} is missing"]
    size = manifest.get("bytes_gz")
    if size is not None and path.stat().st_size != size:
        problems.append(f"file size {path.stat().st_size} != recorded {size}")
    if sha256_file(path) != manifest.get("jsonl_sha256"):
        problems.append("the SHA-256 does not match the manifest")
    if deep:
        lines, ids = 0, set()
        try:
            for work in iter_works(path):
                lines += 1
                ids.add(str(work.get("id")))
        except (OSError, EOFError, ValueError) as exc:
            return [*problems, f"the run file cannot be read to the end: {exc}"]
        if lines != works:
            problems.append(f"the file has {lines} lines, the manifest {works} works")
        if len(ids) != lines:
            problems.append(f"the file has {lines - len(ids)} repeated ids")
    return problems
