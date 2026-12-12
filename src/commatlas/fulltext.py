"""How many open-license full texts in the tagging scope OpenAlex could serve, and at what cost.

A count for a later reliability study that would read full texts; nothing here reads or
downloads one. Two parts:
- **from a version's works table, no request:** the articles and reviews in the tagging scope
  (``journal_tag_scope`` yes), by year group, and those whose primary location carries
  ``cc-by``, ``cc-by-sa`` or ``public-domain`` (the licenses whose abstracts the release ships);
  whether the table holds a PMCID;
- **one count through the cost-capped client:** the same open-license works in the same
  journals, and those for which OpenAlex holds a cached PDF (``has_content.pdf``) or a parsed
  TEI XML (``has_content.grobid_xml``), by publication year. Each query is one group-by of a
  list (OpenAlex's price: $0.0001), over the journals' ISSNs in batches of at most 100, plus one
  batch by source id for the journals whose sources list no ISSN.

The prices are OpenAlex's help pages as read on 2026-12-12 (``PRICES``). Every output is an
aggregate: no id, title or abstract.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from commatlas.estimate import journal_batches
from commatlas.harvest import add_params, date_filter
from commatlas.journals import Journal

#: The licenses whose works count as open here (the release ships their abstracts).
OPEN_LICENSES = ("cc-by", "cc-by-sa", "public-domain")
TYPES = ("article", "review")
YEAR_GROUPS = (
    (2000, 2004),
    (2005, 2009),
    (2010, 2014),
    (2015, 2019),
    (2020, 2024),
    (2025, 2026),
)
#: The three counts: the open-license works, and those with each kind of cached content.
KINDS = {
    "open_license": {},
    "pdf": {"has_content": {"pdf": True}},
    "grobid_xml": {"has_content": {"grobid_xml": True}},
}
#: OpenAlex's prices and terms, as its help pages gave them on 2026-12-12.
PRICES = {
    "read_utc": "2026-12-12",
    "list_call_usd": 0.0001,
    "content_download_usd": 0.01,
    "free_daily_usd": 1.0,
    "sources": [
        "https://help.openalex.org/access/fulltext/",
        "https://help.openalex.org/access/pricing/",
        "https://help.openalex.org/access/example-costs/",
        "https://help.openalex.org/data/works/attributes/",
        "https://help.openalex.org/data/licenses/",
    ],
}


def year_group(year: int | None) -> str | None:
    if year is None:
        return None
    for lo, hi in YEAR_GROUPS:
        if lo <= year <= hi:
            return f"{lo}-{hi}"
    return None


def _groups() -> list[str]:
    return [f"{lo}-{hi}" for lo, hi in YEAR_GROUPS]


def table_counts(works_path: str) -> dict[str, Any]:
    """The population in a version's works table (no request): every article and review in
    the tagging scope, by year group, and those with an open license, by license."""
    schema = pq.read_schema(works_path)
    columns = ["type", "journal_tag_scope", "publication_year", "primary_license"]
    t = pq.read_table(works_path, columns=columns)
    keep = pc.and_(
        pc.is_in(t["type"], value_set=pa.array(list(TYPES))),
        pc.equal(pc.fill_null(t["journal_tag_scope"], ""), "yes"),
    )
    pop = t.filter(keep).to_pylist()
    by_group: dict[str, Counter[str]] = {g: Counter() for g in _groups()}
    for r in pop:
        g = year_group(r["publication_year"])
        if g is None:
            continue
        by_group[g]["works"] += 1
        if r["primary_license"] in OPEN_LICENSES:
            by_group[g]["open_license"] += 1
            by_group[g][r["primary_license"]] += 1
    pmcid = [n for n in schema.names if "pmc" in n.lower()]
    return {
        "population": len(pop),
        "open_license": sum(1 for r in pop if r["primary_license"] in OPEN_LICENSES),
        "by_license": {
            lic: sum(1 for r in pop if r["primary_license"] == lic) for lic in OPEN_LICENSES
        },
        "by_year_group": {
            g: {k: c.get(k, 0) for k in ("works", "open_license", *OPEN_LICENSES)}
            for g, c in by_group.items()
        },
        "pmcid": ({"column": pmcid[0]} if pmcid else "the works table holds no PMCID column"),
    }


def queries(journals: Sequence[Journal], *, from_date: str, to_date: str) -> list[dict[str, Any]]:
    """Each count's URL: the tagging-scope journals in batches (ISSNs, then source ids), the
    articles and reviews with an open license on their primary location, by kind."""
    from pyalex import Works

    scope = [j for j in journals if j.include == "yes" and j.tag_scope == "yes"]
    by_issn = [j for j in scope if not j.by_source]
    by_source = [j for j in scope if j.by_source]
    batches: list[tuple[str, dict[str, Any]]] = [
        ("issn", {"issn": "|".join(i for j in b for i in j.harvest_issns)})
        for b in journal_batches(by_issn)
    ]
    for start in range(0, len(by_source), 100):
        ids = "|".join(j.openalex_source_id for j in by_source[start : start + 100])
        batches.append(("source_id", {"id": ids}))
    out = []
    for n, (how, source) in enumerate(batches, 1):
        for kind, extra in KINDS.items():
            q = Works().filter(
                primary_location={"source": source, "license": "|".join(OPEN_LICENSES)},
                type="|".join(TYPES),
                **extra,
                **date_filter(from_date=from_date, to_date=to_date),
            )
            out.append({"batch": n, "by": how, "kind": kind, "url": q.url})
    return out


def plan(qs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The calls and their cost before any is made: one group-by of a list a query."""
    calls = len(qs)
    return {
        "batches": len({q["batch"] for q in qs}),
        "calls": calls,
        "cost_usd": round(calls * PRICES["list_call_usd"], 4),
    }


