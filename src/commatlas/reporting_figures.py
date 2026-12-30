"""The reporting study's figures (``docs/reporting-study.md``, section 8, and section 10, items 1,
2, 17, 19, 21, 27, 28, 30 and 31).

Everything is computed from one plain record, ``Study``: the cells of the frame, the works of the
sample with their codes, the gold codes, and which variables passed. ``compute`` builds it from the
finished readings and writes it for ``scripts/second_reporting_figures.py``, which computes the
same figures again and shares no code with this module.

- **A share** is a ratio of two weighted means over the 15 cells. A cell counts for the works of
  the frame that are in the population: its works, times the share of its tried texts that are
  inside (item 2). Tried texts are those of the sample; the pilot's are not among them.
- **A work without a code** of the model for a variable that a figure uses is left out of that
  figure, and counted.
- **Intervals** are Wilson's with an effective sample size, from the linearized variance with the
  finite population correction; or, where that is smaller, the one for a practice that is equally
  common in every cell (item 30).

No id, title or text is in the results: counts, shares and OpenAlex source ids only.
"""

from __future__ import annotations

import argparse
import json
import math
import random
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from commatlas import reporting
from commatlas import reporting_gold as gold
from commatlas import reporting_scores as scores
from commatlas.agreement import quantile
from commatlas.config import Paths
from commatlas.reporting import COMPUTATIONAL, CONTENT_ANALYSIS, GROUPS, PERIODS, SEED
from commatlas.reporting import ReportingError as _Error
from commatlas.reporting_cli import _sha, _study_codebook, local, store
from commatlas.reporting_sample import check_works_table
from commatlas.reporting_scores import COMPARISON, DOES_NOT_APPLY, SETUPS, STUDY, Codes
from commatlas.reporting_stats import newcombe, wilson
from commatlas.usage import utc_now

DRAWS = 2000
#: A corrected share is not given when its interval is wider than this.
MAX_WIDTH = 0.50
LARGEST_JOURNAL_WORKS = 1893
OUTSIDE = (reporting.NOT_ENGLISH, reporting.NC_OR_ND)
#: A work that is not empirical, when that variable is used: it leaves every denominator.
OUT = "not_empirical"
TAGS = ("method_manual_content_analysis", "primary_method", "empirical")

CellKey = tuple[str, str]


# -- the study as plain data ----------------------------------------------------------------------


@dataclass(frozen=True)
class Cell:
    """A cell of the frame: its works, the texts tried in it, and those of them that are outside
    the population (another language, or a NonCommercial or NoDerivatives statement)."""

    frame: int
    tried: int
    outside: int

    @property
    def inside(self) -> float:
        """The works that the cell stands for."""
        return self.frame * (1 - self.outside / self.tried) if self.tried else float(self.frame)


@dataclass(frozen=True)
class SampleWork:
    id: str
    group: str
    period: str
    term: bool
    largest_journal: bool = False
    tags: Mapping[str, Any] = field(default_factory=dict)

    @property
    def cell(self) -> CellKey:
        return self.group, self.period


@dataclass(frozen=True)
class Study:
    cells: Mapping[CellKey, Cell]
    #: The same cells without the largest journal's works.
    cells_without: Mapping[CellKey, Cell]
    works: Sequence[SampleWork]
    codes: Mapping[str, Codes]
    gold: Codes
    used: Mapping[str, str | None]


# -- the main figures -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Need:
    """A condition on one variable: its code is, or (``inside`` false) is not, one of these. An
    ``optional`` one is dropped when its variable is not used (item 27)."""

    variable: str
    codes: frozenset[str]
    inside: bool = True
    optional: bool = False

    def holds(self, code: str) -> bool:
        return (code in self.codes) == self.inside


def _need(variable: str, *codes: str, inside: bool = True, optional: bool = False) -> Need:
    return Need(variable, frozenset(codes), inside, optional)


