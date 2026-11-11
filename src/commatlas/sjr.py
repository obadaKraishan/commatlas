"""The SCImago Journal Rank (SJR) "Communication" category: read it, match it to OpenAlex, merge it.

Decision D2 (prompt P12) makes the SJR "Communication" subject category, all quartiles, latest
edition, the rule for adding journals to ``data/journals.csv``. The export comes from the
"Download data" button of scimagojr.com's journal rankings. The 2025 export is a
semicolon-separated UTF-8 file:
- Numbers use decimal commas, and ISSNs come without hyphens ("14602466, 00219916").
- It has a ``Publisher`` column twice, with the same values; the first one is read.
- A ``Categories`` column lists every category, such as "Communication (Q1); Marketing (Q2)".
- A ``SJR Quartile`` column holds the quartile in the exported category, or "-" when there is
  none. Older exports call it ``SJR Best Quartile``.

The quartile kept here is the one in Communication, read from ``Categories``, not the
journal's best quartile across all its categories. ``SJR Quartile`` serves as a cross-check.
SJR marks titles that Scopus no longer covers with "(discontinued)": the mark is removed from
the name and kept as a flag.

Matching uses free OpenAlex single-record lookups (``/sources/issn:<ISSN>``), one per distinct
ISSN. Each SJR journal ends up in one of three states:

- ``matched``: its ISSNs lead to one OpenAlex source, and that source's ISSN-L leads back to it.
  The row is include=yes. A name that differs from OpenAlex's is noted for review.
- ``ambiguous``: its ISSNs lead to different sources, or the ISSN-L leads elsewhere. The row is
  include=pending, for the maintainer to decide.
- ``unmatched``: no ISSN leads to a source, or SJR gives no valid ISSN. The row is include=no.

``merge_sjr`` applies decisions D2 and D3 to the list: SJR fields are added to rows already
listed (seeds, division journals, former titles); topic-share proposals in the category become
``origin=sjr`` rows; the other proposals are retired as include=no ("replaced by the SJR rule").
It is idempotent: merging the same matches again changes nothing.
"""

from __future__ import annotations

import csv
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from commatlas.client import OpenAlexClient
from commatlas.discover import source_by_issn, title_similarity
from commatlas.journals import Journal, issn_is_valid, normalize_issn, short_source_id

CATEGORY = "Communication"
NAME_SIMILARITY = 0.85
RETIRED = "replaced by the SJR rule"
_EDITION_HEADER = re.compile(r"^Total Docs\. \((\d{4})\)$")
_CATEGORY = re.compile(r"^(?P<name>.+?)\s*(?:\((?P<q>Q[1-4])\))?$")
_EDITION_IN_NAME = re.compile(r"(?<!\d)(\d{4})(?!\d)")
_DISCONTINUED = re.compile(r"\s*\(discontinued\)\s*$", re.IGNORECASE)


class SjrFileError(ValueError):
    """The file is not an SJR export this module can read."""


@dataclass(frozen=True)
class SjrJournal:
    rank: int
    sourceid: str
    title: str
    type: str
    issns: tuple[str, ...]
    invalid_issns: tuple[str, ...]
    quartile: str
    quartile_column: str
    publisher: str
    country: str
    coverage: str
    categories: str
    discontinued: bool = False
    areas: str = ""


@dataclass
class SjrMatch:
    sjr: SjrJournal
    status: str
    source_id: str = ""
    openalex_name: str = ""
    issn_l: str = ""
    issns: tuple[str, ...] = ()
    similarity: float = 0.0
    problems: list[str] = field(default_factory=list)

    def report_row(self) -> dict[str, Any]:
        return {
            "sjr_rank": self.sjr.rank,
            "sjr_sourceid": self.sjr.sourceid,
            "sjr_title": self.sjr.title,
            "sjr_issns": ";".join(self.sjr.issns),
            "sjr_invalid_issns": ";".join(self.sjr.invalid_issns),
            "quartile": self.sjr.quartile,
            "quartile_column": self.sjr.quartile_column,
            "discontinued": self.sjr.discontinued,
            "coverage": self.sjr.coverage,
            "country": self.sjr.country,
            "status": self.status,
            "source_id": self.source_id,
            "openalex_name": self.openalex_name,
            "issn_l": self.issn_l,
            "issns": ";".join(self.issns),
            "similarity": self.similarity,
            "problems": " | ".join(self.problems),
        }


