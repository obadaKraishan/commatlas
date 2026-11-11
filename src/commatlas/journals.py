"""The journal list, ``data/journals.csv``: which OpenAlex sources CommAtlas harvests.

One row per journal, with fifteen columns:

- ``name``
- ``issn_l``: the linking ISSN
- ``issns``: every ISSN, separated by ``;``
- ``openalex_source_id``: the short form, ``S123``
- ``publisher``
- ``association``
- ``origin``: why the row is in the list, one of ``ORIGINS``
- ``sjr_edition``, ``sjr_quartile``, ``sjr_rank``: the journal's place in the SCImago Journal
  Rank (SJR) "Communication" category, when it is in it: the edition year, the quartile in
  that category, and the rank in that category
- ``include``: ``yes``, ``no`` or ``pending``
- ``tag_scope``: ``yes`` or ``no`` for an included journal (blank otherwise): whether its works
  are tagged; a ``no`` journal is still harvested (decision D1 of prompt P15)
- ``tag_scope_reason``: why a journal is out of the tagging scope
- ``harvest_by``: blank (by ISSN, the default) or ``source_id``, for a journal whose OpenAlex
  source lists no ISSN; its works are harvested by ``primary_location.source.id`` (P18)
- ``reason``

Only ``include=yes`` rows are harvested. ``pending`` rows wait for the maintainer's decision.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

COLUMNS = [
    "name",
    "issn_l",
    "issns",
    "openalex_source_id",
    "publisher",
    "association",
    "origin",
    "sjr_edition",
    "sjr_quartile",
    "sjr_rank",
    "include",
    "tag_scope",
    "tag_scope_reason",
    "harvest_by",
    "reason",
]
INCLUDE_VALUES = ("yes", "no", "pending")
#: Why a row is in the list:
#: - ``seed``: a journal published by ICA, NCA or AEJMC
#: - ``aejmc_division``: a journal of an AEJMC division or interest group
#: - ``former_title``: a former title of a seed, kept for the run since 2000
#: - ``sjr``: a journal in the SJR "Communication" subject category
#: - ``topic_share``: an S1 proposal from the dropped topic-share rule, kept as include=no
ORIGINS = ("seed", "aejmc_division", "former_title", "sjr", "topic_share")
QUARTILES = ("Q1", "Q2", "Q3", "Q4")
TAG_SCOPE_VALUES = ("yes", "no")
HARVEST_BY_VALUES = ("", "issn", "source_id")
_ISSN = re.compile(r"^\d{4}-\d{3}[\dX]$")
_SOURCE_ID = re.compile(r"^S\d+$")
_EDITION = re.compile(r"^(19|20)\d\d$")


class JournalListError(ValueError):
    """The journal list has problems; ``problems`` lists each one with its line number."""

    def __init__(self, problems: Sequence[str]):
        super().__init__("\n".join(problems))
        self.problems = list(problems)


def normalize_issn(value: str) -> str:
    """'00219916' or '0021-9916 ' -> '0021-9916' (upper-case X). Does not check validity."""
    compact = re.sub(r"[^0-9Xx]", "", value).upper()
    return f"{compact[:4]}-{compact[4:]}" if len(compact) == 8 else value.strip().upper()


def issn_is_valid(issn: str) -> bool:
    """Format NNNN-NNNC with a correct ISO 3297 check digit."""
    if not _ISSN.match(issn):
        return False
    digits = issn.replace("-", "")
    total = sum(int(d) * w for d, w in zip(digits[:7], range(8, 1, -1), strict=True))
    check = (11 - total % 11) % 11
    return digits[7] == ("X" if check == 10 else str(check))


def short_source_id(value: str) -> str:
    """'https://openalex.org/S123' -> 'S123'."""
    return value.rstrip("/").rsplit("/", 1)[-1] if value else ""


@dataclass(frozen=True)
class Journal:
    name: str
    issn_l: str
    issns: tuple[str, ...]
    openalex_source_id: str
    publisher: str
    association: str
    include: str
    reason: str
    origin: str = ""
    sjr_edition: str = ""
    sjr_quartile: str = ""
    sjr_rank: str = ""
    tag_scope: str = ""
    tag_scope_reason: str = ""
    harvest_by: str = ""

    @property
    def by_source(self) -> bool:
        """Harvested by its OpenAlex source id rather than by ISSN."""
        return self.harvest_by == "source_id"

    @property
    def key(self) -> str:
        """The journal's key for its raw folder and its rows: the ISSN-L, or the source id."""
        return self.openalex_source_id if self.by_source else self.issn_l

    @property
    def harvest_issns(self) -> tuple[str, ...]:
        """The ISSNs a harvest filters on: the ISSN-L first, then the others."""
        rest = [i for i in self.issns if i != self.issn_l]
        return tuple([self.issn_l, *rest] if self.issn_l else rest)

    def to_row(self) -> dict[str, str]:
        return {
            "name": self.name,
            "issn_l": self.issn_l,
            "issns": ";".join(self.issns),
            "openalex_source_id": self.openalex_source_id,
            "publisher": self.publisher,
            "association": self.association,
            "origin": self.origin,
            "sjr_edition": self.sjr_edition,
            "sjr_quartile": self.sjr_quartile,
            "sjr_rank": self.sjr_rank,
            "tag_scope": self.tag_scope,
            "tag_scope_reason": self.tag_scope_reason,
            "harvest_by": self.harvest_by,
            "include": self.include,
            "reason": self.reason,
        }

    def updated(self, **changes: object) -> Journal:
        return replace(self, **changes)


