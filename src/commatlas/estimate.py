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
from commatlas.harvest import DEFAULT_PER_PAGE, add_params, works_query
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


@dataclass
class JournalEstimate:
    name: str
    issn_l: str
    source_id: str
    works: int
    pages: int


@dataclass
class BackfillEstimate:
    from_date: str
    to_date: str
    per_page: int
    seconds_per_page: float
    journals: list[JournalEstimate] = field(default_factory=list)
    unmatched_sources: list[dict[str, Any]] = field(default_factory=list)
    works: int = 0
    pages: int = 0
    credits: int = 0
    cost_usd: float = 0.0
    seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def estimate_backfill(
    client: OpenAlexClient,
    journals: Sequence[Journal],
    *,
    from_date: str,
    to_date: str,
    per_page: int = DEFAULT_PER_PAGE,
    seconds_per_page: float,
) -> BackfillEstimate:
    """Works per journal from one group-by per 100 ISSNs; pages, cost and time from those counts.

    Each journal is harvested on its own, so its pages are ceil(works / per_page), and a
    journal with no works still costs one call. Sources matched by an ISSN but missing from
    the list (duplicate source records, for example) are reported, not counted.
    """
    by_source = {j.openalex_source_id: j for j in journals}
    counts: dict[str, int] = {}
    unmatched: list[dict[str, Any]] = []
    issns = [i for j in journals for i in j.harvest_issns]
    for start in range(0, len(issns), 100):
        url = works_query(issns[start : start + 100], from_date=from_date, to_date=to_date).url
        for group in group_counts(
            client, url, "primary_location.source.id", purpose="estimate backfill"
        ):
            sid = short_source_id(group["key"])
            if sid in by_source:
                counts[sid] = counts.get(sid, 0) + group["count"]
            else:
                unmatched.append({"source_id": sid, "name": group["name"], "works": group["count"]})
    est = BackfillEstimate(
        from_date=from_date,
        to_date=to_date,
        per_page=per_page,
        seconds_per_page=seconds_per_page,
        unmatched_sources=unmatched,
    )
    for journal in journals:
        works = counts.get(journal.openalex_source_id, 0)
        pages = max(1, math.ceil(works / per_page))
        est.journals.append(
            JournalEstimate(journal.name, journal.issn_l, journal.openalex_source_id, works, pages)
        )
    est.works = sum(j.works for j in est.journals)
    est.pages = sum(j.pages for j in est.journals)
    est.credits = est.pages
    est.cost_usd = credits_to_usd(est.credits)
    est.seconds = round(est.pages * seconds_per_page, 1)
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