def communication_quartile(categories: str) -> str:
    """'Communication (Q1); Linguistics (Q2)' -> 'Q1'; '' without a Communication quartile."""
    for part in categories.split(";"):
        m = _CATEGORY.match(part.strip())
        if m and m.group("name").strip() == CATEGORY:
            return m.group("q") or ""
    return ""


def parse_issns(value: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """SJR's '14602466, 00219916' -> (valid ISSNs, invalid ones), normalized to NNNN-NNNC."""
    valid: list[str] = []
    invalid: list[str] = []
    for raw in re.split(r"[,;\s]+", value or ""):
        if not raw or raw == "-":
            continue
        issn = normalize_issn(raw)
        target = valid if issn_is_valid(issn) else invalid
        if issn not in target:
            target.append(issn)
    return tuple(valid), tuple(invalid)


def read_sjr_csv(path: Path) -> tuple[str, list[SjrJournal], Counter[str]]:
    """The edition year, the journals (type 'journal' only), and counts of every type seen.

    The edition comes from the "Total Docs. (YYYY)" column. A year in the file name must agree.
    Columns are read by the first occurrence of their name.
    """
    path = Path(path)
    with path.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.reader(handle, delimiter=";"))
    if not rows:
        raise SjrFileError(f"{path.name}: the file is empty")
    header = [h.strip() for h in rows[0]]
    col: dict[str, int] = {}
    for i, name in enumerate(header):
        col.setdefault(name, i)
    needed = {"Rank", "Sourceid", "Title", "Type", "Issn", "Categories"}
    if not needed <= set(col):
        raise SjrFileError(f"{path.name}: missing columns {sorted(needed - set(col))}")
    editions = [m.group(1) for h in header if (m := _EDITION_HEADER.match(h))]
    if len(editions) != 1:
        raise SjrFileError(f"{path.name}: no single 'Total Docs. (YYYY)' column to date it")
    edition = editions[0]
    in_name = _EDITION_IN_NAME.findall(path.stem)
    if in_name and in_name[-1] != edition:
        raise SjrFileError(
            f"{path.name}: the file name says {in_name[-1]}, the columns say {edition}"
        )
    quartile_name = next((n for n in ("SJR Quartile", "SJR Best Quartile") if n in col), None)

    def cell(row: list[str], name: str | None) -> str:
        i = col.get(name) if name else None
        return row[i].strip() if i is not None and i < len(row) else ""

    types: Counter[str] = Counter()
    journals: list[SjrJournal] = []
    for row in rows[1:]:
        if not any(c.strip() for c in row):
            continue
        kind = cell(row, "Type").lower()
        types[kind] += 1
        if kind != "journal":
            continue
        valid, invalid = parse_issns(cell(row, "Issn"))
        categories = cell(row, "Categories")
        title = cell(row, "Title")
        journals.append(
            SjrJournal(
                rank=int(cell(row, "Rank") or 0),
                sourceid=cell(row, "Sourceid"),
                title=_DISCONTINUED.sub("", title),
                type=kind,
                issns=valid,
                invalid_issns=invalid,
                quartile=communication_quartile(categories),
                quartile_column=cell(row, quartile_name).replace("-", ""),
                publisher=cell(row, "Publisher"),
                country=cell(row, "Country"),
                coverage=cell(row, "Coverage"),
                categories=categories,
                discontinued=bool(_DISCONTINUED.search(title)),
                areas=cell(row, "Areas"),
            )
        )
    if not journals:
        raise SjrFileError(f"{path.name}: no journals")
    return edition, sorted(journals, key=lambda j: j.rank), types