@dataclass(frozen=True)
class Figure:
    """A share: of the works for which every ``of`` holds, those for which every ``has`` does."""

    name: str
    what: str
    of: tuple[Need, ...]
    has: tuple[Need, ...]

    def needs(self, used: Mapping[str, str | None]) -> tuple[Need, ...]:
        """The conditions that stand, given the variables that are used."""
        return tuple(
            n
            for n in (*self.of, *self.has)
            if not (n.optional and not scores.shows(n.variable, used.get(n.variable), n.codes))
        )

    def not_validated(self, used: Mapping[str, str | None]) -> list[str]:
        """The variables because of which this figure is not given."""
        return [
            n.variable
            for n in self.needs(used)
            if not scores.shows(n.variable, used.get(n.variable), n.codes)
        ]


_QUANTITATIVE = _need("human_coding", "quantitative")
_FIGURE = _need("reliability_reported", "figure")
_NOT_ONE = _need("coders", "one", inside=False, optional=True)
_EVERY = _need("reliability_level", "every_variable")
_EMPIRICAL = _need("empirical", "empirical", optional=True)
_SHARED = ("repository_or_link", "in_article_or_supplement")

AGREEMENT = Figure(
    "agreement_figure",
    "works with quantitative human coding that give a figure for the agreement between coders",
    (_QUANTITATIVE,),
    (_FIGURE, _NOT_ONE),
)
EVERY_VARIABLE = Figure(
    "agreement_every_variable",
    "works with quantitative human coding that give such a figure for every variable",
    (_QUANTITATIVE,),
    (_FIGURE, _NOT_ONE, _EVERY),
)
CODEBOOK = Figure(
    "codebook_shared",
    "works with human coding that say where their codebook is",
    (_need("human_coding", "none", inside=False),),
    (_need("codebook_shared", "link_or_supplement"),),
)
AUTOMATED = Figure(
    "automated_compared",
    "works with automated coding that compare it with human codes and give a figure",
    (_need("automated_coding", "none", inside=False),),
    (_need("automated_validation", "human_codes_with_figure"),),
)
DATA = Figure(
    "data_shared", "works that share their data", (_EMPIRICAL,), (_need("data_sharing", *_SHARED),)
)
CODE = Figure(
    "code_shared", "works that share their code", (_EMPIRICAL,), (_need("code_sharing", *_SHARED),)
)
REGISTERED = Figure(
    "preregistration",
    "works that report a preregistration",
    (_EMPIRICAL,),
    (_need("preregistration", "none", inside=False),),
)
MAIN = (AGREEMENT, EVERY_VARIABLE, CODEBOOK, AUTOMATED, DATA, CODE, REGISTERED)
_NO_PROGRAM = _need("automated_coding", "none")
#: Main figure 1 for the works without automated coding (item 17).
WITHOUT_AUTOMATED = tuple(
    Figure(f"{f.name}_without_automated_coding", f"{f.what}; without automated coding", of, f.has)
    for f in (AGREEMENT, EVERY_VARIABLE)
    for of in ((*f.of, _NO_PROGRAM),)
)
#: The corrected shares inside the groups where the gold set is densest (item 21).
CORRECTED_IN = {
    AGREEMENT.name: CONTENT_ANALYSIS,
    EVERY_VARIABLE.name: CONTENT_ANALYSIS,
    AUTOMATED.name: COMPUTATIONAL,
}

#: What a figure needs of a work: (it has it, it is one of those that count).
Value = tuple[int, int]


def value(
    codes: Mapping[str, str | None], figure: Figure, used: Mapping[str, str | None]
) -> Value | None:
    """A work's part in a figure; None when it has no code for a variable that the figure uses."""
    needs = figure.needs(used)
    held = {n: codes.get(n.variable) for n in needs}
    if any(not c for c in held.values()):
        return None
    of = all(n.holds(str(held[n])) for n in needs if n in figure.of)
    has = of and all(n.holds(str(held[n])) for n in needs if n in figure.has)
    return int(has), int(of)


# -- a share and its interval ---------------------------------------------------------------------


def _round(x: float | None) -> float | None:
    return None if x is None or math.isinf(x) else round(x, 6)


@dataclass(frozen=True)
class Share:
    share: float | None
    low: float | None = None
    high: float | None = None
    effective_n: float | None = None
    has: int = 0
    of: int = 0
    coded: int = 0
    without_a_code: int = 0

    def record(self) -> dict[str, Any]:
        return {k: _round(v) if isinstance(v, float) else v for k, v in vars(self).items()}