def year_counts(client: Any, url: str, *, purpose: str) -> dict[int, int]:
    """Works by publication year, from one group-by call: OpenAlex returns every group when
    there are fewer than ``per_page`` of them (27 years here), so no cursor is needed."""
    payload, _ = client.get_json(
        add_params(url, group_by="publication_year", per_page=100), purpose=purpose
    )
    groups = payload.get("group_by") or []
    if len(groups) >= 100:
        raise ValueError("100 groups or more: the count needs cursor paging")
    return {int(g["key"]): int(g["count"]) for g in groups if str(g.get("key", "")).isdigit()}


def run(client: Any, qs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Every query once; the counts by kind, by year group and in all (aggregates only)."""
    by_kind: dict[str, Counter[int]] = {k: Counter() for k in KINDS}
    for q in qs:
        by_kind[q["kind"]].update(year_counts(client, q["url"], purpose=f"fulltext {q['kind']}"))
    out: dict[str, Any] = {}
    for kind, years in by_kind.items():
        groups = {g: 0 for g in _groups()}
        for y, n in years.items():
            g = year_group(y)
            if g is not None:
                groups[g] += n
        out[kind] = {"works": sum(groups.values()), "by_year_group": groups}
    return out


def reading_cost(openalex: Mapping[str, Any]) -> dict[str, Any]:
    """What reading every cached file would cost at OpenAlex's price per content download,
    and how many days the free daily budget would take."""
    per = PRICES["content_download_usd"]
    free = PRICES["free_daily_usd"]
    out = {}
    for kind in ("pdf", "grobid_xml"):
        n = openalex[kind]["works"]
        out[kind] = {
            "files": n,
            "usd": round(n * per, 2),
            "days_at_the_free_daily_budget": -(-round(n * per * 100) // round(free * 100)),
        }
    both = openalex["pdf"]["works"] + openalex["grobid_xml"]["works"]
    out["both"] = {"files": both, "usd": round(both * per, 2)}
    return out


def markdown(result: Mapping[str, Any]) -> str:
    """The evidence as a short Markdown note (aggregates only)."""
    t, o, c, p = result["table"], result["openalex"], result["cost"], result["plan"]
    lines = [
        "# Open-license full texts in the tagging scope: a count (2026-12-12)",
        "",
        f"**The population** ({result['version']}'s works table, no request): "
        f"{t['population']:,} articles and reviews in the tagging scope; {t['open_license']:,} "
        "with an open license on their primary location ("
        + ", ".join(f"{k} {v:,}" for k, v in t["by_license"].items())
        + f"). PMCID: {t['pmcid'] if isinstance(t['pmcid'], str) else t['pmcid']['column']}.",
        "",
        f"**The count through the client:** {p['calls']} group-by calls over {p['batches']} "
        f"batches of journals, ${p['cost_usd']:.4f} at OpenAlex's list price.",
        "",
        "| Years | In the table | Open license (table) | Open license (OpenAlex) | Cached PDF | "
        "Parsed TEI XML |",
        "|---|---|---|---|---|---|",
    ]
    for g in _groups():
        row = t["by_year_group"][g]
        lines.append(
            f"| {g} | {row['works']:,} | {row['open_license']:,} | "
            f"{o['open_license']['by_year_group'][g]:,} | {o['pdf']['by_year_group'][g]:,} | "
            f"{o['grobid_xml']['by_year_group'][g]:,} |"
        )
    lines += [
        f"| **All** | **{t['population']:,}** | **{t['open_license']:,}** | "
        f"**{o['open_license']['works']:,}** | **{o['pdf']['works']:,}** | "
        f"**{o['grobid_xml']['works']:,}** |",
        "",
        f"**Reading them all** at ${PRICES['content_download_usd']} a content download: the "
        f"PDFs ${c['pdf']['usd']:,.2f} ({c['pdf']['days_at_the_free_daily_budget']:,} days of "
        f"the free ${PRICES['free_daily_usd']:.0f} a day), the TEI XML "
        f"${c['grobid_xml']['usd']:,.2f}, both ${c['both']['usd']:,.2f}.",
        "",
        "**Terms.** OpenAlex's cache covers open-access works, and \"the PDFs retain their "
        'original copyright. OpenAlex does not grant any additional rights to the content." '
        "Each work's own license decides what may be done with its text. Any API key, a free "
        "one included, can download, metered like any other call. The help pages give one "
        "price for a content download; the XML is assumed to cost the same as the PDF.",
        "",
        "Prices and terms: OpenAlex's help pages, read on "
        + PRICES["read_utc"]
        + ": "
        + ", ".join(PRICES["sources"])
        + ".",
    ]
    return "\n".join(lines) + "\n"