def match_sjr(
    client: OpenAlexClient, journals: Sequence[SjrJournal], *, cache: dict | None = None
) -> list[SjrMatch]:
    """Match each SJR journal to an OpenAlex source with free single-record lookups."""
    cache = {} if cache is None else cache

    def lookup(issn: str) -> dict[str, Any] | None:
        if issn not in cache:
            cache[issn] = source_by_issn(client, issn, purpose="sjr: source by issn")
        return cache[issn]

    out: list[SjrMatch] = []
    for sjr in journals:
        match = SjrMatch(sjr, "unmatched")
        if sjr.discontinued:
            match.problems.append("SJR marks it discontinued (Scopus no longer covers it)")
        if sjr.quartile_column and sjr.quartile_column != sjr.quartile:
            match.problems.append(
                f"SJR's quartile column says {sjr.quartile_column}, its categories "
                f"{sjr.quartile or 'none'}"
            )
        if sjr.invalid_issns:
            match.problems.append(f"SJR ISSN {', '.join(sjr.invalid_issns)} fails the check digit")
        if not sjr.issns:
            match.problems.append("no valid ISSN in SJR")
            out.append(match)
            continue
        found = {issn: rec for issn in sjr.issns if (rec := lookup(issn))}
        missing = [i for i in sjr.issns if i not in found]
        if not found:
            match.problems.append(f"no OpenAlex source for ISSN {', '.join(sjr.issns)}")
            out.append(match)
            continue
        ids = {short_source_id(str(r.get("id", ""))): r for r in found.values()}
        if len(ids) > 1:
            match.status = "ambiguous"
            names = ", ".join(f"{sid} ({r.get('display_name')})" for sid, r in sorted(ids.items()))
            match.problems.append(f"the ISSNs lead to different OpenAlex sources: {names}")
            out.append(match)
            continue
        sid, record = next(iter(ids.items()))
        match.source_id = sid
        match.openalex_name = str(record.get("display_name") or "")
        if missing:
            match.problems.append(f"ISSN {', '.join(missing)} has no OpenAlex source")
        oa_issns = [normalize_issn(str(i)) for i in record.get("issn") or []]
        issn_l = normalize_issn(str(record.get("issn_l") or "")) if record.get("issn_l") else ""
        if issn_l and not issn_is_valid(issn_l):
            match.problems.append(f"OpenAlex's ISSN-L {issn_l} fails the check digit; left out")
            issn_l = ""
        if issn_l and issn_l not in found:
            back = lookup(issn_l)
            if back is None or short_source_id(str(back.get("id", ""))) != sid:
                where = short_source_id(str(back.get("id", ""))) if back else "no source"
                match.status = "ambiguous"
                match.problems.append(f"the ISSN-L {issn_l} leads to {where}, not {sid}")
                out.append(match)
                continue
        resolved = [i for i in sjr.issns if i in found]
        issns = [i for i in dict.fromkeys([*oa_issns, *resolved]) if issn_is_valid(i)]
        match.issn_l = issn_l or resolved[0]
        match.issns = tuple([match.issn_l, *[i for i in issns if i != match.issn_l]])
        match.similarity = round(title_similarity(sjr.title, match.openalex_name), 3)
        if match.similarity < NAME_SIMILARITY:
            match.problems.append(
                f"name differs: OpenAlex calls it {match.openalex_name!r} "
                f"(similarity {match.similarity:.2f})"
            )
        match.status = "matched"
        out.append(match)
    return out


def _sjr_note(edition: str, sjr: SjrJournal, size: int) -> str:
    quartile = sjr.quartile or "no quartile"
    note = f"SJR {edition} Communication category: {quartile}, rank {sjr.rank} of {size}"
    return f"{note} (marked discontinued)" if sjr.discontinued else note


def _strip_sjr_note(reason: str) -> str:
    """The reason without an earlier SJR note (so a re-merge does not stack notes)."""
    parts = [p for p in reason.split("; ") if not p.startswith("SJR ")]
    parts = [p for p in parts if not p.startswith("also in SJR ")]
    return "; ".join(parts)