def share(sizes: Mapping[CellKey, float], values: Iterable[tuple[CellKey, Value | None]]) -> Share:
    """The weighted share over the cells of ``sizes``. ``values`` holds each work's cell and part;
    a work without a code is counted and left out."""
    counts: dict[CellKey, Counter[Value]] = {c: Counter() for c in sizes}
    missing = 0
    for cell, v in values:
        if cell not in counts:
            continue
        if v is None:
            missing += 1
        else:
            counts[cell][v] += 1
    if thin := [c for c, k in counts.items() if sum(k.values()) < 2]:
        raise _Error(f"fewer than 2 coded works in the cell {'/'.join(thin[0])}")
    total = sum(sizes.values())
    has = sum(k[1, 1] for k in counts.values())
    of = has + sum(k[0, 1] for k in counts.values())
    coded = sum(sum(k.values()) for k in counts.values())
    tail = {"has": has, "of": of, "coded": coded, "without_a_code": missing}
    if not of:
        return Share(None, **tail)
    y = x = 0.0
    parts = []
    for cell, k in counts.items():
        n, w = sum(k.values()), sizes[cell] / total
        y_h, x_h = k[1, 1] / n, (k[1, 1] + k[0, 1]) / n
        y, x = y + w * y_h, x + w * x_h
        parts.append((n, w, max(0.0, 1 - n / sizes[cell]), y_h, x_h))
    p = y / x if 0 < has < of else float(has > 0)
    # The variance of the share, and what it is per p(1 - p) when that is the same in every cell.
    v = alike = 0.0
    for n, w, free, y_h, x_h in parts:
        # The residuals y - p·x: 1 - p where a work has it, -p where it only counts, else 0.
        squares = y_h * (1 - p) ** 2 + (x_h - y_h) * p**2
        mean = y_h - p * x_h
        v += (w / x) ** 2 * free * (squares - mean**2) / (n - 1)
        alike += (w / x) ** 2 * free * x_h / (n - 1)
    # The smaller of the two: a heavy cell without a single work that has it adds nothing to v.
    n_eff = min(p * (1 - p) / v if v > 0 else math.inf, 1 / alike if alike > 0 else math.inf)
    low, high = wilson(p, n_eff)
    return Share(p, low, high, n_eff, **tail)


def difference(last: Share, first: Share) -> dict[str, Any] | None:
    """The last period's share minus the first's, with Newcombe's interval (item 28)."""
    if last.share is None or first.share is None:
        return None
    assert last.low is not None and last.high is not None
    assert first.low is not None and first.high is not None
    low, high = newcombe(last.share, (last.low, last.high), first.share, (first.low, first.high))
    return {
        "difference": _round(last.share - first.share),
        "low": _round(low),
        "high": _round(high),
    }


# -- the shares corrected for the model's errors (item 21) ----------------------------------------


@dataclass(frozen=True)
class Corrected:
    share: float | None
    low: float | None = None
    high: float | None = None
    gold_works: int = 0
    gold_works_left_out: int = 0
    why_not: str = ""

    def record(self) -> dict[str, Any]:
        out = {k: _round(v) if isinstance(v, float) else v for k, v in vars(self).items()}
        if not self.why_not:
            del out["why_not"]
        return out


#: A work of the sample for the correction: its half of the word rule, and its part.
Sampled = tuple[bool, "Value | None"]
#: A gold work for the correction: its cell, and gold minus model for the two parts.
Error = tuple[CellKey, int, int]
Stratum = tuple[str, bool]


