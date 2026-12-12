#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Obada Kraishan
"""Add the SJR columns to the CommAtlas journals table, from your own SCImago export.

CommAtlas lists every journal in the SCImago Journal Rank (SJR) "Communication" category. From
version 1.2.0, its SJR table carries each journal's membership in the 2025 Communication
category and its quartile there, under CC BY-NC 4.0 by SCImago's permission. It still does not
redistribute SJR's ranks or SJR values. This script adds four columns to the journals table
from an export you download yourself:

- ``sjr_edition``: the export's year (its "Total Docs. (YYYY)" column);
- ``sjr_quartile``: the journal's quartile in the Communication category (from "Categories");
- ``sjr_rank``: its rank in the exported category;
- ``sjr_value``: its SJR indicator, from the export's "SJR" column, written with a decimal point
  (the export writes a decimal comma).

The export: scimagojr.com, Journal Rankings, Social Sciences, Communication, Journals,
Download data (a semicolon-separated CSV). The script checks the file's SHA-256 against the
2025 edition CommAtlas used and says when it differs (another edition or download gives other
values, which is fine, but they are not the ones the list was built from).

Journals are matched by ISSN, normalized to NNNN-NNNC with a valid check digit, as CommAtlas
matched them: a journal takes the SJR entry that shares an ISSN with it, unless the ISSNs lead
to more than one entry or one entry to more than one journal (ambiguous, left blank).

Usage::

    python rebuild_sjr.py --journals journals.csv.gz --export scimagojr.csv \
        --out journals_with_sjr.csv

Cite SCImago as it asks: SCImago, (n.d.). SJR - SCImago Journal & Country Rank [Portal].
Retrieved (date), from https://www.scimagojr.com. Python 3.9 or later, standard library only.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import re
import sys
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

#: The SHA-256 of the export CommAtlas's journal list was built from, by edition.
KNOWN_EXPORTS = {"2025": "e7259e6e553e554bea12cb64858e585fd1da4f8ce96946cf634345b36647fc26"}
CATEGORY = "Communication"
COLUMNS = ("sjr_edition", "sjr_quartile", "sjr_rank", "sjr_value")
_ISSN = re.compile(r"^\d{4}-\d{3}[\dX]$")
_EDITION = re.compile(r"^Total Docs\. \((\d{4})\)$")
_CATEGORY = re.compile(r"^(?P<name>.+?)\s*(?:\((?P<q>Q[1-4])\))?$")


def normalize_issn(value: str) -> str:
    """'00219916' or '0021-9916 ' -> '0021-9916' (upper-case X)."""
    compact = re.sub(r"[^0-9Xx]", "", value).upper()
    return f"{compact[:4]}-{compact[4:]}" if len(compact) == 8 else value.strip().upper()


def issn_is_valid(issn: str) -> bool:
    """Format NNNN-NNNC with a correct ISO 3297 check digit."""
    if not _ISSN.match(issn):
        return False
    digits = issn.replace("-", "")
    total = sum(int(d) * w for d, w in zip(digits[:7], range(8, 1, -1)))  # noqa: B905 (Python 3.9)
    check = (11 - total % 11) % 11
    return digits[7] == ("X" if check == 10 else str(check))


def parse_issns(value: str) -> list[str]:
    """SJR's '14602466, 00219916' (or the dataset's '1460-2466; 0021-9916') -> valid ISSNs."""
    out: list[str] = []
    for raw in re.split(r"[,;\s]+", value or ""):
        if not raw or raw == "-":
            continue
        issn = normalize_issn(raw)
        if issn_is_valid(issn) and issn not in out:
            out.append(issn)
    return out


def communication_quartile(categories: str) -> str:
    """'Communication (Qn); Linguistics (Qm)' -> 'Qn'; '' without a Communication quartile."""
    for part in categories.split(";"):
        m = _CATEGORY.match(part.strip())
        if m and m.group("name").strip() == CATEGORY:
            return m.group("q") or ""
    return ""


def sjr_value(text: str) -> str:
    """The export's SJR indicator with a decimal point (the export writes a decimal comma);
    blank when the cell is empty or not a number."""
    value = text.strip().replace(" ", "").replace(",", ".")
    try:
        float(value)
    except ValueError:
        return ""
    return value


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_export(path: Path) -> tuple[str, list[dict[str, Any]]]:
    """The export's edition and its journals (type journal): rank, title, ISSNs, quartile and
    SJR indicator."""
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.reader(handle, delimiter=";"))
    if not rows:
        raise ValueError(f"{path}: the file is empty")
    header = [h.strip() for h in rows[0]]
    col: dict[str, int] = {}
    for i, name in enumerate(header):
        col.setdefault(name, i)
    needed = {"Rank", "Title", "Type", "Issn", "Categories"}
    if not needed <= set(col):
        raise ValueError(f"{path}: not an SJR export (missing {sorted(needed - set(col))})")
    editions = [m.group(1) for h in header if (m := _EDITION.match(h))]
    if len(editions) != 1:
        raise ValueError(f"{path}: no single 'Total Docs. (YYYY)' column to date it")

    def cell(row: Sequence[str], name: str) -> str:
        i = col.get(name)
        return row[i].strip() if i is not None and i < len(row) else ""

    journals = []
    for row in rows[1:]:
        if not any(c.strip() for c in row) or cell(row, "Type").lower() != "journal":
            continue
        journals.append(
            {
                "rank": int(cell(row, "Rank") or 0),
                "title": cell(row, "Title"),
                "issns": parse_issns(cell(row, "Issn")),
                "quartile": communication_quartile(cell(row, "Categories")),
                "value": sjr_value(cell(row, "SJR")),
            }
        )
    return editions[0], journals


def read_journals(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """The dataset's journals table as text: its columns and rows (CSV, gzipped CSV, or
    Parquet with pyarrow installed)."""
    path = Path(path)
    if path.suffix == ".parquet":
        import pyarrow.parquet as pq

        table = pq.read_table(path)
        rows = []
        for r in table.to_pylist():
            rows.append(
                {
                    k: "; ".join(v) if isinstance(v, list) else ("" if v is None else str(v))
                    for k, v in r.items()
                }
            )
        return table.schema.names, rows
    opener: Callable[..., Any] = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        return list(reader.fieldnames or []), rows


def match(
    journals: Sequence[Mapping[str, str]], export: Iterable[Mapping[str, Any]], edition: str
) -> tuple[list[dict[str, str]], dict[str, int]]:
    """Each journal's SJR columns (blank when unmatched or ambiguous), and the counts."""
    entries = list(export)
    by_issn: dict[str, set[int]] = defaultdict(set)
    for i, e in enumerate(entries):
        for issn in e["issns"]:
            by_issn[issn].add(i)
    hits: list[set[int]] = []
    takers: dict[int, set[int]] = defaultdict(set)
    for j, row in enumerate(journals):
        found: set[int] = set()
        for issn in parse_issns(row.get("issns", "")):
            found |= by_issn.get(issn, set())
        hits.append(found)
        for i in found:
            takers[i].add(j)
    out, counts = [], {"matched": 0, "ambiguous": 0, "unmatched": 0}
    for j, row in enumerate(journals):
        found = hits[j]
        new = dict(row)
        new.update({c: "" for c in COLUMNS})
        if not found:
            counts["unmatched"] += 1
        elif len(found) > 1 or len(takers[next(iter(found))]) > 1:
            counts["ambiguous"] += 1
        else:
            e = entries[next(iter(found))]
            new.update(
                sjr_edition=edition,
                sjr_quartile=e["quartile"],
                sjr_rank=str(e["rank"] or ""),
                sjr_value=e.get("value", ""),
            )
            counts["matched"] += 1
        out.append(new)
    counts["export_journals"] = len(entries)
    counts["export_journals_matched"] = sum(
        1 for i, js in takers.items() if len(js) == 1 and len(hits[next(iter(js))]) == 1
    )
    return out, counts


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument(
        "--journals", type=Path, required=True, help="journals.csv.gz or journals.parquet"
    )
    p.add_argument("--export", type=Path, required=True, help="your SCImago export (semicolon CSV)")
    p.add_argument(
        "--out", type=Path, required=True, help="the journals table with the SJR columns (CSV)"
    )
    args = p.parse_args(argv)
    digest = sha256_file(args.export)
    edition, export = read_export(args.export)
    known = KNOWN_EXPORTS.get(edition)
    if digest == known:
        print(f"the export is the {edition} edition CommAtlas used (SHA-256 matches)")
    else:
        print(
            f"note: the export's SHA-256 differs from the 2025 edition CommAtlas used "
            f"({KNOWN_EXPORTS['2025'][:12]}…); its edition is {edition}, so its values may "
            "differ from the ones the list was built from"
        )
    columns, journals = read_journals(args.journals)
    rows, counts = match(journals, export, edition)
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        w = csv.DictWriter(handle, fieldnames=[*columns, *COLUMNS], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(
        f"journals: {counts['matched']:,} matched, {counts['ambiguous']:,} ambiguous, "
        f"{counts['unmatched']:,} unmatched; the export's {counts['export_journals']:,} "
        f"journals, {counts['export_journals_matched']:,} of them matched"
    )
    print(f"written to {args.out}. Cite SCImago as it asks (see the script's header).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
