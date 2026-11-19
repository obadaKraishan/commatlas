"""Seeded, stratified samples for manual work: the language check and the gold set. No model is
called.

``sample_gold`` (P15 D10) draws the gold set of 300 works and a 30-work pilot.
- **The population:** articles and reviews in English, with an abstract, in a journal with
  tag_scope=yes, not excluded.
- **The cells:** the journal's SJR quartile group (Q1 to Q4, or none) crossed with the decade.
- **The gold set:** proportional allocation with at least 10 per cell.
- **The pilot:** 2 per cell, drawn from what the gold set leaves, so the two never overlap.
- **Weights** (N_h / n_h) are recorded for prediction-powered inference at S4.
- **A later draw that keeps the pilot** (``pilot_rows``): the pilot rows of an earlier design
  are copied unchanged, and the gold set is drawn from the population without them. Its
  ``cell_population`` and weights are then over the works that could be drawn.
- **English** is ``tag_language`` (the declared language, corrected by the language check)
  when the table has it, and the declared ``language`` otherwise.
- **The coding sheets** (``coding_sheet``) hold titles and abstracts, so they stay in the
  gitignored ``data/interim/``. The design file (ids and weights only) is tracked.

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


# -- the gold set (P15 D10) -----------------------------------------------------------------

QUARTILE_GROUPS = ("Q1", "Q2", "Q3", "Q4", "none")
DECADES = ("2000s", "2010s", "2020s")
GOLD_SEED = 20261111
DESIGN_COLUMNS = [
    "id",
    "sample",
    "quartile_group",
    "decade",
    "cell_population",
    "cell_sample",
    "weight",
    "seed",
]


def language_column(table: Path) -> str:
    """``tag_language`` when the table has it (written by ``normalize`` since the language
    check), else the declared ``language``."""
    return "tag_language" if "tag_language" in pq.read_schema(table).names else "language"


def gold_population(table: Path) -> dict[str, list[str]]:
    """Work ids per cell ("Q1/2000s" …) of the gold-set population.

    Articles and reviews in English (``language_column``), with an abstract, in a journal with
    tag_scope=yes, and not excluded. The cell is the journal's SJR quartile group crossed with
    the decade."""
    import pyarrow.compute as pc

    lang = language_column(table)
    t = pq.read_table(
        table,
        columns=[
            "id",
            "type",
            lang,
            "has_abstract",
            "journal_tag_scope",
            "excluded",
            "journal_sjr_quartile",
            "publication_year",
        ],
    )
    keep = pc.and_(
        pc.and_(pc.is_in(t["type"], pa_strings(["article", "review"])), pc.equal(t[lang], "en")),
        pc.and_(
            pc.and_(pc.equal(t["has_abstract"], True), pc.equal(t["journal_tag_scope"], "yes")),
            pc.invert(pc.fill_null(t["excluded"], False)),
        ),
    )
    cells: defaultdict[str, list[str]] = defaultdict(list)
    for r in t.filter(pc.fill_null(keep, False)).to_pylist():
        cells[f"{r['journal_sjr_quartile'] or 'none'}/{decade(r['publication_year'])}"].append(
            r["id"]
        )
    return {c: sorted(ids) for c, ids in sorted(cells.items())}


def pa_strings(values: Sequence[str]) -> Any:
    import pyarrow as pa

    return pa.array(values, pa.string())


def allocate_proportional(sizes: dict[str, int], n: int, minimum: int) -> dict[str, int]:
    """Proportional allocation with at least ``minimum`` per cell (or the whole cell if smaller).

    Cells whose proportional share is below the minimum are fixed at it; the rest of ``n`` is
    shared among the other cells in proportion to their sizes, by largest remainder. Ties go to
    the larger cell, then to the cell name, so the result does not depend on dictionary order."""
    cells = {c: s for c, s in sizes.items() if s > 0}
    if sum(min(minimum, s) for s in cells.values()) > n:
        raise ValueError(f"{len(cells)} cells at {minimum} each need more than n={n}")
    if sum(cells.values()) < n:
        raise ValueError(f"the population ({sum(cells.values())}) is smaller than n={n}")
    fixed: dict[str, int] = {}
    free = dict(cells)
    while True:
        left = n - sum(fixed.values())
        total = sum(free.values())
        small = [c for c, s in free.items() if left * s / total < minimum]
        if not small:
            break
        for c in small:
            fixed[c] = min(minimum, free.pop(c))
    left = n - sum(fixed.values())
    total = sum(free.values())
    quota = {c: left * s / total for c, s in free.items()}
    take = {c: min(free[c], int(q)) for c, q in quota.items()}
    order = sorted(free, key=lambda c: (-(quota[c] - int(quota[c])), -free[c], c))
    short = left - sum(take.values())
    for c in order:
        if short == 0:
            break
        if take[c] < free[c]:
            take[c] += 1
            short -= 1
    return {**fixed, **take}


def equal_allocation(sizes: dict[str, int], n: int) -> dict[str, int]:
    """``n`` shared equally over the cells, capped by size; the remainder to the larger cells."""
    return allocate(sizes, n)


def sample_gold(
    cells: dict[str, list[str]],
    *,
    n: int = 300,
    pilot: int = 30,
    minimum: int = 10,
    seed: int = GOLD_SEED,
    pilot_rows: Sequence[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, int]]]:
    """Draw the gold set, then the pilot from the works the gold set left (no overlap).

    Returns the design rows (one per sampled work, with its weight) and, per cell, the
    population and the gold and pilot counts. Weights: N_h / n_h for the gold set, and
    (N_h - n_h) / pilot_h for the pilot.

    With ``pilot_rows`` (the pilot of an earlier design), no pilot is drawn: those rows are
    copied unchanged, and the gold set is drawn from each cell without them. N_h is then the
    cell's works without the pilot ones, and the table counts the kept pilot by its cells."""
    if pilot_rows is not None:
        return _sample_gold_keeping(cells, pilot_rows, n=n, minimum=minimum, seed=seed)
    sizes = {c: len(ids) for c, ids in cells.items()}
    gold_alloc = allocate_proportional(sizes, n, minimum)
    rng = random.Random(seed)
    rows: list[dict[str, Any]] = []
    left: dict[str, list[str]] = {}
    for c in sorted(gold_alloc):
        picked = set(rng.sample(cells[c], gold_alloc[c]))
        left[c] = [i for i in cells[c] if i not in picked]
        for wid in sorted(picked):
            rows.append(
                _design_row(wid, "gold", c, sizes[c], gold_alloc[c], sizes[c] / gold_alloc[c], seed)
            )
    for c in sorted(set(cells) - set(gold_alloc)):
        left[c] = list(cells[c])
    pilot_alloc = equal_allocation({c: len(ids) for c, ids in left.items()}, pilot)
    for c in sorted(pilot_alloc):
        for wid in sorted(rng.sample(left[c], pilot_alloc[c])):
            weight = len(left[c]) / pilot_alloc[c]
            rows.append(_design_row(wid, "pilot", c, len(left[c]), pilot_alloc[c], weight, seed))
    table = {
        c: {"population": sizes[c], "gold": gold_alloc.get(c, 0), "pilot": pilot_alloc.get(c, 0)}
        for c in sorted(cells)
    }
    return rows, table