def _estimate(
    sizes: Mapping[CellKey, float],
    sample: Mapping[CellKey, Mapping[Sampled, int]],
    errors: Mapping[Stratum, Mapping[Error, int]],
) -> tuple[float, float] | None:
    """The corrected numerator and denominator from counts; None when a cell has no coded work."""
    total = sum(sizes.values())
    y = x = 0.0
    weight: dict[CellKey, float] = {}
    strata: defaultdict[Stratum, float] = defaultdict(float)
    for cell, kinds in sample.items():
        has = of = coded = with_term = n = 0
        for (term, v), k in kinds.items():
            n += k
            with_term += k * term
            if v is not None:
                coded += k
                has += k * v[0]
                of += k * v[1]
        if not coded:
            return None
        w = sizes[cell] / total
        y, x = y + w * has / coded, x + w * of / coded
        weight[cell] = sizes[cell] / coded
        strata[cell[0], True] += w * with_term / n
        strata[cell[0], False] += w * (n - with_term) / n
    for stratum, kinds in errors.items():
        all_, dy, dx = 0.0, 0.0, 0.0
        for (cell, a, b), k in kinds.items():
            w = k * weight[cell]
            all_, dy, dx = all_ + w, dy + w * a, dx + w * b
        y += strata[stratum] * dy / all_
        x += strata[stratum] * dx / all_
    return y, x


def _again(rng: random.Random, kinds: Mapping[Any, int]) -> Counter[Any]:
    """As many drawn again, with replacement."""
    return Counter(rng.choices(list(kinds), weights=list(kinds.values()), k=sum(kinds.values())))


def _cut(p: float) -> float:
    return min(1.0, max(0.0, p))


def corrected(
    sizes: Mapping[CellKey, float],
    works: Sequence[SampleWork],
    parts: Mapping[str, Value | None],
    gold_parts: Mapping[str, Value | None],
    *,
    draws: int = DRAWS,
) -> Corrected:
    """A share corrected for the model's errors, over the cells of ``sizes``."""
    sample: dict[CellKey, Counter[Sampled]] = {c: Counter() for c in sizes}
    errors: dict[Stratum, Counter[Error]] = {
        (g, term): Counter() for g in sorted({c[0] for c in sizes}) for term in (True, False)
    }
    taken = left_out = 0
    for w in works:
        if w.cell not in sizes:
            continue
        mine = parts[w.id]
        sample[w.cell][w.term, mine] += 1
        if w.id in gold_parts:
            true = gold_parts[w.id]
            if true is None or mine is None:
                left_out += 1
            else:
                taken += 1
                error = (w.cell, true[0] - mine[0], true[1] - mine[1])
                errors[w.group, w.term][error] += 1
    for stratum in [s for s, k in errors.items() if not k]:
        if any(term == stratum[1] for c in sample if c[0] == stratum[0] for term, _ in sample[c]):
            why = "a half of a group has no gold work that counts"
            return Corrected(None, None, None, taken, left_out, why)
        del errors[stratum]
    point = _estimate(sizes, sample, errors)
    too_small = "the gold set is too small for it"
    if point is None or point[1] <= 0:
        return Corrected(None, None, None, taken, left_out, too_small)
    rng = random.Random(SEED)
    found = []
    for _ in range(draws):
        drawn = _estimate(
            sizes,
            {c: _again(rng, k) for c, k in sample.items()},
            {s: _again(rng, k) for s, k in errors.items()},
        )
        if drawn is None or drawn[1] <= 0:
            return Corrected(None, None, None, taken, left_out, too_small)
        found.append(drawn[0] / drawn[1])
    found.sort()
    low, high = _cut(quantile(found, 0.025)), _cut(quantile(found, 0.975))
    if high - low > MAX_WIDTH:
        return Corrected(None, None, None, taken, left_out, too_small)
    return Corrected(_cut(point[0] / point[1]), low, high, taken, left_out)


# -- all figures ----------------------------------------------------------------------------------


def _sizes(
    cells: Mapping[CellKey, Cell], keep: Callable[[CellKey], bool] = lambda c: True
) -> dict[CellKey, float]:
    return {c: cells[c].inside for c in cells if keep(c)}


def _parts(study: Study, setup: str, figure: Figure) -> dict[str, Value | None]:
    codes = study.codes[setup]
    return {w.id: value(codes[w.id], figure, study.used) for w in study.works}


def _by_scope(
    cells: Mapping[CellKey, Cell],
    values: Sequence[tuple[CellKey, Value | None]],
    *,
    groups: bool = False,
) -> dict[str, Any]:
    """A share overall and by period, with the difference between the last period and the first;
    and by group where asked."""
    by_period = {p: share(_sizes(cells, lambda c, p=p: c[1] == p), values) for p in PERIODS}
    out = {
        "overall": share(_sizes(cells), values).record(),
        "by_period": {p: s.record() for p, s in by_period.items()},
        "last_period_minus_first": difference(by_period[PERIODS[-1]], by_period[PERIODS[0]]),
    }
    if groups:
        out["by_group"] = {
            g: share(_sizes(cells, lambda c, g=g: c[0] == g), values).record() for g in GROUPS
        }
    return out