def _journal_from_row(row: dict[str, str]) -> Journal:
    issns = tuple(normalize_issn(i) for i in (row.get("issns") or "").split(";") if i.strip())
    return Journal(
        name=(row.get("name") or "").strip(),
        issn_l=normalize_issn(row.get("issn_l") or "") if (row.get("issn_l") or "").strip() else "",
        issns=issns,
        openalex_source_id=short_source_id((row.get("openalex_source_id") or "").strip()),
        publisher=(row.get("publisher") or "").strip(),
        association=(row.get("association") or "").strip(),
        include=(row.get("include") or "").strip().lower(),
        reason=(row.get("reason") or "").strip(),
        origin=(row.get("origin") or "").strip().lower(),
        sjr_edition=(row.get("sjr_edition") or "").strip(),
        sjr_quartile=(row.get("sjr_quartile") or "").strip().upper(),
        sjr_rank=(row.get("sjr_rank") or "").strip(),
        tag_scope=(row.get("tag_scope") or "").strip().lower(),
        tag_scope_reason=(row.get("tag_scope_reason") or "").strip(),
        harvest_by=(row.get("harvest_by") or "").strip().lower(),
    )


def check_journals(journals: Sequence[Journal], *, first_line: int = 2) -> list[str]:
    """Every problem in the list, one message per problem, with the CSV line number."""
    problems: list[str] = []
    seen_issn_l: dict[str, int] = {}
    seen_source: dict[str, int] = {}
    seen_issn: dict[str, int] = {}
    for offset, j in enumerate(journals):
        line = first_line + offset
        where = f"line {line} ({j.name or 'no name'})"
        if not j.name:
            problems.append(f"{where}: the name is empty")
        if j.include not in INCLUDE_VALUES:
            problems.append(f"{where}: include is {j.include!r}; use yes, no or pending")
        for issn in j.issns:
            if not issn_is_valid(issn):
                problems.append(f"{where}: {issn!r} is not a valid ISSN (format or check digit)")
            if issn in seen_issn and seen_issn[issn] != line:
                problems.append(f"{where}: ISSN {issn} is also on line {seen_issn[issn]}")
            seen_issn.setdefault(issn, line)
        if j.issn_l:
            if not issn_is_valid(j.issn_l):
                problems.append(f"{where}: the ISSN-L {j.issn_l!r} is not a valid ISSN")
            if j.issn_l not in j.issns:
                problems.append(f"{where}: the ISSN-L {j.issn_l} is missing from issns")
            if j.issn_l in seen_issn_l:
                problems.append(
                    f"{where}: the ISSN-L {j.issn_l} is also on line {seen_issn_l[j.issn_l]}"
                )
            seen_issn_l.setdefault(j.issn_l, line)
        if j.openalex_source_id:
            if not _SOURCE_ID.match(j.openalex_source_id):
                problems.append(
                    f"{where}: openalex_source_id {j.openalex_source_id!r} is not like S123"
                )
            if j.openalex_source_id in seen_source:
                problems.append(
                    f"{where}: source {j.openalex_source_id} is also on line "
                    f"{seen_source[j.openalex_source_id]}"
                )
            seen_source.setdefault(j.openalex_source_id, line)
        if j.harvest_by not in HARVEST_BY_VALUES:
            problems.append(
                f"{where}: harvest_by is {j.harvest_by!r}; leave it blank or use source_id"
            )
        if j.include == "yes" and j.by_source and not j.openalex_source_id:
            problems.append(f"{where}: a harvest_by=source_id journal needs a source id")
        elif j.include == "yes" and not j.by_source and not (j.issn_l and j.openalex_source_id):
            problems.append(f"{where}: an include=yes journal needs an ISSN-L and a source id")
        if j.include in ("no", "pending") and not j.reason:
            problems.append(f"{where}: a {j.include} journal needs a reason")
        problems.extend(f"{where}: {p}" for p in _origin_problems(j))
        problems.extend(f"{where}: {p}" for p in _scope_problems(j))
    return problems


