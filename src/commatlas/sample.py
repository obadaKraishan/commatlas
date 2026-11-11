"""Seeded, stratified samples for manual checks. No model is called.

``language_sample`` draws works to check OpenAlex's declared language by hand (the roadmap's
language check). The population is the tagging scope (articles and reviews, decision D5). The
strata are the declared language (the most frequent ones, the rest pooled as ``other``,
missing values included) crossed with the decade of publication. Each stratum gets an equal
share of the sample, so rare languages are checked too; a stratum smaller than its share
gives what it has, and the rest goes to the largest strata. ``weight`` is the number of works
each sampled work stands for, so an overall error rate can be estimated.
"""

from __future__ import annotations

import csv
import random
from collections import Counter, defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

COLUMNS = [
    "id",
    "doi",
    "title",
    "declared_language",
    "decade",
    "journal",
    "stratum",
    "stratum_size",
    "weight",
    "manual_language",
]
DEFAULT_TYPES = ("article", "review")


def decade(year: int | None) -> str | None:
    return f"{year // 10 * 10}s" if isinstance(year, int) else None


def allocate(sizes: dict[str, int], n: int) -> dict[str, int]:
    """Equal allocation of ``n`` over strata, capped by size, the rest to the largest strata.

    Ties are broken by the stratum name, so the result does not depend on dictionary order.
    """
    strata = sorted(sizes, key=lambda s: (-sizes[s], s))
    if not strata:
        return {}
    base, extra = divmod(n, len(strata))
    take = {s: min(sizes[s], base + (1 if i < extra else 0)) for i, s in enumerate(strata)}
    short = n - sum(take.values())
    while short > 0:
        room = [s for s in strata if take[s] < sizes[s]]
        if not room:
            break
        for s in room:
            if short == 0:
                break
            take[s] += 1
            short -= 1
    return {s: k for s, k in take.items() if k > 0}


def language_sample(
    table: Path,
    *,
    n: int = 50,
    seed: int = 20261111,
    types: Sequence[str] = DEFAULT_TYPES,
    top_languages: int = 4,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, int]]]:
    """Sample rows and the strata (size and sample count per stratum) from the works table."""
    data = pq.read_table(
        table, columns=["id", "doi", "title", "language", "publication_year", "type", "source_name"]
    ).to_pylist()
    pool = [r for r in data if r["type"] in types and decade(r["publication_year"])]
    counts = Counter(r["language"] for r in pool if r["language"])
    top = [lang for lang, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    top = top[:top_languages]
    members: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in pool:
        group = r["language"] if r["language"] in top else "other"
        members[f"{group}/{decade(r['publication_year'])}"].append(r)
    sizes = {s: len(rows) for s, rows in members.items()}
    plan = allocate(sizes, n)
    rng = random.Random(seed)
    picked: list[dict[str, Any]] = []
    for stratum in sorted(plan):
        rows = sorted(members[stratum], key=lambda r: r["id"])
        for r in sorted(rng.sample(rows, plan[stratum]), key=lambda r: r["id"]):
            picked.append(
                {
                    "id": r["id"],
                    "doi": r["doi"] or "",
                    "title": r["title"] or "",
                    "declared_language": r["language"] or "",
                    "decade": decade(r["publication_year"]),
                    "journal": r["source_name"] or "",
                    "stratum": stratum,
                    "stratum_size": sizes[stratum],
                    "weight": round(sizes[stratum] / plan[stratum], 3),
                    "manual_language": "",
                }
            )
    strata = {s: {"works": sizes[s], "sampled": plan.get(s, 0)} for s in sorted(sizes)}
    return picked, strata


def write_sample(rows: Sequence[dict[str, Any]], path: Path, *, overwrite: bool = False) -> None:
    """Write the sample CSV. An existing file is kept unless ``overwrite``: it may hold checks."""
    path = Path(path)
    if path.exists() and not overwrite:
        raise FileExistsError(
            f"{path} exists and may hold manual checks; pass --force to replace it"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