def figure_record(study: Study, figure: Figure, *, draws: int = DRAWS) -> dict[str, Any]:
    """One main figure with everything that stands beside it."""
    out: dict[str, Any] = {"what": figure.what}
    if missing := figure.not_validated(study.used):
        return {**out, "given": False, "because_not_validated": missing}
    dropped = [n.variable for n in (*figure.of, *figure.has) if n not in figure.needs(study.used)]
    out |= {"given": True}
    if dropped:
        out["without_the_condition_on"] = dropped
    parts = {s: _parts(study, s, figure) for s in SETUPS}
    values = {s: [(w.cell, parts[s][w.id]) for w in study.works] for s in SETUPS}
    out |= _by_scope(study.cells, values[STUDY], groups=True)
    out["comparison"] = _by_scope(study.cells, values[COMPARISON])
    smaller = [(w.cell, parts[STUDY][w.id]) for w in study.works if not w.largest_journal]
    out["without_the_largest_journal"] = _by_scope(study.cells_without, smaller)
    held = {w: value(c, figure, study.used) for w, c in study.gold.items()}
    out["corrected"] = corrected(
        _sizes(study.cells), study.works, parts[STUDY], held, draws=draws
    ).record()
    if group := CORRECTED_IN.get(figure.name):
        sizes = _sizes(study.cells, lambda c: c[0] == group)
        inside = corrected(sizes, study.works, parts[STUDY], held, draws=draws)
        out["corrected_in_group"] = {"group": group, **inside.record()}
    return out


def without_automated(study: Study) -> dict[str, Any]:
    """Main figure 1 for the works whose ``automated_coding`` is ``none``."""
    out = {}
    for figure in WITHOUT_AUTOMATED:
        if missing := figure.not_validated(study.used):
            out[figure.name] = {"given": False, "because_not_validated": missing}
            continue
        parts = _parts(study, STUDY, figure)
        values = [(w.cell, parts[w.id]) for w in study.works]
        out[figure.name] = {"what": figure.what, "given": True, **_by_scope(study.cells, values)}
    return out


def descriptive(study: Study, names: Sequence[str]) -> dict[str, Any]:
    """Each used variable's categories as weighted shares, overall, by group and by period, of the
    works to which the variable applies."""
    out: dict[str, Any] = {}
    empirical = study.used.get("empirical") is not None
    for v in names:
        version = study.used.get(v)
        if version is None:
            out[v] = {"used": None}
            continue
        off = {OUT, DOES_NOT_APPLY.get(v)}
        held: dict[str, str | None] = {}
        for w in study.works:
            codes = study.codes[STUDY][w.id]
            code = codes.get(v)
            if empirical and v != "empirical":
                about = codes.get("empirical")
                code = code if about == "empirical" else about and OUT
            held[w.id] = scores.in_version(v, version, code) if code else None
        labels = sorted({c for c in held.values() if c and c not in off})
        table = {}
        for label in labels:
            values = [
                (
                    w.cell,
                    None if (c := held[w.id]) is None else (int(c == label), int(c not in off)),
                )
                for w in study.works
            ]
            table[label] = _by_scope(study.cells, values, groups=True)
            del table[label]["last_period_minus_first"]
        out[v] = {"used": version, "categories": table}
    return out


#: The abstract-based tags beside the full-text codes: (tag, its value, the code's condition).
TAG_PAIRS = (
    ("method_manual_content_analysis", 1, _QUANTITATIVE),
    ("primary_method", "computational", _need("automated_coding", "none", inside=False)),
    ("empirical", "empirical", _need("empirical", "empirical")),
)