def _sample_gold_keeping(
    cells: dict[str, list[str]],
    pilot_rows: Sequence[dict[str, Any]],
    *,
    n: int,
    minimum: int,
    seed: int,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, int]]]:
    kept = {r["id"] for r in pilot_rows}
    members = {c: set(ids) for c, ids in cells.items()}
    frame = {c: [i for i in ids if i not in kept] for c, ids in cells.items()}
    sizes = {c: len(ids) for c, ids in frame.items()}
    alloc = allocate_proportional(sizes, n, minimum)
    rng = random.Random(seed)
    rows: list[dict[str, Any]] = []
    for c in sorted(alloc):
        for wid in sorted(rng.sample(frame[c], alloc[c])):
            rows.append(_design_row(wid, "gold", c, sizes[c], alloc[c], sizes[c] / alloc[c], seed))
    rows.extend(dict(r) for r in pilot_rows)
    pilots = Counter(f"{r['quartile_group']}/{r['decade']}" for r in pilot_rows)
    table = {
        c: {
            "population": len(cells.get(c, [])),
            "gold": alloc.get(c, 0),
            "pilot": pilots.get(c, 0),
            "pilot_in_population": len(kept & members.get(c, set())),
        }
        for c in sorted(set(cells) | set(pilots))
    }
    return rows, table


