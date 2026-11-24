"""Agreement between two coders on the same works.

For two returned coding sheets of one sample, this gives, per codebook variable, the number
of works both coders coded, the percent agreement, Krippendorff's alpha for nominal data and
Cohen's kappa, each with a seeded bootstrap 95% interval over works. It also gives the method
flags' counts, the topics as a set (the reliability plan in ``docs/codebook.md``), and the
pairs of codes on the works where the coders differ.

**The figures are reliacode's.** Alpha, kappa, their intervals, the percent agreement and the
counts of works and codes come from ``reliacode.codebook_reliability``, on the codes in
reliacode's long form (``unit``, ``coder``, ``variable``, ``value``). The topics as a set go
through a codebook of present/absent indicators, one per topic (``topic_codebook``). When
reliacode's figures were first computed, every alpha, percent and count equalled the ones
this module computed itself before (``results/gold_v2_reliacode_comparison.json``).

CommAtlas's own code stays only for what reliacode does not do:
- the rule of no alpha (and no kappa) for a flag or topic marked present on fewer than
  ``MIN_POSITIVES`` works;
- the design-weighted percent agreement (``weighted_agreement``);
- the pooled topic-set alpha, whose bootstrap resamples works, not (work, topic) pairs;
- the order check's permutation test (``commatlas.order_effects``), which recomputes alpha
  many thousand times. ``alpha_nominal`` and ``alpha_from_stats`` serve these, and a test
  holds them equal to reliacode's alpha.

**Reading the figures.** On a pilot of about 30 works every figure is rough: the intervals are
wide, and a rare code may appear only a few times. A figure here is a description, not a
pass or a fail; the alpha 0.70 bar is for the model's tags against the final gold codes.

**The gold set** adds the weighted percent agreement (the design weights), each coder's code
counts, how the differing cells spread over works, an earlier record beside (the pilot), and
a blind record without work ids, for the time before the coders may see where they differ.

Nothing here reads or returns a title, an abstract or a note's text: only ids, codes and
counts. The coders are ``coder_1`` and ``coder_2``, never their initials.
"""

from __future__ import annotations

import math
import random
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import reliacode

from commatlas.coding import METHOD_PREFIX, cannot_code_of, row_is_blank

CODERS = ("coder_1", "coder_2")
RESAMPLES = 2000
SEED = 20261111
LEVEL = 0.95
#: A method flag, or a topic indicator, needs at least this many works marked present by
#: either coder before an alpha (or a kappa) is given.
MIN_POSITIVES = 5
PRESENT, ABSENT = "present", "absent"
TOPIC_VARIABLES = ("primary_topic", "secondary_topic_1", "secondary_topic_2")
NO_TOPIC = "none"
PAIR_VARIABLES = ("primary_topic", "primary_method")
NOTE = (
    "Alpha, kappa, their intervals, the percent agreement and the counts are reliacode's "
    "(codebook_reliability). CommAtlas adds the rule of no alpha under 5 works marked present, "
    "the design-weighted percent agreement and the pooled topic-set alpha."
)


# -- the statistics ----------------------------------------------------------------------------


def _values(unit: Sequence[str | None]) -> list[str]:
    return [v for v in unit if v not in (None, "")]


#: One unit's part of alpha: the coincidences of each value with itself, summed, and the
#: counts of its pairable values. Parts add up, so a resample sums them instead of recounting.
Stats = tuple[float, Mapping[str, float]]


def unit_stats(unit: Sequence[str | None]) -> Stats:
    """A unit's part of alpha. A unit with fewer than two values contributes nothing."""
    values = _values(unit)
    m = len(values)
    if m < 2:
        return 0.0, {}
    counts = Counter(values)
    return sum(k * (k - 1) / (m - 1) for k in counts.values()), dict(counts)


def combine_stats(parts: Iterable[Stats]) -> Stats:
    """The sum of several units' parts: for example every topic indicator of one work."""
    same = 0.0
    totals: defaultdict[str, float] = defaultdict(float)
    for s, counts in parts:
        same += s
        for code, k in counts.items():
            totals[code] += k
    return same, dict(totals)


def alpha_nominal(units: Iterable[Sequence[str | None]]) -> float | None:
    """Krippendorff's alpha for nominal data.

    Each unit holds the codes the coders gave one work; None or "" is a missing value. A unit
    with fewer than two values cannot be paired and is left out. Returns None when alpha is not
    defined: fewer than two pairable values, or no variation at all (every value the same),
    where the expected disagreement is zero.

    With n pairable values, n_c of them code c, and o_cc the coincidences of c with itself:
    alpha = ((n - 1) * sum(o_cc) - sum(n_c * (n_c - 1))) / (n * (n - 1) - sum(n_c * (n_c - 1))).
    """
    return alpha_from_stats(unit_stats(u) for u in units)


def alpha_from_stats(parts: Iterable[Stats]) -> float | None:
    """Nominal alpha from units' parts (``unit_stats``); the same figure as ``alpha_nominal``."""
    same, totals = combine_stats(parts)
    n = sum(totals.values())
    if n < 2:
        return None
    chance = sum(x * (x - 1) for x in totals.values())
    expected = n * (n - 1) - chance
    if expected <= 1e-12:
        return None
    return ((n - 1) * same - chance) / expected