def tags_beside_codes(study: Study) -> dict[str, Any]:
    """How far the tags made from abstracts agree with the codes made from full texts."""
    out = {}
    sizes = _sizes(study.cells)
    for tag, wanted, need in TAG_PAIRS:
        if not scores.shows(need.variable, study.used.get(need.variable), need.codes):
            out[tag] = {"given": False, "because_not_validated": [need.variable]}
            continue
        both: list[tuple[CellKey, int, int | None]] = []
        for w in study.works:
            code = study.codes[STUDY][w.id].get(need.variable)
            held = int(need.holds(code)) if code else None
            both.append((w.cell, int(w.tags.get(tag) == wanted), held))
        counts = Counter((t, c) for _, t, c in both if c is not None)
        out[tag] = {
            "given": True,
            "tag_is": wanted,
            "code_is": {"variable": need.variable, "in": need.inside, "codes": sorted(need.codes)},
            "works": {
                "tag_and_code": counts[1, 1],
                "tag_only": counts[1, 0],
                "code_only": counts[0, 1],
                "neither": counts[0, 0],
            },
            "of_the_tagged_those_with_the_code": share(
                sizes, [(h, None if c is None else (t * c, t)) for h, t, c in both]
            ).record(),
            "of_those_with_the_code_the_tagged": share(
                sizes, [(h, None if c is None else (t * c, c)) for h, t, c in both]
            ).record(),
        }
    return out


def all_figures(study: Study, names: Sequence[str], *, draws: int = DRAWS) -> dict[str, Any]:
    of = Counter(w.cell for w in study.works)
    coded = Counter(w.cell for w in study.works if any(study.codes[STUDY][w.id].values()))
    not_empirical = {
        s: sum(1 for w in study.works if study.codes[s][w.id].get("empirical") == "not_empirical")
        for s in SETUPS
    }
    return {
        "used": dict(study.used),
        "cells": [
            {
                "group": g,
                "period": p,
                "frame": c.frame,
                "tried": c.tried,
                "outside_the_population": c.outside,
                "stands_for": _round(c.inside),
                "texts": of[g, p],
                "coded": coded[g, p],
            }
            for (g, p), c in study.cells.items()
        ],
        "called_not_empirical": not_empirical,
        "main": {f.name: figure_record(study, f, draws=draws) for f in MAIN},
        "main_figure_1_without_automated_coding": without_automated(study),
        "tags_beside_codes": tags_beside_codes(study),
        "descriptive": descriptive(study, names),
    }


# -- the real study -------------------------------------------------------------------------------


def _cells(
    works: Iterable[reporting.Work], tried: Iterable[Mapping[str, str]], ids: Mapping[str, Any]
) -> dict[CellKey, Cell]:
    frame = Counter(w.cell for w in works)
    rows = [r for r in tried if r["id"] in ids]
    all_ = Counter((r["group"], r["period"]) for r in rows)
    outside = Counter((r["group"], r["period"]) for r in rows if r["reason"] in OUTSIDE)
    return {c: Cell(frame[c], all_[c], outside[c]) for c in reporting.cells()}


def load(paths: Paths, works_table: Path) -> tuple[Study, dict[str, Any]]:
    """The study from the finished readings and the scores, and what else the results report on
    the texts. It refuses codes that are not the ones scored."""
    check_works_table(paths, works_table)
    record = scores.read_scores(paths)
    held, _, models, _, _, _ = scores.read_all(paths)
    now = {"gold_codes": held.codes, **{f"codes_{s}": models[s] for s in SETUPS}}
    if changed := [k for k, c in now.items() if scores.codes_sha256(c) != record["sha256"][k]]:
        raise _Error(f"not the codes that were scored: {', '.join(changed)}")
    frame = {w.id: w for w in reporting.frame(works_table)}
    largest, n = Counter(w.source_id for w in frame.values()).most_common(1)[0]
    if n != LARGEST_JOURNAL_WORKS:
        raise _Error(f"the largest journal has {n} works, not {LARGEST_JOURNAL_WORKS}")
    tried = [r for r in store(paths).rows().values() if r["part"] == "study"]
    smaller = {i: w for i, w in frame.items() if w.source_id != largest}
    table = pq.read_table(works_table, columns=["id", *TAGS], filters=[("id", "in", set(frame))])
    tags = {r.pop("id"): r for r in table.to_pylist()}
    works = [
        SampleWork(u.id, u.group, u.period, u.term, frame[u.id].source_id == largest, tags[u.id])
        for u in sorted(gold.usable_works(paths, works_table), key=lambda u: u.id)
    ]
    if {w.id for w in works} != set(models[STUDY]):
        raise _Error("the readings are not of exactly the works of the sample")
    study = Study(
        cells=_cells(frame.values(), tried, frame),
        cells_without=_cells(smaller.values(), tried, smaller),
        works=works,
        codes=models,
        gold=held.codes,
        used={v: r["used"] for v, r in record["variables"].items()},
    )
    bad = [r for r in tried if r["eligible"] == "0"]
    english = Counter(frame[r["id"]].source_id for r in bad if r["reason"] == reporting.NOT_ENGLISH)
    texts = {
        "tried": len(tried),
        "not_usable_by_reason": dict(sorted(Counter(r["reason"] for r in bad).items())),
        "not_usable_by_cell": {
            f"{g}/{p}": dict(
                sorted(Counter(r["reason"] for r in bad if (r["group"], r["period"]) == c).items())
            )
            for c in reporting.cells()
            for g, p in (c,)
        },
        "not_english_by_source": dict(english.most_common()),
        "largest_journal": largest,
    }
    return study, texts