def _scope_problems(j: Journal) -> list[str]:
    """Problems with tag_scope: set for every included journal, and only for them."""
    problems: list[str] = []
    if j.include == "yes" and j.tag_scope not in TAG_SCOPE_VALUES:
        problems.append(f"tag_scope is {j.tag_scope!r}; an include=yes journal needs yes or no")
    if j.include != "yes" and j.tag_scope:
        problems.append("tag_scope is only set for include=yes journals")
    if j.tag_scope == "no" and not j.tag_scope_reason:
        problems.append("a tag_scope=no journal needs a tag_scope_reason")
    if j.tag_scope_reason and j.tag_scope != "no":
        problems.append("tag_scope_reason is only for tag_scope=no journals")
    return problems


def _origin_problems(j: Journal) -> list[str]:
    """Problems with the origin and SJR columns of one row."""
    problems: list[str] = []
    if j.origin not in ORIGINS:
        problems.append(f"origin is {j.origin!r}; use one of {', '.join(ORIGINS)}")
    if j.sjr_edition and not _EDITION.match(j.sjr_edition):
        problems.append(f"sjr_edition {j.sjr_edition!r} is not a year")
    if j.sjr_quartile and j.sjr_quartile not in QUARTILES:
        problems.append(f"sjr_quartile {j.sjr_quartile!r} is not Q1 to Q4")
    if j.sjr_rank and not (j.sjr_rank.isdigit() and int(j.sjr_rank) > 0):
        problems.append(f"sjr_rank {j.sjr_rank!r} is not a positive whole number")
    if (j.sjr_rank or j.sjr_quartile) and not j.sjr_edition:
        problems.append("an SJR rank or quartile needs sjr_edition")
    if j.origin == "sjr" and not (j.sjr_edition and j.sjr_rank):
        problems.append("an origin=sjr journal needs sjr_edition and sjr_rank")
    if j.origin == "topic_share" and j.include == "yes":
        problems.append("a topic_share journal cannot be include=yes (the rule was dropped)")
    return problems


def load_journals(path: Path, *, strict: bool = True) -> list[Journal]:
    """Read the journal list. With ``strict`` (the default), any problem raises JournalListError."""
    with Path(path).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        header = reader.fieldnames or []
        if header != COLUMNS:
            raise JournalListError(
                [f"line 1: the columns are {header}; expected exactly {COLUMNS}"]
            )
        journals = [_journal_from_row(row) for row in reader]
    if strict:
        problems = check_journals(journals)
        if problems:
            raise JournalListError(problems)
    return journals


def write_journals(path: Path, journals: Iterable[Journal]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        for journal in journals:
            writer.writerow(journal.to_row())
    tmp.replace(path)


def find_journal(journals: Sequence[Journal], issn: str) -> Journal | None:
    """The journal whose ISSN-L or any ISSN matches ``issn``."""
    issn = normalize_issn(issn)
    for journal in journals:
        if issn == journal.issn_l or issn in journal.issns:
            return journal
    return None