def merge_sjr(
    journals: Sequence[Journal],
    matches: Sequence[SjrMatch],
    *,
    edition: str,
    size: int,
    checked_on: str,
) -> tuple[list[Journal], Counter[str]]:
    """Apply the SJR rule (D2) and the proposal decision (D3) to the journal list.

    Returns the new list and counts of what happened. Rows keep their order within each
    origin; origin=sjr rows are sorted by SJR rank. An SJR entry is identified by its edition
    and rank, so merging the same matches twice changes nothing.
    """
    rows = list(journals)
    stats: Counter[str] = Counter()
    by_source = {j.openalex_source_id: i for i, j in enumerate(rows) if j.openalex_source_id}
    by_issn = {issn: i for i, j in enumerate(rows) for issn in j.issns}
    by_rank = {(j.sjr_edition, j.sjr_rank): i for i, j in enumerate(rows) if j.sjr_rank}
    claimed: dict[int, SjrJournal] = {}

    def add(row: Journal) -> int:
        rows.append(row)
        at = len(rows) - 1
        if row.openalex_source_id:
            by_source[row.openalex_source_id] = at
        by_issn.update({i: at for i in row.issns})
        by_rank[(row.sjr_edition, row.sjr_rank)] = at
        return at

    for m in sorted(matches, key=lambda m: m.sjr.rank):
        sjr = m.sjr
        note = _sjr_note(edition, sjr, size)
        sjr_fields = {
            "sjr_edition": edition,
            "sjr_quartile": sjr.quartile,
            "sjr_rank": str(sjr.rank),
        }
        if (edition, str(sjr.rank)) in by_rank:  # merged before: nothing to do
            claimed[by_rank[(edition, str(sjr.rank))]] = sjr
            stats["already merged"] += 1
            continue
        status, problems = m.status, list(m.problems)
        at = by_source.get(m.source_id) if status == "matched" else None
        if status == "matched" and at is None:
            clash = [i for i in m.issns if i in by_issn]
            if clash:
                holder = rows[by_issn[clash[0]]]
                status = "ambiguous"
                problems.append(
                    f"ISSN {', '.join(clash)} is already listed on {holder.name!r} "
                    f"({holder.openalex_source_id or 'no source id'}), but leads to {m.source_id}"
                )
        if status == "matched" and at is not None and at in claimed:
            row, first = rows[at], claimed[at]
            extra = (
                f"SJR {edition} also lists {sjr.title!r} (rank {sjr.rank}), which leads to the "
                f"same OpenAlex source as {first.title!r}"
            )
            if extra not in row.reason:
                rows[at] = row.updated(reason=f"{row.reason}; {extra}")
            stats["sjr duplicate merged into one row"] += 1
            continue
        name_note = (
            f"; OpenAlex calls it {m.openalex_name!r} (similarity {m.similarity:.2f})"
            if m.similarity < NAME_SIMILARITY
            else ""
        )
        found = f"matched to OpenAlex by ISSN (free lookups, {checked_on}){name_note}"
        if status == "matched" and at is not None:
            row = rows[at]
            claimed[at] = sjr
            by_rank[(edition, str(sjr.rank))] = at
            if row.origin == "topic_share":
                # An S1 proposal may lack a valid ISSN-L (OpenAlex had a bad one); take the
                # match's, with any of the match's ISSNs that no other row holds.
                issn_l = row.issn_l or m.issn_l
                extra = [i for i in m.issns if by_issn.get(i, at) == at]
                issns = tuple(dict.fromkeys([issn_l, *row.issns, *extra]))
                by_issn.update({i: at for i in issns})
                rows[at] = row.updated(
                    origin="sjr",
                    include="yes",
                    tag_scope=row.tag_scope or "yes",
                    issn_l=issn_l,
                    issns=issns,
                    publisher=row.publisher or sjr.publisher,
                    reason=f"{note}; {found}; also an S1 topic-share proposal: {row.reason}",
                    **sjr_fields,
                )
                stats["topic_share proposal in SJR -> sjr, yes"] += 1
            elif row.origin == "sjr":
                rows[at] = row.updated(**sjr_fields)
                stats["sjr row refreshed"] += 1
            else:  # a seed, division journal or former title: add the SJR fields only
                base = _strip_sjr_note(row.reason)
                rows[at] = row.updated(reason=f"{base}; also in {note}", **sjr_fields)
                stats[f"SJR fields added to a {row.origin} row"] += 1
            continue
        if status == "matched":
            claimed[
                add(
                    Journal(
                        name=sjr.title,
                        issn_l=m.issn_l,
                        issns=m.issns,
                        openalex_source_id=m.source_id,
                        publisher=sjr.publisher,
                        association="",
                        include="yes",
                        reason=f"{note}; {found}",
                        origin="sjr",
                        tag_scope="yes",
                        **sjr_fields,
                    )
                )
            ] = sjr
            stats["sjr new, yes"] += 1
            continue
        # ambiguous or unmatched: not harvested until the maintainer decides
        include = "pending" if status == "ambiguous" else "no"
        free = tuple(i for i in sjr.issns if i not in by_issn)
        held = [i for i in sjr.issns if i in by_issn]
        if held:
            problems.append(f"ISSN {', '.join(held)} is on another row, so it is left out here")
        tail = "; for the maintainer to decide" if include == "pending" else ""
        add(
            Journal(
                name=sjr.title,
                issn_l="",
                issns=free,
                openalex_source_id="",
                publisher=sjr.publisher,
                association="",
                include=include,
                reason=(
                    f"{note}; {status} in OpenAlex (free lookups, {checked_on}): "
                    f"{'; '.join(problems)}{tail}"
                ),
                origin="sjr",
                **sjr_fields,
            )
        )
        stats[f"sjr {status}, {include}"] += 1

    for i, row in enumerate(rows):
        if row.origin == "topic_share" and row.include == "pending":
            rows[i] = row.updated(
                include="no",
                reason=(
                    f"{RETIRED} (not in the SJR {edition} Communication category); "
                    f"S1 evidence: {row.reason}"
                ),
            )
            stats["topic_share retired -> no"] += 1

    order = {"seed": 0, "aejmc_division": 1, "former_title": 2, "sjr": 3, "topic_share": 4}

    def key(pair: tuple[int, Journal]) -> tuple[int, int, int]:
        index, row = pair
        if row.origin == "sjr":
            return (order["sjr"], int(row.sjr_rank or 0), index)
        return (order.get(row.origin, 9), 0, index)

    return [row for _, row in sorted(enumerate(rows), key=key)], stats