def as_json(study: Study) -> dict[str, Any]:
    """The study as plain data: what the second script reads."""
    return {
        "cells": [
            {
                "group": g,
                "period": p,
                **{k: vars(study.cells[g, p])[k] for k in ("frame", "tried", "outside")},
                "without_largest_journal": dict(vars(study.cells_without[g, p])),
            }
            for g, p in study.cells
        ],
        "works": [
            {
                "id": w.id,
                "group": w.group,
                "period": w.period,
                "term": int(w.term),
                "largest_journal": int(w.largest_journal),
                "tags": dict(w.tags),
                **{s: dict(study.codes[s][w.id]) for s in SETUPS},
            }
            for w in study.works
        ],
        "gold": {w: dict(c) for w, c in study.gold.items()},
    }


def inputs_path(paths: Paths) -> Path:
    """The figures' inputs, with ids and codes: on this computer only."""
    return local(paths) / "figures-inputs.json"


def figures_path(paths: Paths) -> Path:
    return paths.results / "reporting_figures_v1.json"


def cmd_compute(args: argparse.Namespace, paths: Paths) -> int:
    """All figures of the study, from the scored codes."""
    codebook, _ = _study_codebook()
    study, texts = load(paths, Path(args.works))
    done = all_figures(study, [v.name for v in codebook.variables])
    record = {
        "what": "The reporting study's figures (docs/reporting-study.md, section 8). Shares are "
        "of the frame, from 0 to 1; low and high are the limits of a 95% interval.",
        "computed_utc": f"{utc_now():%Y-%m-%dT%H:%M:%SZ}",
        "seed": SEED,
        "draws": DRAWS,
        "scores_sha256": _sha(scores.scores_path(paths)),
        "texts": texts,
        **done,
    }
    inputs = inputs_path(paths)
    inputs.write_text(json.dumps(as_json(study)) + "\n", encoding="utf-8")
    out = figures_path(paths)
    out.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    for name, f in done["main"].items():
        print(_line(name, f))
    print(f"  {out}\n  the inputs of the second script (codes; not for the repository): {inputs}")
    return 0


def _line(name: str, f: Mapping[str, Any]) -> str:
    def points(s: Mapping[str, Any]) -> str:
        if s["share"] is None:
            return "--"
        return f"{100 * s['share']:.1f}% ({100 * s['low']:.1f} to {100 * s['high']:.1f})"

    if not f["given"]:
        return f"  {name}: not given ({', '.join(f['because_not_validated'])} not validated)"
    return (
        f"  {name}: {points(f['overall'])}, {f['overall']['of']} works count; corrected "
        f"{points(f['corrected'])}; comparison {points(f['comparison']['overall'])}"
    )


def add_commands(sub: Any) -> None:
    scores.add_command(sub)
    p = sub.add_parser("compute", help="all figures, after the scoring")
    p.add_argument("--works", required=True, help="the works table of version 1.2.0 (Parquet)")
    p.set_defaults(func=cmd_compute)
