"""``data/exclusions.csv``: works and sources left out of CommAtlas's analyses, and why.

Each row names one work (``work_id``, ``W…``) or one OpenAlex source (``source_id``, ``S…``),
the ``rule`` that excludes it and a short ``reason``. A source row excludes every work whose
primary location is that source.

Exclusions flag records and never delete raw data. ``normalize`` marks excluded works
(``excluded``, ``exclusion_rule``), and the gold set and the tags leave them out. Reasons are
short and generic: never a work's title or abstract.

Rules written by ``commatlas quality`` are regenerated from the data on each run;
``replace_rules`` swaps those rules' rows and keeps every other row, such as rows added by
hand from a review.
"""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

COLUMNS = ["work_id", "source_id", "rule", "reason"]
_WORK = re.compile(r"^W\d+$")
_SOURCE = re.compile(r"^S\d+$")
_RULE = re.compile(r"^[a-z][a-z0-9_]*$")


class ExclusionsError(ValueError):
    """The exclusions file has problems; ``problems`` lists each one with its line number."""

    def __init__(self, problems: Sequence[str]):
        super().__init__("\n".join(problems))
        self.problems = list(problems)


@dataclass(frozen=True)
class Exclusion:
    work_id: str
    source_id: str
    rule: str
    reason: str

    @property
    def key(self) -> tuple[str, str]:
        return (self.work_id or self.source_id, self.rule)


def check_exclusions(rows: Sequence[Exclusion], *, first_line: int = 2) -> list[str]:
    """Every problem, one message each, with the CSV line number."""
    problems: list[str] = []
    seen: dict[tuple[str, str], int] = {}
    for offset, row in enumerate(rows):
        where = f"line {first_line + offset}"
        if bool(row.work_id) == bool(row.source_id):
            problems.append(f"{where}: fill exactly one of work_id and source_id")
        if row.work_id and not _WORK.match(row.work_id):
            problems.append(f"{where}: work_id {row.work_id!r} is not like W123")
        if row.source_id and not _SOURCE.match(row.source_id):
            problems.append(f"{where}: source_id {row.source_id!r} is not like S123")
        if not _RULE.match(row.rule):
            problems.append(f"{where}: rule {row.rule!r} is not a lower-case name like jmle_rule")
        if not row.reason:
            problems.append(f"{where}: the reason is empty")
        if row.key in seen:
            problems.append(
                f"{where}: {row.key[0]} under rule {row.rule} is also on line {seen[row.key]}"
            )
        seen.setdefault(row.key, first_line + offset)
    return problems


def load_exclusions(path: Path, *, strict: bool = True) -> list[Exclusion]:
    """Read the file; a missing file means no exclusions."""
    path = Path(path)
    if not path.is_file():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if (reader.fieldnames or []) != COLUMNS:
            raise ExclusionsError(
                [f"line 1: the columns are {reader.fieldnames}; expected exactly {COLUMNS}"]
            )
        rows = [
            Exclusion(*((r.get(c) or "").strip() for c in COLUMNS))  # type: ignore[arg-type]
            for r in reader
        ]
    if strict:
        problems = check_exclusions(rows)
        if problems:
            raise ExclusionsError(problems)
    return rows


def write_exclusions(path: Path, rows: Iterable[Exclusion]) -> None:
    """Write the file sorted by rule, then id, so that regenerating it gives a stable diff."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(rows, key=lambda r: (r.rule, r.source_id, r.work_id))
    problems = check_exclusions(ordered)
    if problems:
        raise ExclusionsError(problems)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(COLUMNS)
        for r in ordered:
            writer.writerow([r.work_id, r.source_id, r.rule, r.reason])
    tmp.replace(path)


def replace_rules(
    existing: Iterable[Exclusion], new_rows: Iterable[Exclusion], rules: Iterable[str]
) -> list[Exclusion]:
    """The existing rows without ``rules``, plus ``new_rows`` (which must use those rules)."""
    rules = set(rules)
    fresh = list(new_rows)
    stray = sorted({r.rule for r in fresh} - rules)
    if stray:
        raise ValueError(f"new rows use rules not being replaced: {stray}")
    return [r for r in existing if r.rule not in rules] + fresh


class ExclusionIndex:
    """Which rules exclude a work, by its id or by its source's id."""

    def __init__(self, rows: Iterable[Exclusion]):
        self.by_work: defaultdict[str, set[str]] = defaultdict(set)
        self.by_source: defaultdict[str, set[str]] = defaultdict(set)
        for r in rows:
            if r.work_id:
                self.by_work[r.work_id].add(r.rule)
            else:
                self.by_source[r.source_id].add(r.rule)

    def rules_for(self, work_id: str | None, *source_ids: str | None) -> list[str]:
        rules = set(self.by_work.get(work_id or "", ()))
        for sid in source_ids:
            rules |= self.by_source.get(sid or "", set())
        return sorted(rules)