def quantile(sorted_values: Sequence[float], q: float) -> float:
    """The q-quantile of sorted values, interpolated linearly between order statistics."""
    pos = (len(sorted_values) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def resample_indices(n_works: int, resamples: int = RESAMPLES, seed: int = SEED) -> list[list[int]]:
    """The bootstrap resamples: each draws ``n_works`` works with replacement. The same
    resamples serve every variable, so the intervals come from the same draws."""
    rng = random.Random(seed)
    return [[rng.randrange(n_works) for _ in range(n_works)] for _ in range(resamples)]


def bootstrap(
    statistic: Callable[[Sequence[int]], float | None],
    indices: Sequence[Sequence[int]],
    level: float = LEVEL,
) -> tuple[float | None, float | None, int]:
    """The percentile interval of ``statistic`` over the resamples, and how many resamples gave
    a defined value. The interval is None when fewer than half of them did."""
    values = sorted(v for v in (statistic(i) for i in indices) if v is not None)
    if not values or len(values) < len(indices) / 2:
        return None, None, len(values)
    tail = (1 - level) / 2
    return quantile(values, tail), quantile(values, 1 - tail), len(values)


# -- one variable ------------------------------------------------------------------------------


@dataclass
class VariableAgreement:
    variable: str
    rows: int
    agree: int
    percent: float | None
    alpha: float | None
    low: float | None = None
    high: float | None = None
    resamples_defined: int = 0
    note: str = ""
    coder_1_present: int | None = None
    coder_2_present: int | None = None
    both_present: int | None = None
    either_present: int | None = None
    kappa: float | None = None
    kappa_low: float | None = None
    kappa_high: float | None = None


def _pct(agree: int, rows: int) -> float | None:
    return agree / rows if rows else None


# -- reliacode ------------------------------------------------------------------------------------

Pairs = Sequence[tuple[str | None, str | None]]


def codes_rows(
    units: Mapping[str, Pairs], ids: Sequence[str], coders: Sequence[str] = CODERS
) -> list[dict[str, str | None]]:
    """reliacode's long form: one row per work, coder and variable. ``units`` maps a variable
    to one (coder_1, coder_2) pair per work, in the order of ``ids``. None is a missing value."""
    return [
        {"unit": w, "coder": coders[k], "variable": v, "value": pair[k]}
        for v, pairs in units.items()
        for w, pair in zip(ids, pairs, strict=True)
        for k in (0, 1)
    ]


def reliability(
    codebook: reliacode.Codebook,
    units: Mapping[str, Pairs],
    ids: Sequence[str],
    *,
    resamples: int = RESAMPLES,
    seed: int = SEED,
) -> dict[str, reliacode.VariableReliability]:
    """reliacode's figures for every variable of ``units``, by name, all with the same seed."""
    codes = reliacode.read_codes(codebook, codes_rows(units, ids))
    result = reliacode.codebook_reliability(
        codebook, codes, variables=list(units), resamples=resamples, seed=seed
    )
    return {r.variable: r for r in result.variables}


def indicator_codebook(name: str, labels: Sequence[str], *, version: str | None = None) -> Any:
    """A codebook of present/absent variables, one per label, for reliacode."""
    return reliacode.Codebook(
        name=name,
        version=version,
        variables=tuple(
            reliacode.Variable(
                name=label,
                definition=f"Whether {label} is marked present.",
                categories=(
                    reliacode.Category(code=PRESENT, definition="Marked present."),
                    reliacode.Category(code=ABSENT, definition="Not marked present."),
                ),
            )
            for label in labels
        ),
    )


def topic_codebook(topics: Sequence[str], version: str | None = None) -> Any:
    """The topics read as a set: one present/absent variable per topic, named ``topic_<code>``,
    for reliacode. A topic is present for a work when it is any of its three topic variables."""
    return indicator_codebook(
        "commatlas_topic_sets", [f"topic_{t}" for t in topics], version=version
    )


def variable_agreement(
    name: str,
    units: Pairs,
    figures: reliacode.VariableReliability,
    *,
    flag: bool = False,
    note: str = "",
) -> VariableAgreement:
    """The figures for one variable, from reliacode's ``figures`` for it. ``units`` holds one
    (coder_1, coder_2) pair per work, for the counts of a flag. A flag, or a topic indicator,
    with fewer than ``MIN_POSITIVES`` works marked present by either coder gets its counts and
    no alpha or kappa."""
    a, k = figures.alpha, figures.kappa
    rows = a.units
    # With two coders each work is one pair, so reliacode's percent counts agreeing works; the
    # share is that count over the works, exactly as reliacode's percent divided by 100.
    agree = round(a.percent_agreement * rows / 100) if a.percent_agreement is not None else 0
    result = VariableAgreement(name, rows, agree, _pct(agree, rows), None, note=note)
    if flag:
        counts = a.coder_counts
        pairs = [(x, y) for x, y in units if x and y]
        result.coder_1_present = counts.get(CODERS[0], {}).get(PRESENT, 0)
        result.coder_2_present = counts.get(CODERS[1], {}).get(PRESENT, 0)
        result.both_present = sum(x == y == PRESENT for x, y in pairs)
        result.either_present = sum(PRESENT in (x, y) for x, y in pairs)
        if result.either_present < MIN_POSITIVES:
            result.note = _join(
                result.note, f"fewer than {MIN_POSITIVES} works marked present: no alpha"
            )
            return result
    result.alpha = a.value
    if a.value is None:
        result.note = _join(result.note, "alpha not defined: no variation")
        return result
    if a.interval is not None:
        result.low, result.high = a.interval.low, a.interval.high
        result.resamples_defined = a.interval.defined_resamples
    if k is not None:
        result.kappa = k.value
        if k.interval is not None:
            result.kappa_low, result.kappa_high = k.interval.low, k.interval.high
    return result


def _join(*parts: str) -> str:
    return "; ".join(p for p in parts if p)


# -- two sheets ----------------------------------------------------------------------------------


def row_status(row: Mapping[str, str], variables: Sequence[str], *, has_column: bool) -> str:
    """ "coded", a cannot-code reason (``not_english`` …), or "blank"."""
    mark = cannot_code_of(row, variables, has_column=has_column)
    if mark:
        return mark
    return "blank" if row_is_blank(row, variables) else "coded"


def topic_set(row: Mapping[str, str]) -> frozenset[str]:
    """The topics of a work, wherever they appear in the three topic variables."""
    return frozenset(row.get(v) or "" for v in TOPIC_VARIABLES) - {"", NO_TOPIC}


@dataclass
class Comparison:
    """The result of ``compare``: JSON-ready through ``to_dict``."""

    sample: str
    codebook: str
    sheets: list[dict[str, Any]]
    works: int
    left_out: list[dict[str, str]]
    variables: list[VariableAgreement]
    topics: dict[str, Any]
    pairs: dict[str, list[dict[str, Any]]]
    differences: list[dict[str, str]] = field(default_factory=list)
    agreed_ids: list[str] = field(default_factory=list)
    settings: dict[str, Any] = field(default_factory=dict)
    #: The works compared, in coder_1's order. Never written out.
    compared_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out.pop("compared_ids")
        out.pop("differences")
        out["differences"] = {
            "rows": len(self.differences),
            "works_with_a_difference": len({d["id"] for d in self.differences}),
            "works_agreed_on_everything": len(self.agreed_ids),
            "by_variable": dict(Counter(d["variable"] for d in self.differences)),
        }
        out.pop("agreed_ids")
        out["note"] = NOTE
        return out


@dataclass
class Pairing:
    """Two coders' sheets of one sample, paired work by work (``pair_sheets``)."""

    rows: list[dict[str, Mapping[str, str]]]
    has_col: list[bool]
    status: list[dict[str, str]]
    #: The works both coders coded, in coder_1's order.
    works: list[str]
    left_out: list[dict[str, str]]
    codes: dict[str, set[str]]

    def cell(self, k: int, w: str, v: str) -> str | None:
        """Coder k's code of work w for variable v; None when it is not one of v's codes."""
        value = self.rows[k][w].get(v) or ""
        return value if value in self.codes[v] else None


def pair_sheets(
    sheet_1: Sequence[Mapping[str, str]], sheet_2: Sequence[Mapping[str, str]], codebook: Any
) -> Pairing:
    """The works both coders coded, in coder_1's order. A work left blank or marked in
    ``cannot_code`` by either coder is left out, with the reason, and so is a work in one sheet
    only. A code that is not one of its variable's codes counts as missing."""
    variables = [v.name for v in codebook.variables]
    codes = {v.name: set(v.codes) for v in codebook.variables}
    has_col = [bool(s) and "cannot_code" in s[0] for s in (sheet_1, sheet_2)]
    rows = [{r["id"]: r for r in s if r.get("id")} for s in (sheet_1, sheet_2)]
    order = [r["id"] for r in sheet_1 if r.get("id") in rows[1]]
    status = [
        {w: row_status(rows[k][w], variables, has_column=has_col[k]) for w in rows[k]}
        for k in (0, 1)
    ]
    left_out = [
        {"id": w, "reason": f"only in {CODERS[k]}'s sheet"}
        for k in (0, 1)
        for w in rows[k]
        if w not in rows[1 - k]
    ]
    works = []
    for w in order:
        if status[0][w] == status[1][w] == "coded":
            works.append(w)
            continue
        reason = "; ".join(f"{CODERS[k]}: {status[k][w]}" for k in (0, 1))
        left_out.append({"id": w, "reason": reason})
    return Pairing(rows, has_col, status, works, left_out, codes)


def compare(
    sheet_1: Sequence[Mapping[str, str]],
    sheet_2: Sequence[Mapping[str, str]],
    codebook: Any,
    *,
    sample: str,
    codebook_label: str,
    hashes: Sequence[str] = ("", ""),
    resamples: int = RESAMPLES,
    seed: int = SEED,
) -> Comparison:
    """Compare two coders' sheets of the same sample.

    The works compared are those both coders coded, in coder_1's order. A work left blank or
    marked in ``cannot_code`` by either coder is left out, with the reason. A code that is not
    one of its variable's codes counts as missing (``coding check`` reports it).
    """
    variables = [v.name for v in codebook.variables]
    pairing = pair_sheets(sheet_1, sheet_2, codebook)
    rows, has_col, status, works = pairing.rows, pairing.has_col, pairing.status, pairing.works
    left_out = pairing.left_out
    cell = pairing.cell
    units = {v: [(cell(0, w, v), cell(1, w, v)) for w in works] for v in variables}
    figures = reliability(codebook, units, works, resamples=resamples, seed=seed)
    results = []
    for v in variables:
        note = ""
        if v in TOPIC_VARIABLES[1:]:
            note = "diagnostic only: the plan reads the topics as a set (their order is arbitrary)"
        results.append(
            variable_agreement(v, units[v], figures[v], flag=v.startswith(METHOD_PREFIX), note=note)
        )

    # The pooled topic-set alpha resamples works with commatlas's own draws.
    indices = resample_indices(len(works), resamples, seed) if works else []
    topics = topic_agreement(
        [topic_set(rows[0][w]) for w in works],
        [topic_set(rows[1][w]) for w in works],
        [c for c in codebook.variables[0].codes],
        indices,
        ids=works,
        resamples=resamples,
        seed=seed,
    )
    pairs = {}
    for v in PAIR_VARIABLES:
        counts = Counter(
            (cell(0, w, v), cell(1, w, v))
            for w in works
            if cell(0, w, v) and cell(1, w, v) and cell(0, w, v) != cell(1, w, v)
        )
        pairs[v] = [
            {CODERS[0]: a, CODERS[1]: b, "works": n}
            for (a, b), n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
    differences = [
        {
            "id": w,
            "variable": v,
            CODERS[0]: rows[0][w].get(v) or "",
            CODERS[1]: rows[1][w].get(v) or "",
        }
        for w in works
        for v in variables
        if (rows[0][w].get(v) or "") != (rows[1][w].get(v) or "")
    ]
    differing = {d["id"] for d in differences}
    sheets = []
    for k in (0, 1):
        counted = Counter(status[k].values())
        sheets.append(
            {
                "coder": CODERS[k],
                "sha256": hashes[k],
                "rows": len(rows[k]),
                "coded": counted.pop("coded", 0),
                "not_coded": dict(sorted(counted.items())),
                "has_cannot_code_column": has_col[k],
            }
        )
    return Comparison(
        sample=sample,
        codebook=codebook_label,
        sheets=sheets,
        works=len(works),
        left_out=left_out,
        variables=results,
        topics=topics,
        pairs=pairs,
        differences=differences,
        agreed_ids=[w for w in works if w not in differing],
        compared_ids=works,
        settings={
            "alpha": "Krippendorff's alpha, nominal (reliacode)",
            "kappa": "Cohen's kappa, unweighted (reliacode)",
            "interval": f"bootstrap percentile {LEVEL:.0%}, resampling works (reliacode)",
            "pooled_topic_set_interval": (
                f"bootstrap percentile {LEVEL:.0%}, resampling works (commatlas)"
            ),
            "resamples": resamples,
            "seed": seed,
            "min_positives_for_alpha": MIN_POSITIVES,
            "reliacode_version": reliacode.__version__,
        },
    )


def topic_agreement(
    sets_1: Sequence[frozenset[str]],
    sets_2: Sequence[frozenset[str]],
    topics: Sequence[str],
    indices: Sequence[Sequence[int]],
    *,
    ids: Sequence[str] | None = None,
    resamples: int = RESAMPLES,
    seed: int = SEED,
) -> dict[str, Any]:
    """The topics as a set (docs/codebook.md): a topic is present for a work when it appears in
    any of the three topic variables. Per topic, one present-or-absent indicator per work, with
    reliacode's figures (``topic_codebook``); and overall, the exact matches of the sets, their
    mean Jaccard similarity, and alpha pooled over every topic indicator of every work, whose
    interval resamples works with ``indices``. ``ids`` names the works for reliacode (by
    default their positions)."""
    n = len(sets_1)
    ids = list(ids) if ids is not None else [f"{i:06d}" for i in range(n)]

    def indicator(t: str, s: frozenset[str]) -> str:
        return PRESENT if t in s else ABSENT

    units = {
        f"topic_{t}": [
            (indicator(t, a), indicator(t, b)) for a, b in zip(sets_1, sets_2, strict=True)
        ]
        for t in topics
    }
    figures = reliability(topic_codebook(topics), units, ids, resamples=resamples, seed=seed)
    per_topic = []
    for t in topics:
        name = f"topic_{t}"
        r = variable_agreement(t, units[name], figures[name], flag=True)
        if r.either_present:
            per_topic.append(asdict(r))

    # One part per work: the sum over every topic indicator of that work.
    parts = [
        combine_stats(unit_stats((indicator(t, a), indicator(t, b))) for t in topics)
        for a, b in zip(sets_1, sets_2, strict=True)
    ]

    def pooled(idx: Iterable[int]) -> float | None:
        return alpha_from_stats(parts[i] for i in idx)

    alpha = pooled(range(n)) if n else None
    low = high = None
    defined = 0
    if alpha is not None:
        low, high, defined = bootstrap(pooled, indices)
    jaccard = [len(a & b) / len(a | b) for a, b in zip(sets_1, sets_2, strict=True) if a | b]
    return {
        "works": n,
        "exact_match": sum(a == b for a, b in zip(sets_1, sets_2, strict=True)),
        "mean_jaccard": sum(jaccard) / len(jaccard) if jaccard else None,
        "pooled_alpha": alpha,
        "pooled_low": low,
        "pooled_high": high,
        "pooled_resamples_defined": defined,
        "set_sizes": {
            CODERS[0]: dict(sorted(Counter(len(s) for s in sets_1).items())),
            CODERS[1]: dict(sorted(Counter(len(s) for s in sets_2).items())),
        },
        "per_topic": per_topic,
    }


# -- weights, distributions and the spread of differences (the gold set) -----------------------


def paired_codes(
    sheet_1: Sequence[Mapping[str, str]],
    sheet_2: Sequence[Mapping[str, str]],
    ids: Sequence[str],
    codebook: Any,
) -> dict[str, list[tuple[str | None, str | None]]]:
    """Per variable, the (coder_1, coder_2) codes of the given works, in their order. A value
    that is not one of its variable's codes is None, as in ``compare``."""
    rows = [{r["id"]: r for r in s if r.get("id")} for s in (sheet_1, sheet_2)]
    out = {}
    for v in codebook.variables:
        codes = set(v.codes)

        def cell(k: int, w: str, name: str = v.name, codes: set[str] = codes) -> str | None:
            value = rows[k][w].get(name) or ""
            return value if value in codes else None

        out[v.name] = [(cell(0, w), cell(1, w)) for w in ids]
    return out


def design_cell(row: Mapping[str, str]) -> str:
    """A design row's stratum: its ``cell`` column, or its quartile group and decade."""
    return row.get("cell") or "/".join(row.get(k, "") for k in ("quartile_group", "decade"))


def stratified_indices(
    cells: Sequence[str], resamples: int = RESAMPLES, seed: int = SEED
) -> list[list[int]]:
    """Bootstrap resamples that keep every cell's size: within each cell, its works are drawn
    with replacement. This follows a stratified sample such as the gold set."""
    groups: defaultdict[str, list[int]] = defaultdict(list)
    for i, c in enumerate(cells):
        groups[c].append(i)
    rng = random.Random(seed)
    out = []
    for _ in range(resamples):
        idx: list[int] = []
        for c in sorted(groups):
            members = groups[c]
            idx.extend(members[rng.randrange(len(members))] for _ in members)
        out.append(idx)
    return out


def weighted_share(
    hits: Sequence[bool | None], weights: Sequence[float], idx: Iterable[int]
) -> float | None:
    """The weighted share of True among the works of ``idx`` whose hit is not None."""
    num = den = 0.0
    for i in idx:
        if hits[i] is None:
            continue
        num += weights[i] * hits[i]
        den += weights[i]
    return num / den if den else None


def weighted_agreement(
    sheet_1: Sequence[Mapping[str, str]],
    sheet_2: Sequence[Mapping[str, str]],
    comparison: Comparison,
    codebook: Any,
    design: Sequence[Mapping[str, str]],
    *,
    resamples: int = RESAMPLES,
    seed: int = SEED,
) -> dict[str, Any]:
    """Percent agreement with the design weights: an estimate for the population the sample
    was drawn from, beside the unweighted figure. Each work counts with its design weight
    (cell population over cell sample). The interval resamples works within each cell.

    The works left out (``cannot_code``) take their weight with them, so the estimate is for
    the works that can be coded."""
    ids = comparison.compared_ids
    by_id = {r["id"]: r for r in design}
    if not ids or any(not (by_id.get(w) or {}).get("weight") for w in ids):
        return {"note": "not computed: a compared work has no design weight"}
    weights = [float(by_id[w]["weight"]) for w in ids]
    cells = [design_cell(by_id[w]) for w in ids]
    indices = stratified_indices(cells, resamples, seed)
    units = paired_codes(sheet_1, sheet_2, ids, codebook)
    unweighted = {r.variable: r.percent for r in comparison.variables}

    def figure(hits: Sequence[bool | None]) -> dict[str, Any]:
        value = weighted_share(hits, weights, range(len(ids)))
        low, high, _ = bootstrap(lambda idx: weighted_share(hits, weights, idx), indices)
        return {"weighted": value, "low": low, "high": high}

    variables = []
    for v, pairs in units.items():
        hits = [None if a is None or b is None else a == b for a, b in pairs]
        variables.append({"variable": v, "percent": unweighted.get(v), **figure(hits)})
    rows = [{r["id"]: r for r in s if r.get("id")} for s in (sheet_1, sheet_2)]
    sets = [topic_set(rows[0][w]) == topic_set(rows[1][w]) for w in ids]
    total, squares = sum(weights), sum(w * w for w in weights)
    return {
        "works": len(ids),
        "cells": len(set(cells)),
        "weight_total": total,
        "effective_works": total * total / squares,
        "weights": "the design weight of each work: its cell's population over its cell's sample",
        "interval": f"bootstrap percentile {LEVEL:.0%}, resampling works within each cell",
        "resamples": resamples,
        "seed": seed,
        "variables": variables,
        "topic_sets_exact": {"percent": sum(sets) / len(sets), **figure(sets)},
    }


def code_distributions(
    sheet_1: Sequence[Mapping[str, str]],
    sheet_2: Sequence[Mapping[str, str]],
    comparison: Comparison,
    codebook: Any,
) -> dict[str, list[dict[str, Any]]]:
    """Each coder's count of every code, per variable, over the works compared, side by side
    and in codebook order (a code neither coder used shows 0). A value that is not a code is
    counted under "not a code"."""
    units = paired_codes(sheet_1, sheet_2, comparison.compared_ids, codebook)
    out = {}
    for v in codebook.variables:
        c1 = Counter(a for a, _ in units[v.name])
        c2 = Counter(b for _, b in units[v.name])
        rows = [{"code": c, CODERS[0]: c1.get(c, 0), CODERS[1]: c2.get(c, 0)} for c in v.codes]
        if c1.get(None) or c2.get(None):
            rows.append({"code": "not a code", CODERS[0]: c1[None], CODERS[1]: c2[None]})
        out[v.name] = rows
    return out


def difference_spread(
    sheet_1: Sequence[Mapping[str, str]],
    sheet_2: Sequence[Mapping[str, str]],
    comparison: Comparison,
) -> dict[str, Any]:
    """How the differing cells spread over the works compared: how many works differ on 0, 1,
    2, or 3 or more of the variables, cell by cell. Also how many works agree on everything
    once the topics are read as a set, where a difference only in the order of the secondary
    topics does not count."""
    per_work = Counter(d["id"] for d in comparison.differences)
    variables = defaultdict(set)
    for d in comparison.differences:
        variables[d["id"]].add(d["variable"])
    ids = comparison.compared_ids
    histogram = Counter(per_work.get(w, 0) for w in ids)
    rows = [{r["id"]: r for r in s if r.get("id")} for s in (sheet_1, sheet_2)]
    as_set = sum(
        1
        for w in ids
        if variables[w] <= set(TOPIC_VARIABLES[1:])
        and topic_set(rows[0][w]) == topic_set(rows[1][w])
    )
    return {
        "works": len(ids),
        "differing_cells": sum(per_work.values()),
        "works_by_differing_cells": {
            "0": histogram.get(0, 0),
            "1": histogram.get(1, 0),
            "2": histogram.get(2, 0),
            "3_or_more": sum(n for k, n in histogram.items() if k >= 3),
        },
        "histogram": {str(k): n for k, n in sorted(histogram.items())},
        "agreed_on_everything": histogram.get(0, 0),
        "agreed_on_everything_topics_as_a_set": as_set,
    }


def beside(earlier: Mapping[str, Any], now: Mapping[str, Any]) -> dict[str, Any]:
    """An earlier agreement record (the pilot) beside this one, variable by variable."""

    def side(r: Mapping[str, Any] | None) -> dict[str, Any] | None:
        if r is None:
            return None
        keys = ("rows", "percent", "alpha", "low", "high")
        return {"works" if k == "rows" else k: r.get(k) for k in keys}

    def topics(t: Mapping[str, Any]) -> dict[str, Any]:
        n = t.get("works") or 0
        return {
            "works": n,
            "percent": t["exact_match"] / n if n else None,
            "alpha": t.get("pooled_alpha"),
            "low": t.get("pooled_low"),
            "high": t.get("pooled_high"),
        }

    old = {v["variable"]: v for v in earlier.get("variables", [])}
    rows = [
        {"variable": v["variable"], "earlier": side(old.get(v["variable"])), "now": side(v)}
        for v in now["variables"]
    ]
    rows.append(
        {
            "variable": "topics as a set (exact match; pooled alpha)",
            "earlier": topics(earlier["topics"]) if earlier.get("topics") else None,
            "now": topics(now["topics"]),
        }
    )
    return {
        "earlier": {k: earlier.get(k) for k in ("design", "sample", "codebook", "works")},
        "now": {k: now.get(k) for k in ("design", "sample", "codebook", "works")},
        "rows": rows,
    }


BLIND = (
    "Blind: no work id is written, and no discussion workbook is made. Works left out are "
    "counted by reason."
)


def blind_record(record: dict[str, Any]) -> dict[str, Any]:
    """The record without a work id: the works left out become counts by reason."""
    left_out = record.get("left_out") or []
    reasons = Counter(item["reason"] for item in left_out)
    record["left_out"] = {"works": len(left_out), "by_reason": dict(sorted(reasons.items()))}
    record["blind"] = BLIND
    return record


# -- the gold standard: the agreed cells -------------------------------------------------------

#: The coder name of the gold standard in reliacode's long form.
GOLD_CODER = "gold"
GOLD_COLUMNS = ["unit", "coder", "variable", "value"]
GOLD_RULE = (
    "The gold standard is the cells on which the two coders agree: for each work both coded "
    "and each variable, the code both gave, or an empty value where they differ (the "
    "maintainer's decision of 2026-11-22). The topics file reads the topics as a set: a topic "
    "is present or absent where both coders' sets agree on it, and empty where they differ."
)


def agreed_cells(
    sheet_1: Sequence[Mapping[str, str]],
    sheet_2: Sequence[Mapping[str, str]],
    codebook: Any,
    *,
    resolved: Mapping[tuple[str, str], str] | None = None,
) -> tuple[list[dict[str, str]], list[dict[str, str]], Pairing]:
    """The gold standard, in reliacode's long form (``unit``, ``coder`` = "gold",
    ``variable``, ``value``): one row per work both coders coded and per codebook variable, and
    one row per such work and topic indicator (``topic_<code>``). The value is the code both
    coders gave, or empty where they differ. Ids and codes only.

    ``resolved`` maps (work, variable) to the code the coders agreed on afterwards (the
    pilot's consensus): a differing cell then takes that code, and the topics as a set come
    from each work's resolved topic variables."""
    pairing = pair_sheets(sheet_1, sheet_2, codebook)
    cell = pairing.cell
    cells = []
    codes_of: dict[str, dict[str, str]] = {}
    for w in pairing.works:
        for v in codebook.variables:
            a, b = cell(0, w, v.name), cell(1, w, v.name)
            value = a if a is not None and a == b else ""
            if not value and resolved and (w, v.name) in resolved:
                value = resolved[(w, v.name)]
            codes_of.setdefault(w, {})[v.name] = value
            cells.append({"unit": w, "coder": GOLD_CODER, "variable": v.name, "value": value})
    topics = []
    for w in pairing.works:
        if resolved is not None:
            one = topic_set(codes_of[w])
            sets = [one, one]
        else:
            sets = [topic_set(pairing.rows[k][w]) for k in (0, 1)]
        for t in codebook.variables[0].codes:
            marks = [PRESENT if t in s else ABSENT for s in sets]
            value = marks[0] if marks[0] == marks[1] else ""
            topics.append(
                {"unit": w, "coder": GOLD_CODER, "variable": f"topic_{t}", "value": value}
            )
    return cells, topics, pairing


def agreed_counts(rows: Iterable[Mapping[str, str]]) -> list[dict[str, Any]]:
    """Per variable, in the order met: the works, those with an agreed code and those without,
    and the count of each agreed code. Counts only."""
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        c = out.setdefault(
            r["variable"], {"variable": r["variable"], "works": 0, "agreed": 0, "codes": Counter()}
        )
        c["works"] += 1
        if r["value"]:
            c["agreed"] += 1
            c["codes"][r["value"]] += 1
    return [
        {**c, "differ": c["works"] - c["agreed"], "codes": dict(c["codes"].most_common())}
        for c in out.values()
    ]


# -- the discussion workbook -----------------------------------------------------------------

READ_ME = [
    "This workbook is for talking, not for scoring.",
    "It lists, work by work, every code on which the two of you differ in the pilot. Nobody's "
    "pilot sheet is changed, and the agreement figures are already computed from the sheets as "
    "they came back.",
    "Go through the works together. For each row, fill the three empty columns:",
    "agreed code: the code you would both give now (the dropdown lists the variable's codes).",
    "why we differed: a few words, for example a definition read two ways, a thin abstract, or "
    "a slip.",
    "what the codebook should say: the change to a definition or a decision rule that would "
    "have prevented the difference. This column is the one that improves the codebook.",
    "The second secondary topic and the first are read together, as one set of topics, so a "
    "difference only in their order does not count against you.",
    "The tab 'agreed on everything' lists the works on which you gave the same code on every "
    "variable.",
    "Send the filled workbook back to Obada. It holds titles and abstracts, so share it only by "
    "email, never through a public link.",
]


def write_differences(
    path: Path,
    comparison: Comparison,
    texts: Mapping[str, tuple[str, str]],
    codebook: Any,
) -> int:
    """Write the discussion workbook and return its number of difference rows.

    ``texts`` maps a work id to its (title, abstract), copied into the first row of each work's
    group; the rest of the workbook is ids and codes."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    bold, grey = Font(bold=True), PatternFill("solid", fgColor="DDDDDD")
    shade = PatternFill("solid", fgColor="F2F2F2")
    top, wrapped = Alignment(vertical="top"), Alignment(vertical="top", wrap_text=True)
    wb = Workbook()
    about = wb.active
    about.title = "read me"
    about.append(["The pilot: where the two coders differ"])
    about["A1"].font = Font(bold=True, size=13)
    about.append([])
    for line in READ_ME:
        about.append([line])
    about.append([])
    about.append(
        [
            f"Works compared: {comparison.works}. Rows below: {len(comparison.differences)}, "
            f"on {len({d['id'] for d in comparison.differences})} works. Agreed on everything: "
            f"{len(comparison.agreed_ids)} works."
        ]
    )
    for item in comparison.left_out:
        about.append([f"Left out: {item['id']} ({item['reason']})."])
    about.column_dimensions["A"].width = 110
    for row in about.iter_rows(min_row=3):
        row[0].alignment = wrapped

    ws = wb.create_sheet("differences")
    columns = [
        "id",
        "title",
        "abstract",
        "variable",
        "coder_1",
        "coder_2",
        "agreed code",
        "why we differed",
        "what the codebook should say",
    ]
    ws.append(columns)
    widths = [13, 40, 80, 24, 24, 24, 24, 35, 45]
    for j, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(j)].width = width
        head = ws.cell(row=1, column=j)
        head.font, head.fill, head.alignment = bold, grey, wrapped
    codes_ws = wb.create_sheet("codes")
    col_of = {}
    for j, v in enumerate(codebook.variables, start=1):
        codes_ws.cell(row=1, column=j, value=v.name)
        for i, code in enumerate(v.codes, start=2):
            codes_ws.cell(row=i, column=j, value=code)
        col_of[v.name] = (get_column_letter(j), len(v.codes))
    codes_ws.sheet_state = "hidden"
    cells_of: defaultdict[str, list[str]] = defaultdict(list)
    last_id, group = None, 0
    for d in comparison.differences:
        first = d["id"] != last_id
        if first:
            group += 1
            last_id = d["id"]
        title, abstract = texts.get(d["id"], ("", "")) if first else ("", "")
        ws.append([d["id"], title, abstract, d["variable"], d["coder_1"], d["coder_2"], "", "", ""])
        r = ws.max_row
        for j in range(1, len(columns) + 1):
            c = ws.cell(row=r, column=j)
            c.alignment = wrapped if j in (2, 3, 8, 9) else top
            if group % 2 == 0:
                c.fill = shade
        cells_of[d["variable"]].append(f"G{r}")
    for variable, cells in cells_of.items():
        letter, n = col_of[variable]
        dv = DataValidation(
            type="list",
            formula1=f"codes!${letter}$2:${letter}${n + 1}",
            allow_blank=True,
            showErrorMessage=True,
            errorStyle="warning",
            errorTitle="Not a code",
            error=f"This is not one of the codes of {variable}. Keep it only if you mean it.",
        )
        for ref in cells:
            dv.add(ref)
        ws.add_data_validation(dv)
    ws.freeze_panes = "B2"

    agreed = wb.create_sheet("agreed on everything", 2)
    agreed.append(["id"])
    agreed["A1"].font, agreed["A1"].fill = bold, grey
    for w in comparison.agreed_ids:
        agreed.append([w])
    agreed.column_dimensions["A"].width = 16
    wb.active = 0
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.stem + ".tmp.xlsx")
    wb.save(tmp)
    tmp.replace(path)
    return len(comparison.differences)


# -- printing ------------------------------------------------------------------------------------


def _f(x: float | None, spec: str = ".2f") -> str:
    return "n/a" if x is None else format(x, spec)


def summary_lines(c: Comparison, *, blind: bool = False) -> list[str]:
    """The printed summary: counts and figures only, never a title, an abstract or a note.
    ``blind`` prints the works left out as counts by reason, without their ids."""
    out = [
        f"sample {c.sample}: {c.works} works coded by both coders; {len(c.left_out)} left out",
    ]
    if blind:
        reasons = Counter(item["reason"] for item in c.left_out)
        out += [f"  left out: {n} ({reason})" for reason, n in sorted(reasons.items())]
    else:
        out += [f"  left out: {item['id']} ({item['reason']})" for item in c.left_out]
    out.append(
        f"  {'variable':<34}{'rows':>5}{'agree':>8}{'alpha':>8}  {'95% interval':<16}"
        f"{'kappa':>6}  {'95% interval':<16}note"
    )
    for r in c.variables:
        interval = f"[{_f(r.low)}, {_f(r.high)}]" if r.low is not None else ""
        kappa = f"[{_f(r.kappa_low)}, {_f(r.kappa_high)}]" if r.kappa_low is not None else ""
        out.append(
            f"  {r.variable:<34}{r.rows:>5}{_f(r.percent, '.0%'):>8}{_f(r.alpha):>8}  "
            f"{interval:<16}{_f(r.kappa):>6}  {kappa:<16}{r.note}"
        )
    out.append(f"  method flags: {'present by':>36} coder_1 coder_2  both  either")
    for r in c.variables:
        if r.coder_1_present is not None:
            out.append(
                f"    {r.variable:<44}{r.coder_1_present:>7}{r.coder_2_present:>8}"
                f"{r.both_present:>6}{r.either_present:>8}"
            )
    t = c.topics
    out.append(
        f"  topics as a set: {t['exact_match']} of {t['works']} sets match exactly; mean Jaccard "
        f"{_f(t['mean_jaccard'])}; pooled alpha {_f(t['pooled_alpha'])} "
        f"[{_f(t['pooled_low'])}, {_f(t['pooled_high'])}]"
    )
    for p in t["per_topic"]:
        alpha = _f(p["alpha"]) if p["alpha"] is not None else "-"
        interval = f" [{_f(p['low'])}, {_f(p['high'])}]" if p.get("low") is not None else ""
        out.append(
            f"    {p['variable']:<28} coder_1 {p['coder_1_present']:>3}  coder_2 "
            f"{p['coder_2_present']:>3}  both {p['both_present']:>3}  either "
            f"{p['either_present']:>3}  alpha {alpha}{interval}"
        )
    for v, rows in c.pairs.items():
        total = sum(r["works"] for r in rows)
        works = "work" if total == 1 else "works"
        out.append(f"  {v}, where the coders differ (coder_1 -> coder_2): {total} {works}")
        out += [f"    {r['coder_1']} -> {r['coder_2']}: {r['works']}" for r in rows]
    d = c.to_dict()["differences"]
    out.append(
        f"  differences: {d['rows']} rows on {d['works_with_a_difference']} works; "
        f"{d['works_agreed_on_everything']} works agreed on everything"
    )
    return out


def extra_lines(record: Mapping[str, Any]) -> list[str]:
    """The printed weighted figures, the spread of differences, the code distributions of the
    variables that are not flags, and the earlier record beside: counts and figures only."""
    out = []
    w = record.get("weighted") or {}
    if w.get("variables"):
        out.append(
            f"  weighted percent agreement ({w['works']} works in {w['cells']} cells; "
            f"effective works {w['effective_works']:.0f}): unweighted, weighted [95%]"
        )
        for r in [*w["variables"], {"variable": "topic sets, exact", **w["topic_sets_exact"]}]:
            out.append(
                f"    {r['variable']:<34}{_f(r['percent'], '.1%'):>7}{_f(r['weighted'], '.1%'):>8}"
                f"  [{_f(r['low'], '.1%')}, {_f(r['high'], '.1%')}]"
            )
    elif w.get("note"):
        out.append(f"  weighted percent agreement: {w['note']}")
    s = record.get("spread")
    if s:
        g = s["works_by_differing_cells"]
        out.append(
            f"  works by differing cells: 0: {g['0']}, 1: {g['1']}, 2: {g['2']}, 3 or more: "
            f"{g['3_or_more']} ({s['differing_cells']} cells on {s['works']} works); agreed on "
            f"everything with the topics as a set: {s['agreed_on_everything_topics_as_a_set']}"
        )
    for v, rows in (record.get("distributions") or {}).items():
        if v.startswith(METHOD_PREFIX):
            continue
        used = [r for r in rows if r[CODERS[0]] or r[CODERS[1]]]
        out.append(f"  {v}, codes used (coder_1, coder_2):")
        out += [f"    {r['code']:<30}{r[CODERS[0]]:>5}{r[CODERS[1]]:>6}" for r in used]
    b = record.get("beside")
    if b:
        e = b["earlier"]
        out.append(
            f"  beside {e.get('sample')} ({e.get('design')}, {e.get('works')} works): earlier "
            "works, percent, alpha | now works, percent, alpha [95%]"
        )
        for r in b["rows"]:
            old, new = r["earlier"] or {}, r["now"]
            out.append(
                f"    {r['variable'][:34]:<34}{old.get('works') or '-':>4}"
                f"{_f(old.get('percent'), '.0%'):>6}{_f(old.get('alpha')):>6} |"
                f"{new['works']:>4}{_f(new['percent'], '.0%'):>6}{_f(new['alpha']):>6}"
                f"  [{_f(new['low'])}, {_f(new['high'])}]"
            )
    return out


# -- the consensus codes -----------------------------------------------------------------------

CONSENSUS_COLUMNS = ["id", "variable", "coder_1", "coder_2", "agreed_code"]
_CODE_COLUMNS = ("id", "variable", "coder_1", "coder_2", "agreed code")


def read_consensus(path: Path, codebook: Any) -> tuple[list[dict[str, str]], list[str]]:
    """The agreed codes of a filled discussion workbook, and its problems.

    Only the id, variable and code columns are read, never a title, an abstract or the coders'
    text. A problem is a variable that is not in the codebook, or an agreed code that is blank
    or not one of its variable's codes."""
    from openpyxl import load_workbook

    codes = {v.name: set(v.codes) for v in codebook.variables}
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        values = wb["differences"].iter_rows(values_only=True)
        header = [str(h or "") for h in next(values, ())]
        missing = [c for c in _CODE_COLUMNS if c not in header]
        if missing:
            return [], [f"the differences sheet lacks the columns {missing}"]
        at = {c: header.index(c) for c in _CODE_COLUMNS}
        rows, problems = [], []
        for row in values:
            cell = {c: str(row[at[c]] or "").strip() for c in _CODE_COLUMNS if at[c] < len(row)}
            if not cell.get("id"):
                continue
            wid, variable, agreed = (
                cell["id"],
                cell.get("variable", ""),
                cell.get("agreed code", ""),
            )
            if variable not in codes:
                problems.append(f"{wid}: {variable or 'a blank variable'} is not in the codebook")
            elif not agreed:
                problems.append(f"{wid} {variable}: no agreed code")
            elif agreed not in codes[variable]:
                problems.append(f"{wid} {variable}: the agreed code is not one of its codes")
            rows.append(
                {
                    "id": wid,
                    "variable": variable,
                    "coder_1": cell.get("coder_1", ""),
                    "coder_2": cell.get("coder_2", ""),
                    "agreed_code": agreed,
                }
            )
    finally:
        wb.close()
    return rows, problems


def consensus_rows(
    agreed: Sequence[Mapping[str, str]],
    sheet_1: Sequence[Mapping[str, str]],
    sheet_2: Sequence[Mapping[str, str]],
    variables: Sequence[str],
) -> tuple[dict[str, dict[str, str]], list[str]]:
    """Each work's full consensus codes: the codes both coders gave, and the agreed code where
    they differed. A variable on which the two differ and no code was agreed is a problem."""
    one = {r["id"]: r for r in sheet_1}
    two = {r["id"]: r for r in sheet_2}
    by_work: defaultdict[str, dict[str, str]] = defaultdict(dict)
    for a in agreed:
        by_work[a["id"]][a["variable"]] = a["agreed_code"]
    out, problems = {}, []
    for wid, chosen in by_work.items():
        row = {}
        for v in variables:
            c1, c2 = (one.get(wid, {}).get(v) or ""), (two.get(wid, {}).get(v) or "")
            if v in chosen:
                row[v] = chosen[v]
            elif c1 == c2:
                row[v] = c1
            else:
                problems.append(f"{wid} {v}: the coders differ and no code was agreed")
        out[wid] = row
    return out, problems
