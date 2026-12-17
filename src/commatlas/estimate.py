"""Counts and cost estimates from cheap OpenAlex group-by queries.

A group-by on a list costs 1 credit ($0.0001) per page of groups, so a backfill can be sized
before any works are downloaded.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from commatlas.client import OpenAlexClient
from commatlas.harvest import DEFAULT_PER_PAGE, add_params, works_query, works_query_source
from commatlas.journals import Journal, short_source_id
from commatlas.usage import credits_to_usd


def group_counts(
    client: OpenAlexClient, query_url: str, group_by: str, *, purpose: str
) -> list[dict[str, Any]]:
    """Every group of a query, following group-by cursor paging. Returns key, name and count.

    Cursor paging is what makes the list complete: without a cursor OpenAlex returns only the
    top ``per_page`` groups by count, and with one it returns all groups in key order, not by
    count (checked live on 2026-11-11). So there is no early stop by count.
    """
    groups: list[dict[str, Any]] = []
    cursor: str | None = "*"
    while cursor is not None:
        url = add_params(query_url, group_by=group_by, per_page=100, cursor=cursor)
        payload, _ = client.get_json(url, purpose=purpose)
        page = payload.get("group_by") or []
        groups.extend(
            {
                "key": str(g.get("key", "")),
                "name": str(g.get("key_display_name", "")),
                "count": int(g.get("count", 0)),
            }
            for g in page
        )
        cursor = (payload.get("meta") or {}).get("next_cursor") if page else None
    return groups


def count(client: OpenAlexClient, query_url: str, *, purpose: str) -> int:
    """``meta.count`` of a query, from a one-result page (1 credit)."""
    payload, _ = client.get_json(add_params(query_url, per_page=1), purpose=purpose)
    return int((payload.get("meta") or {}).get("count", 0))


#: From the smoke run of 2026-11-11 (JoC 2024): 915,951 bytes of JSONL for 52 works, and 5.71 times
#: smaller with gzip at level 6. Recent records are the largest, so these are upper estimates.
DEFAULT_BYTES_PER_WORK = 17_614
DEFAULT_GZIP_RATIO = 5.71
DEFAULT_SECONDS_PER_PAGE_HIGH = 2.0


@dataclass
class JournalEstimate:
    name: str
    issn_l: str
    source_id: str
    works: int
    pages: int
    origin: str = ""
    sjr_quartile: str = ""


@dataclass
class GroupEstimate:
    journals: int = 0
    works: int = 0
    pages: int = 0
    credits: int = 0
    cost_usd: float = 0.0
    minutes_low: float = 0.0
    minutes_high: float = 0.0
    gb_uncompressed: float = 0.0
    gb_gzip: float = 0.0


@dataclass
class BackfillEstimate:
    from_date: str
    to_date: str
    per_page: int
    seconds_per_page: float
    seconds_per_page_high: float = DEFAULT_SECONDS_PER_PAGE_HIGH
    bytes_per_work: int = DEFAULT_BYTES_PER_WORK
    gzip_ratio: float = DEFAULT_GZIP_RATIO
    journals: list[JournalEstimate] = field(default_factory=list)
    unmatched_sources: list[dict[str, Any]] = field(default_factory=list)
    shared_sources: list[str] = field(default_factory=list)
    works: int = 0
    unmatched_works: int = 0
    pages: int = 0
    credits: int = 0
    cost_usd: float = 0.0
    seconds: float = 0.0
    seconds_high: float = 0.0
    bytes_uncompressed: int = 0
    bytes_gzip: int = 0
    gb_uncompressed: float = 0.0
    gb_gzip: float = 0.0
    by_origin: dict[str, GroupEstimate] = field(default_factory=dict)
    by_sjr_quartile: dict[str, GroupEstimate] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def group(self, journals: Sequence[JournalEstimate]) -> GroupEstimate:
        works = sum(j.works for j in journals)
        pages = sum(j.pages for j in journals)
        raw = works * self.bytes_per_work
        return GroupEstimate(
            journals=len(journals),
            works=works,
            pages=pages,
            credits=pages,
            cost_usd=credits_to_usd(pages),
            minutes_low=round(pages * self.seconds_per_page / 60, 1),
            minutes_high=round(pages * self.seconds_per_page_high / 60, 1),
            gb_uncompressed=round(raw / 1e9, 2),
            gb_gzip=round(raw / self.gzip_ratio / 1e9, 2),
        )


def journal_batches(journals: Sequence[Journal], limit: int = 100) -> list[list[Journal]]:
    """Journals in groups whose ISSNs fit one OR filter, never splitting a journal's ISSNs.

    A journal split across two group-by calls would have its works counted in both.
    """
    batches: list[list[Journal]] = []
    current: list[Journal] = []
    size = 0
    for journal in journals:
        n = len(journal.harvest_issns)
        if n > limit:
            raise ValueError(f"{journal.name} has {n} ISSNs, more than one filter allows")
        if current and size + n > limit:
            batches.append(current)
            current, size = [], 0
        current.append(journal)
        size += n
    if current:
        batches.append(current)
    return batches


def estimate_backfill(
    client: OpenAlexClient,
    journals: Sequence[Journal],
    *,
    from_date: str,
    to_date: str,
    per_page: int = DEFAULT_PER_PAGE,
    seconds_per_page: float,
    seconds_per_page_high: float = DEFAULT_SECONDS_PER_PAGE_HIGH,
    bytes_per_work: int = DEFAULT_BYTES_PER_WORK,
    gzip_ratio: float = DEFAULT_GZIP_RATIO,
) -> BackfillEstimate:
    """Works per journal from group-bys over at most 100 ISSNs each; pages, cost, time and size.

    Each journal is harvested on its own, so its pages are ceil(works / per_page), and a
    journal with no works still costs one call. Works under a source id that is not in the
    list, but shares a listed ISSN, are reported as ``unmatched_sources``. The harvest by ISSN
    collects them too, so they count in ``unmatched_works``, not in any journal. A listed source
    seen in two batches (an ISSN shared between rows) is counted once and named in
    ``shared_sources``.
    """
    by_source = {j.openalex_source_id: j for j in journals}
    counts: dict[str, int] = {}
    unmatched: dict[str, dict[str, Any]] = {}
    shared: list[str] = []
    batches = [
        works_query(
            [i for j in batch for i in j.harvest_issns], from_date=from_date, to_date=to_date
        )
        for batch in journal_batches([j for j in journals if not getattr(j, "by_source", False)])
    ]
    by_source_rows = [j for j in journals if getattr(j, "by_source", False)]
    for start in range(0, len(by_source_rows), 100):
        ids = "|".join(j.openalex_source_id for j in by_source_rows[start : start + 100])
        batches.append(works_query_source(ids, from_date=from_date, to_date=to_date))
    for query in batches:
        url = query.url
        for group in group_counts(
            client, url, "primary_location.source.id", purpose="estimate backfill"
        ):
            sid = short_source_id(group["key"])
            if sid in by_source:
                if sid in counts:
                    shared.append(sid)
                    continue
                counts[sid] = group["count"]
            elif sid not in unmatched or unmatched[sid]["works"] < group["count"]:
                unmatched[sid] = {"source_id": sid, "name": group["name"], "works": group["count"]}
    est = BackfillEstimate(
        from_date=from_date,
        to_date=to_date,
        per_page=per_page,
        seconds_per_page=seconds_per_page,
        seconds_per_page_high=seconds_per_page_high,
        bytes_per_work=bytes_per_work,
        gzip_ratio=gzip_ratio,
        unmatched_sources=sorted(unmatched.values(), key=lambda u: -u["works"]),
        shared_sources=sorted(set(shared)),
    )
    for journal in journals:
        works = counts.get(journal.openalex_source_id, 0)
        pages = max(1, math.ceil(works / per_page))
        est.journals.append(
            JournalEstimate(
                journal.name,
                getattr(journal, "key", journal.issn_l),
                journal.openalex_source_id,
                works,
                pages,
                journal.origin,
                journal.sjr_quartile,
            )
        )
    est.unmatched_works = sum(u["works"] for u in est.unmatched_sources)
    total = est.group(est.journals)
    est.works = total.works + est.unmatched_works
    est.pages = total.pages + math.ceil(est.unmatched_works / per_page)
    est.credits = est.pages
    est.cost_usd = credits_to_usd(est.credits)
    est.seconds = round(est.pages * seconds_per_page, 1)
    est.seconds_high = round(est.pages * seconds_per_page_high, 1)
    est.bytes_uncompressed = est.works * bytes_per_work
    est.bytes_gzip = round(est.bytes_uncompressed / gzip_ratio)
    est.gb_uncompressed = round(est.bytes_uncompressed / 1e9, 2)
    est.gb_gzip = round(est.bytes_gzip / 1e9, 2)
    for attr, key in (("by_origin", "origin"), ("by_sjr_quartile", "sjr_quartile")):
        names = sorted({getattr(j, key) or "none" for j in est.journals})
        setattr(
            est,
            attr,
            {
                name: est.group([j for j in est.journals if (getattr(j, key) or "none") == name])
                for name in names
            },
        )
    return est


def seconds_per_page_from_log(rows: Sequence[dict[str, str]], *, purpose_prefix: str) -> float:
    """Median elapsed seconds of successful logged calls whose purpose starts with a prefix."""
    times = [
        float(r["elapsed_s"])
        for r in rows
        if r.get("status") == "200"
        and r.get("purpose", "").startswith(purpose_prefix)
        and r.get("elapsed_s")
    ]
    if not times:
        raise ValueError(f"no successful '{purpose_prefix}' calls in the usage log")
    return round(statistics.median(times), 3)
