"""Verify journal rows against OpenAlex, and propose journals from the Communication subfield.

Verification uses free single-record lookups (``/sources/issn:<ISSN>``). Proposals come from
cheap group-by queries:

1. Works since the start date whose primary topic is in the Communication subfield (OpenAlex
   subfield 3315), from journal sources, grouped by source.
2. For each candidate source, its works since the start date: all of them, and those with any
   primary topic (domains 1 to 4).
3. A source is proposed when it has at least ``min_works`` works and more than ``min_share``
   of its topic-classified works are in Communication.
"""

from __future__ import annotations

import csv
import difflib
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from pyalex import Works

from commatlas.client import HTTPStatusError, OpenAlexClient
from commatlas.config import API_BASE
from commatlas.estimate import group_counts
from commatlas.harvest import add_params, date_filter
from commatlas.journals import Journal, issn_is_valid, normalize_issn, short_source_id

COMMUNICATION_SUBFIELD = "3315"
ALL_DOMAINS = "1|2|3|4"
SOURCE_FIELDS = (
    "id,display_name,issn_l,issn,host_organization_name,type,country_code,is_in_doaj,"
    "works_count,societies"
)


def _norm_title(value: str) -> str:
    value = value.lower().replace("&", " and ")
    value = re.sub(r"^the\s+", "", value)
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def title_similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, _norm_title(a), _norm_title(b)).ratio()


def source_by_issn(
    client: OpenAlexClient, issn: str, *, purpose: str = "verify source"
) -> dict[str, Any] | None:
    """The source record for an ISSN (a free single-record lookup), or None on 404."""
    url = f"{API_BASE}/sources/issn:{normalize_issn(issn)}"
    try:
        payload, _ = client.get_json(url, purpose=purpose, expected_credits=0)
    except HTTPStatusError as exc:
        if exc.status == 404:
            return None
        raise
    return payload


def source_by_id(client: OpenAlexClient, source_id: str) -> dict[str, Any] | None:
    url = f"{API_BASE}/sources/{short_source_id(source_id)}"
    try:
        payload, _ = client.get_json(url, purpose="verify source", expected_credits=0)
    except HTTPStatusError as exc:
        if exc.status == 404:
            return None
        raise
    return payload


@dataclass
class Verification:
    name: str
    ok: bool
    problems: list[str]
    source_id: str = ""
    openalex_name: str = ""
    issn_l: str = ""
    issns: tuple[str, ...] = ()
    publisher: str = ""
    societies: tuple[str, ...] = ()
    similarity: float = 0.0


def verify_journal(
    client: OpenAlexClient, journal: Journal, *, min_similarity: float = 0.85
) -> Verification:
    """Check a row against OpenAlex with free lookups.

    The checks:
    - Every ISSN resolves to one source.
    - That source's ISSN-L resolves to it too.
    - Its name matches the row's name.
    - The row's issn_l and source id, when set, agree with it.
    """
    problems: list[str] = []
    lookups = list(dict.fromkeys(journal.harvest_issns))
    if not lookups:
        return Verification(journal.name, False, ["no ISSN to look up"])
    records: dict[str, dict[str, Any] | None] = {i: source_by_issn(client, i) for i in lookups}
    found = {i: r for i, r in records.items() if r}
    if not found:
        return Verification(journal.name, False, [f"no OpenAlex source for {', '.join(lookups)}"])
    for issn, record in records.items():
        if record is None:
            problems.append(f"ISSN {issn} has no OpenAlex source")
    ids = {short_source_id(str(r.get("id", ""))) for r in found.values()}
    if len(ids) > 1:
        problems.append(f"the ISSNs resolve to different sources: {sorted(ids)}")
    record = next(iter(found.values()))
    sid = short_source_id(str(record.get("id", "")))
    issn_l = normalize_issn(str(record.get("issn_l") or ""))
    if issn_l and issn_l not in records:
        by_l = source_by_issn(client, issn_l)
        if by_l is None or short_source_id(str(by_l.get("id", ""))) != sid:
            problems.append(f"the ISSN-L {issn_l} does not resolve to {sid}")
    name = str(record.get("display_name") or "")
    similarity = title_similarity(journal.name, name)
    if similarity < min_similarity:
        problems.append(f"name mismatch: OpenAlex calls {sid} {name!r} ({similarity:.2f})")
    if journal.issn_l and issn_l and journal.issn_l != issn_l:
        problems.append(f"issn_l is {journal.issn_l} here but {issn_l} in OpenAlex")
    if journal.openalex_source_id and journal.openalex_source_id != sid:
        problems.append(f"source id is {journal.openalex_source_id} here but {sid} in OpenAlex")
    societies = tuple(
        str(s.get("organization", "")) for s in record.get("societies") or [] if isinstance(s, dict)
    )
    return Verification(
        name=journal.name,
        ok=not problems,
        problems=problems,
        source_id=sid,
        openalex_name=name,
        issn_l=issn_l,
        issns=tuple(normalize_issn(i) for i in record.get("issn") or []),
        publisher=str(record.get("host_organization_name") or ""),
        societies=societies,
        similarity=round(similarity, 3),
    )


