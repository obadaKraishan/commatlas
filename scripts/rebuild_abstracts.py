#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Obada Kraishan
"""Rebuild the abstracts that the CommAtlas dataset does not ship, from OpenAlex, with your key.

CommAtlas ships an abstract only when its license is open (CC BY, CC BY-SA, CC0 or public
domain). For every other work it ships ``abstract_sha256``, the SHA-256 of the abstract as
CommAtlas rebuilt it from OpenAlex's inverted index on the harvest date. This script:

1. reads the works table of the dataset (``works.csv.gz``, ``00_start_here_works.csv`` or,
   with pyarrow installed, ``works.parquet``) and keeps the works that are not ``open`` and
   have an ``abstract_sha256``;
2. reads each work from OpenAlex with **your own** API key: one single-record lookup a work
   (``/works/W…``), which OpenAlex does not charge for, at a pace under OpenAlex's documented
   limit (10 requests a second by default; a free key allows 30);
3. rebuilds the abstract from the inverted index exactly as CommAtlas does (each word at its
   positions, joined by single spaces), and compares its SHA-256 with ``abstract_sha256``;
4. reports how many **matched**, **changed** (OpenAlex now holds another text), are
   **missing** (no abstract, or no work, any more) or **failed** (no answer after retries).

The texts are written only to the local file you name with ``--out``; nothing is uploaded.
Mind the abstracts' own licenses: most are the copyright of their publishers or authors.

Usage::

    export OPENALEX_API_KEY=...        # a free key: https://openalex.org/settings/api
    python rebuild_abstracts.py --works works.csv.gz --out my_abstracts.csv.gz --limit 100

The key is read from the environment and sent only in the Authorization header; the script
never prints it. Python 3.9 or later, standard library only.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

API = "https://api.openalex.org/works/"
SELECT = "id,abstract_inverted_index"
KEY_NAME = "OPENALEX_API_KEY"
PACE = 10.0
RETRIES = 5
TIMEOUT = 30
USER_AGENT = "commatlas-rebuild-abstracts/1.0 (python-urllib)"
STATUSES = ("matched", "changed", "missing", "failed")

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


def rebuild_abstract(index: Mapping[str, Any] | None) -> str | None:
    """An abstract from OpenAlex's inverted index; None when there is none.

    Words are placed at their positions and joined with single spaces. A position that no
    word fills is skipped; if two words claim one position, the later one in the index wins.
    This is CommAtlas's own rule, so the hash of a text that has not changed is the same.
    """
    if not isinstance(index, Mapping) or not index:
        return None
    positions: dict[int, str] = {}
    for word, places in index.items():
        for place in places or ():
            positions[int(place)] = str(word)
    if not positions:
        return None
    text = " ".join(positions[i] for i in sorted(positions)).strip()
    return text or None


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_works(path: Path) -> Iterator[dict[str, str]]:
    """The works table's rows as text (id, license_group, abstract_sha256 and the rest)."""
    path = Path(path)
    if path.suffix == ".parquet":
        import pyarrow.parquet as pq

        table = pq.read_table(path, columns=["id", "license_group", "abstract_sha256"])
        # only the three columns are read
        for r in table.to_pylist():
            yield {k: "" if v is None else str(v) for k, v in r.items()}
        return
    opener: Callable[..., Any] = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as handle:
        yield from csv.DictReader(handle)


def wanted(
    rows: Iterable[Mapping[str, str]], shipped: set[str] | None = None
) -> list[tuple[str, str]]:
    """(id, abstract_sha256) of each work whose abstract does not ship: every work with a hash
    that is not in the abstracts table (``shipped``, its ids), or, without it, every work
    whose license is not open."""
    return [
        (r["id"], r["abstract_sha256"])
        for r in rows
        if r.get("abstract_sha256")
        and (r["id"] not in shipped if shipped is not None else r.get("license_group") != "open")
    ]


def read_ids(path: Path) -> set[str]:
    """The ids of the abstracts table (abstracts.csv.gz or abstracts.parquet)."""
    path = Path(path)
    if path.suffix == ".parquet":
        import pyarrow.parquet as pq

        return set(pq.read_table(path, columns=["id"]).column("id").to_pylist())
    opener: Callable[..., Any] = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as handle:
        return {r["id"] for r in csv.DictReader(handle)}