# -- title searches for unmatched SJR journals (P15 D4) ----------------------------------------

SEARCH_FIELDS = "id,display_name,issn_l,issn,host_organization_name,country_code,works_count,type"
SEARCH_CREDITS = 10  # a search costs 10 credits; a list or group-by call costs 1
_PUBLISHER_NOISE = re.compile(
    r"\b(the|of|and|ltd|limited|inc|llc|gmbh|co|publishing|publishers?|press|group|"
    r"editorial|ediciones|editora|verlag|srl|sa|bv)\b"
)


def _norm_publisher(value: str) -> str:
    value = re.sub(r"[^a-z0-9 ]+", " ", (value or "").lower().replace("&", " and "))
    return " ".join(_PUBLISHER_NOISE.sub(" ", value).split())


def publishers_agree(a: str, b: str) -> bool:
    """Loose agreement between two publisher names; a missing name never agrees."""
    na, nb = _norm_publisher(a), _norm_publisher(b)
    if not na or not nb:
        return False
    if na in nb or nb in na:
        return True
    return title_similarity(na, nb) >= 0.6


@dataclass
class SearchResult:
    journal: Journal
    candidates: list[dict[str, Any]] = field(default_factory=list)
    best: dict[str, Any] | None = None
    name_similarity: float = 0.0
    shared_issns: tuple[str, ...] = ()
    publisher_agrees: bool = False

    @property
    def confident(self) -> bool:
        return bool(
            self.best
            and self.name_similarity >= 0.9
            and self.shared_issns
            and self.publisher_agrees
        )

    def report_row(self) -> dict[str, Any]:
        b = self.best or {}
        return {
            "name": self.journal.name,
            "sjr_issns": ";".join(self.journal.issns),
            "sjr_publisher": self.journal.publisher,
            "candidates": len(self.candidates),
            "best_source_id": short_source_id(str(b.get("id", ""))),
            "best_name": b.get("display_name", ""),
            "best_issns": ";".join(b.get("issn") or []),
            "best_publisher": b.get("host_organization_name") or "",
            "best_works_count": b.get("works_count", ""),
            "name_similarity": self.name_similarity,
            "shared_issns": ";".join(self.shared_issns),
            "publisher_agrees": self.publisher_agrees,
            "confident": self.confident,
        }