def apply_verification(journal: Journal, result: Verification) -> Journal:
    """Fill a row's OpenAlex fields from a verification (only when the name matched)."""
    if not result.source_id or any(p.startswith("name mismatch") for p in result.problems):
        return journal
    issns = tuple(dict.fromkeys([*result.issns, *journal.issns]))
    if result.issn_l and result.issn_l not in issns:
        issns = (result.issn_l, *issns)
    return journal.updated(
        issn_l=result.issn_l or journal.issn_l,
        issns=issns,
        openalex_source_id=result.source_id,
        publisher=journal.publisher or result.publisher,
    )


@dataclass
class Candidate:
    source_id: str
    name: str
    communication_works: int
    works_with_topic: int = 0
    works: int = 0
    share: float = 0.0
    issn_l: str = ""
    issns: tuple[str, ...] = ()
    publisher: str = ""
    country_code: str = ""
    is_in_doaj: bool | None = None

    @property
    def tier(self) -> str:
        return "strong" if self.share >= 0.75 else "majority"

    def to_dict(self) -> dict[str, Any]:
        row = asdict(self)
        row["issns"] = ";".join(self.issns)
        row["tier"] = self.tier
        return row

    def to_journal(self, since_year: int) -> Journal:
        """A pending row. Invalid ISSNs from OpenAlex are left out and named in the reason."""
        valid = tuple(i for i in self.issns if issn_is_valid(i))
        invalid = [i for i in self.issns if not issn_is_valid(i)]
        issn_l = self.issn_l if self.issn_l and issn_is_valid(self.issn_l) else ""
        reason = (
            f"OpenAlex proposal ({self.tier}): {self.share:.0%} of "
            f"{self.works_with_topic:,} topic-classified works since {since_year} are in the "
            f"Communication subfield (3315); {self.works:,} works since {since_year}"
        )
        if invalid:
            reason += f"; OpenAlex lists invalid ISSN {', '.join(invalid)} (check digit), left out"
        if self.issn_l and not issn_l:
            reason += "; set the ISSN-L by hand"
        if not valid:
            reason += "; no ISSN in OpenAlex, so it cannot be harvested by ISSN"
        return Journal(
            name=self.name,
            issn_l=issn_l,
            issns=valid,
            openalex_source_id=self.source_id,
            publisher=self.publisher,
            association="",
            include="pending",
            reason=reason,
            origin="topic_share",
        )


def _works_url(**filters: Any) -> str:
    return Works().filter(**filters).url


def communication_sources(
    client: OpenAlexClient, *, from_date: str, to_date: str
) -> dict[str, Candidate]:
    """Journal sources with works whose primary topic is in Communication, with those counts."""
    url = _works_url(
        primary_topic={"subfield": {"id": COMMUNICATION_SUBFIELD}},
        primary_location={"source": {"type": "journal"}},
        **date_filter(from_date=from_date, to_date=to_date),
    )
    out: dict[str, Candidate] = {}
    for group in group_counts(
        client, url, "primary_location.source.id", purpose="propose: communication works"
    ):
        sid = short_source_id(group["key"])
        if sid and sid.startswith("S"):
            out[sid] = Candidate(sid, group["name"], group["count"])
    return out


def source_work_counts(
    client: OpenAlexClient,
    source_ids: Sequence[str],
    *,
    from_date: str,
    to_date: str,
    with_topic: bool,
) -> dict[str, int]:
    """Works since the start date per source (100 sources per group-by call)."""
    counts: dict[str, int] = {}
    for start in range(0, len(source_ids), 100):
        chunk = list(source_ids[start : start + 100])
        filters: dict[str, Any] = {
            "primary_location": {"source": {"id": "|".join(chunk)}},
            **date_filter(from_date=from_date, to_date=to_date),
        }
        if with_topic:
            filters["primary_topic"] = {"domain": {"id": ALL_DOMAINS}}
        purpose = "propose: works with a topic" if with_topic else "propose: all works"
        for group in group_counts(
            client, _works_url(**filters), "primary_location.source.id", purpose=purpose
        ):
            counts[short_source_id(group["key"])] = group["count"]
    return counts