class Pacer:
    """At most ``per_second`` calls a second."""

    def __init__(
        self,
        per_second: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.gap = 1.0 / per_second if per_second > 0 else 0.0
        self.clock, self.sleep, self.last = clock, sleep, None

    def wait(self) -> None:
        if self.last is not None:
            left = self.gap - (self.clock() - self.last)
            if left > 0:
                self.sleep(left)
        self.last = self.clock()


class Fetcher:
    """One work from OpenAlex by id, with retries on 429 and server errors. Returns the record,
    or None when OpenAlex has no such work (404)."""

    def __init__(
        self,
        key: str,
        *,
        pace: float = PACE,
        retries: int = RETRIES,
        opener: Callable[..., Any] = urllib.request.urlopen,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if not key:
            raise ValueError("an OpenAlex API key is needed")
        self._key = key
        self.retries = retries
        self.opener = opener
        self.sleep = sleep
        self.pacer = Pacer(pace, sleep=sleep)
        self.calls = 0

    def __call__(self, work_id: str) -> dict[str, Any] | None:
        url = f"{API}{work_id}?select={SELECT}"
        for attempt in range(self.retries + 1):
            self.pacer.wait()
            request = urllib.request.Request(
                url,
                headers={
                    "Authorization": f"Bearer {self._key}",
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json",
                },
            )
            self.calls += 1
            try:
                with self.opener(request, timeout=TIMEOUT) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    return None
                if exc.code != 429 and exc.code < 500:
                    raise RuntimeError(f"{work_id}: HTTP {exc.code}") from None
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                wait = float(retry_after) if retry_after and retry_after.isdigit() else 2**attempt
            except (urllib.error.URLError, TimeoutError) as exc:
                wait = 2**attempt
                reason = type(exc).__name__
                del reason
            if attempt < self.retries:
                self.sleep(min(wait, 300))
        raise RuntimeError(f"{work_id}: no answer after {self.retries} retries")


def rebuild(
    items: Iterable[tuple[str, str]],
    fetch: Callable[[str], Mapping[str, Any] | None],
    on_text: Callable[[str, str, str, str], None] | None = None,
) -> Counter[str]:
    """Each work's status: matched, changed, missing or failed. ``on_text(id, status, sha,
    text)`` receives each rebuilt text (matched or changed) for a local file."""
    counts: Counter[str] = Counter({s: 0 for s in STATUSES})
    for work_id, released in items:
        try:
            record = fetch(work_id)
        except RuntimeError:
            counts["failed"] += 1
            continue
        text = rebuild_abstract((record or {}).get("abstract_inverted_index"))
        if text is None:
            counts["missing"] += 1
            continue
        sha = sha256_text(text)
        status = "matched" if sha == released else "changed"
        counts[status] += 1
        if on_text is not None:
            on_text(work_id, status, sha, text)
    return counts


class LocalWriter:
    """The rebuilt texts, to a local CSV file (gzipped when its name ends in .gz)."""

    def __init__(self, path: Path):
        if "://" in str(path):
            raise ValueError("--out must be a local file")
        raw = Path(path).open("wb")  # noqa: SIM115 (closed in close())
        self._raw = raw
        self._gz = (
            gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) if str(path).endswith(".gz") else None
        )
        self._text = io.TextIOWrapper(self._gz or raw, encoding="utf-8", newline="")
        self._w = csv.writer(self._text, lineterminator="\n")
        self._w.writerow(["id", "status", "abstract_sha256_now", "abstract"])

    def __call__(self, work_id: str, status: str, sha: str, text: str) -> None:
        self._w.writerow([work_id, status, sha, text])

    def close(self) -> None:
        self._text.flush()
        self._text.detach()
        if self._gz is not None:
            self._gz.close()
        self._raw.close()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument(
        "--works",
        type=Path,
        required=True,
        help="works.csv.gz, the start-here CSV or works.parquet",
    )
    p.add_argument(
        "--out",
        type=Path,
        help="a local CSV file for the texts (.csv or .csv.gz); without it, counts only",
    )
    p.add_argument(
        "--abstracts",
        type=Path,
        help="the abstracts table (abstracts.csv.gz): rebuild every work not in it, the few "
        "open ones left out included; without it, the works whose license is not open",
    )
    p.add_argument("--limit", type=int, help="only the first N works (a trial)")
    p.add_argument("--pace", type=float, default=PACE, help=f"requests a second (default {PACE:g})")
    args = p.parse_args(argv)
    key = os.environ.get(KEY_NAME, "").strip()
    if not key:
        print(
            f"Set {KEY_NAME} first (a free key: https://openalex.org/settings/api).",
            file=sys.stderr,
        )
        return 2
    shipped = read_ids(args.abstracts) if args.abstracts else None
    items = wanted(read_works(args.works), shipped)
    if args.limit is not None:
        items = items[: args.limit]
    print(
        f"{len(items):,} works whose abstract does not ship; "
        f"one lookup each at {args.pace:g} a second"
    )
    writer = LocalWriter(args.out) if args.out else None
    fetch = Fetcher(key, pace=args.pace)
    try:
        counts = rebuild(items, fetch, writer)
    finally:
        if writer is not None:
            writer.close()
    print(", ".join(f"{s} {counts[s]:,}" for s in STATUSES) + f" ({fetch.calls:,} requests)")
    if args.out:
        print(f"texts written to {args.out} (local only; mind each abstract's license)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