def unmatched_rows(journals: Sequence[Journal]) -> list[Journal]:
    """The SJR rows left out because no ISSN led to an OpenAlex source."""
    return [
        j
        for j in journals
        if j.origin == "sjr" and j.include == "no" and "unmatched in OpenAlex" in j.reason
    ]


def search_unmatched(client: OpenAlexClient, journals: Sequence[Journal]) -> list[SearchResult]:
    """One OpenAlex source search per unmatched SJR journal, by its title (10 credits each)."""
    from commatlas.config import API_BASE
    from commatlas.harvest import add_params

    out = []
    for j in unmatched_rows(journals):
        url = add_params(f"{API_BASE}/sources", search=j.name, select=SEARCH_FIELDS, per_page=10)
        payload, _ = client.get_json(
            url, purpose="sjr: title search", expected_credits=SEARCH_CREDITS
        )
        result = SearchResult(j, list(payload.get("results") or []))
        scored = []
        for cand in result.candidates:
            issns = {normalize_issn(str(i)) for i in cand.get("issn") or []}
            if cand.get("issn_l"):
                issns.add(normalize_issn(str(cand["issn_l"])))
            shared = tuple(sorted(issns & set(j.issns)))
            sim = round(title_similarity(j.name, str(cand.get("display_name") or "")), 3)
            agree = publishers_agree(j.publisher, str(cand.get("host_organization_name") or ""))
            scored.append(((bool(shared), sim, agree), cand, sim, shared, agree))
        if scored:
            _, best, sim, shared, agree = max(scored, key=lambda s: s[0])
            result.best, result.name_similarity = best, sim
            result.shared_issns, result.publisher_agrees = shared, agree
        out.append(result)
    return out


def apply_search(
    journals: Sequence[Journal], results: Sequence[SearchResult], *, checked_on: str
) -> tuple[list[Journal], int]:
    """Include the confident matches (D4); every other row is unchanged."""
    confident = {(r.journal.name, r.journal.issns): r for r in results if r.confident}
    unmatched = {(j.name, j.issns) for j in unmatched_rows(journals)}
    taken = {i for j in journals for i in j.issns}
    out, added = [], 0
    for j in journals:
        key = (j.name, j.issns)
        r = confident.get(key) if key in unmatched else None
        if r is None:
            out.append(j)
            continue
        b = r.best or {}
        sid = short_source_id(str(b.get("id", "")))
        issn_l = normalize_issn(str(b.get("issn_l") or "")) if b.get("issn_l") else ""
        if not issn_is_valid(issn_l):
            issn_l = r.shared_issns[0]
        extra = [normalize_issn(str(i)) for i in b.get("issn") or []]
        issns = [i for i in dict.fromkeys([issn_l, *j.issns, *extra]) if issn_is_valid(i)]
        issns = [i for i in issns if i in j.issns or i not in taken]
        note = j.reason.split("; unmatched in OpenAlex")[0]
        out.append(
            j.updated(
                include="yes",
                tag_scope="yes",
                openalex_source_id=sid,
                issn_l=issn_l,
                issns=tuple(issns),
                reason=(
                    f"{note}; recovered by an OpenAlex title search ({checked_on}): the name, "
                    f"ISSN {', '.join(r.shared_issns)} and the publisher agree with {sid} "
                    f"({b.get('display_name')!r})"
                ),
            )
        )
        added += 1
    return out, added