def source_records(client: OpenAlexClient, source_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
    """Source metadata, 100 per list call (1 credit each), with only the fields needed."""
    records: dict[str, dict[str, Any]] = {}
    for start in range(0, len(source_ids), 100):
        chunk = list(source_ids[start : start + 100])
        url = add_params(
            f"{API_BASE}/sources",
            filter="openalex:" + "|".join(chunk),
            select=SOURCE_FIELDS,
            per_page=100,
        )
        payload, _ = client.get_json(url, purpose="propose: source metadata")
        for record in payload.get("results") or []:
            records[short_source_id(str(record.get("id", "")))] = record
    return records


def propose_journals(
    client: OpenAlexClient,
    known: Sequence[Journal],
    *,
    from_date: str,
    to_date: str,
    min_works: int = 200,
    min_share: float = 0.5,
) -> tuple[list[Candidate], dict[str, int], list[Candidate]]:
    """Candidates not already in ``known``, sorted by Communication works.

    Also returns stats, and every checked source (``pool``, with its share) so that other
    thresholds can be compared without new calls.
    """
    # A share above min_share of at least min_works works needs more than min_works * min_share
    # Communication works (works_with_topic <= works), so smaller sources are never checked.
    floor = int(min_works * min_share) + 1
    comm = communication_sources(client, from_date=from_date, to_date=to_date)
    known_ids = {j.openalex_source_id for j in known if j.openalex_source_id}
    known_issns = {i for j in known for i in j.issns}
    pool = sorted(sid for sid, c in comm.items() if c.communication_works >= floor)
    with_topic = source_work_counts(
        client, pool, from_date=from_date, to_date=to_date, with_topic=True
    )
    totals = source_work_counts(
        client, pool, from_date=from_date, to_date=to_date, with_topic=False
    )
    passing: list[Candidate] = []
    for sid in pool:
        cand = comm[sid]
        cand.works_with_topic = with_topic.get(sid, 0)
        cand.works = totals.get(sid, 0)
        cand.share = (
            cand.communication_works / cand.works_with_topic if cand.works_with_topic else 0
        )
        if cand.works >= min_works and cand.share > min_share:
            passing.append(cand)
    meta = source_records(client, [c.source_id for c in passing])
    proposals: list[Candidate] = []
    for cand in passing:
        record = meta.get(cand.source_id, {})
        cand.name = str(record.get("display_name") or cand.name)
        cand.issn_l = (
            normalize_issn(str(record.get("issn_l") or "")) if record.get("issn_l") else ""
        )
        cand.issns = tuple(normalize_issn(i) for i in record.get("issn") or [])
        if cand.issn_l and cand.issn_l not in cand.issns:
            cand.issns = (cand.issn_l, *cand.issns)
        cand.publisher = str(record.get("host_organization_name") or "")
        cand.country_code = str(record.get("country_code") or "")
        cand.is_in_doaj = record.get("is_in_doaj")
        if cand.source_id in known_ids or (cand.issns and set(cand.issns) & known_issns):
            continue
        proposals.append(cand)
    proposals.sort(key=lambda c: (-c.communication_works, c.name))
    stats = {
        "sources_with_communication_works": len(comm),
        "communication_floor": floor,
        "sources_checked": len(pool),
        "sources_passing": len(passing),
        "already_listed": len(passing) - len(proposals),
        "proposed": len(proposals),
    }
    return proposals, stats, [comm[sid] for sid in pool]


def merge_proposals(
    journals: Sequence[Journal], proposals: Sequence[Candidate], *, since_year: int
) -> tuple[list[Journal], list[Candidate]]:
    """Append proposals as include=pending rows, skipping any whose ISSNs or source id are taken.

    Returns the new list and the skipped candidates (for example, two OpenAlex source records
    that share an ISSN).
    """
    out = list(journals)
    taken_ids = {j.openalex_source_id for j in out if j.openalex_source_id}
    taken_issns = {i for j in out for i in j.issns}
    skipped: list[Candidate] = []
    for cand in proposals:
        if cand.source_id in taken_ids or set(cand.issns) & taken_issns:
            skipped.append(cand)
            continue
        row = cand.to_journal(since_year)
        out.append(row)
        taken_ids.add(cand.source_id)
        taken_issns.update(row.issns)
    return out, skipped


def candidates_from_csv(path: Path) -> list[Candidate]:
    """Read candidates back from an evidence CSV written by ``Candidate.to_dict``."""
    out: list[Candidate] = []
    with Path(path).open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            doaj = row.get("is_in_doaj", "")
            out.append(
                Candidate(
                    source_id=row["source_id"],
                    name=row["name"],
                    communication_works=int(row["communication_works"]),
                    works_with_topic=int(row["works_with_topic"]),
                    works=int(row["works"]),
                    share=float(row["share"]),
                    issn_l=row.get("issn_l", ""),
                    issns=tuple(i for i in row.get("issns", "").split(";") if i),
                    publisher=row.get("publisher", ""),
                    country_code=row.get("country_code", ""),
                    is_in_doaj=None if doaj in ("", "None") else doaj == "True",
                )
            )
    return out