def _design_row(
    wid: str, sample: str, cell: str, population: int, sampled: int, weight: float, seed: int
) -> dict[str, Any]:
    quartile, dec = cell.split("/")
    return {
        "id": wid,
        "sample": sample,
        "quartile_group": quartile,
        "decade": dec,
        "cell_population": population,
        "cell_sample": sampled,
        "weight": round(weight, 4),
        "seed": seed,
    }


def coding_sheet(
    table: Path,
    design: Sequence[dict[str, Any]],
    *,
    sample: str,
    variables: Sequence[str],
    codebook_label: str,
    journal_names: dict[str, str],
    seed: int = GOLD_SEED,
) -> list[dict[str, Any]]:
    """The coding sheet rows for one sample, in a seeded random order (so that a stratum is not
    coded in one block), with an empty column per codebook variable."""
    import pyarrow.compute as pc

    ids = [r["id"] for r in design if r["sample"] == sample]
    t = pq.read_table(table, columns=["id", "journal_key", "publication_year", "title", "abstract"])
    found = {r["id"]: r for r in t.filter(pc.is_in(t["id"], pa_strings(ids))).to_pylist()}
    missing = sorted(set(ids) - set(found))
    if missing:
        raise ValueError(f"{len(missing)} sampled works are not in {table}, e.g. {missing[:3]}")
    order = sorted(ids)
    random.Random(f"{seed}:{sample}:order").shuffle(order)
    sheet = []
    for wid in order:
        r = found[wid]
        sheet.append(
            {
                "id": wid,
                "journal": journal_names.get(r["journal_key"], r["journal_key"]),
                "year": r["publication_year"],
                "title": r["title"] or "",
                "abstract": r["abstract"] or "",
                **{v: "" for v in variables},
                "coder": "",
                "provenance": "human_written",
                "codebook": codebook_label,
                "notes": "",
            }
        )
    return sheet


def write_rows(
    path: Path, rows: Sequence[dict[str, Any]], columns: Sequence[str], *, overwrite: bool
) -> None:
    """Write a CSV, refusing to replace an existing file (it may hold coding) unless asked."""
    path = Path(path)
    if path.exists() and not overwrite:
        raise FileExistsError(f"{path} exists and may hold coding; pass --force to replace it")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


# -- the language check (P15 D7) ------------------------------------------------------------


def language_error_rate(path: Path) -> dict[str, Any]:
    """The share of works whose declared language is wrong, from a filled language-check CSV.

    Each stratum's error rate is weighted by its size (``stratum_size``), so the estimate is
    for the whole population sampled, not for the sample. Rows without a manual check are
    left out. With few checks per stratum, the estimate is rough."""
    with Path(path).open(newline="", encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle) if (r.get("manual_language") or "").strip()]
    strata: dict[str, dict[str, Any]] = {}
    for r in rows:
        s = strata.setdefault(
            r["stratum"], {"size": int(r["stratum_size"]), "checked": 0, "errors": 0}
        )
        s["checked"] += 1
        s["errors"] += (
            r["declared_language"].strip().lower() != r["manual_language"].strip().lower()
        )

    def weighted(names: Sequence[str]) -> float | None:
        size = sum(strata[n]["size"] for n in names)
        if not size:
            return None
        return (
            sum(strata[n]["size"] * strata[n]["errors"] / strata[n]["checked"] for n in names)
            / size
        )

    english = [n for n in strata if n.startswith("en/")]
    others = [n for n in strata if not n.startswith("en/")]
    return {
        "checked": sum(s["checked"] for s in strata.values()),
        "errors": sum(s["errors"] for s in strata.values()),
        "weighted_error_rate": weighted(list(strata)),
        "weighted_error_rate_english": weighted(english),
        "weighted_error_rate_other_languages": weighted(others),
        "strata": dict(sorted(strata.items())),
    }
