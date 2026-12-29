"""How the reporting study's intervals behave on invented studies whose true shares are known.

    uv run python scripts/simulate_reporting_study.py --studies 400 --json results/FILE.json

The frame has the real one's 15 cells and sizes (``data/reporting/frame_v1.json``); every work in
it, every code and every error of the model is invented. From one such frame a study is drawn many
times as the plan says: texts are tried in a random order until a cell has its sample, some are
outside the population, 150 gold works are drawn by the study's own code, and a second person
codes 50 of them. Then ``commatlas.reporting_figures`` computes the shares, and the script counts
how often their 95% intervals hold the true ones. No network, no model, no real work.
"""

from __future__ import annotations

import argparse
import functools
import json
import math
import random
from collections import Counter
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from typing import Any

from commatlas import reporting
from commatlas import reporting_figures as figures
from commatlas import reporting_gold as gold
from commatlas import reporting_scores as scores
from commatlas.reporting import COMPUTATIONAL, CONTENT_ANALYSIS, OTHER, PERIODS
from commatlas.reporting_coding import off_code

FRAME = Path(__file__).resolve().parents[1] / "data" / "reporting" / "frame_v1.json"
#: How often the model's code is drawn anew, by scenario: for the two variables that decide which
#: others apply, and for the others; and how often it misses a figure that is there.
SCENARIOS = {
    "no_errors": (0.0, 0.0, 0.0),
    "few_errors": (0.04, 0.08, 0.05),
    "many_errors": (0.1, 0.2, 0.2),
}
ERRORS = ("deciding_variables", "other_variables", "missed_figures")
#: The share of the sample whose texts are there when the gold set is drawn.
THERE = 0.38
VARIABLES = (
    "empirical",
    "human_coding",
    "coders",
    "reliability_reported",
    "reliability_index",
    "reliability_level",
    "reliability_lowest",
    "reliability_sample",
    "codebook_shared",
    "automated_coding",
    "automated_validation",
    "data_sharing",
    "code_sharing",
    "preregistration",
)
FIXED: dict[str, dict[str, float]] = {
    "empirical": {"empirical": 0.99, "not_empirical": 0.01},
    "coders": {"one": 0.12, "two": 0.45, "three_or_more": 0.18, "not_reported": 0.25},
    "reliability_index": {"krippendorff_alpha": 0.4, "kappa": 0.4, "agreement_only": 0.2},
    "reliability_level": {"every_variable": 0.4, "some_or_range": 0.3, "overall": 0.3},
    "reliability_lowest": {"below_70": 0.2, "from_70_to_79": 0.4, "from_80": 0.4},
    "reliability_sample": {"size_and_how_chosen": 0.3, "size_only": 0.3, "not_reported": 0.4},
    "codebook_shared": {"link_or_supplement": 0.15, "on_request": 0.05, "not_mentioned": 0.8},
    "automated_validation": {
        "human_codes_with_figure": 0.35,
        "other_check": 0.2,
        "none_reported": 0.45,
    },
    "preregistration": {"link": 0.03, "claimed": 0.02, "none": 0.95},
}
HUMAN = {CONTENT_ANALYSIS: (0.85, 0.1), COMPUTATIONAL: (0.35, 0.1), OTHER: (0.15, 0.35)}
AUTOMATED = {CONTENT_ANALYSIS: 0.1, COMPUTATIONAL: 0.93, OTHER: 0.03}


def chances(variable: str, group: str, period: str, codes: Mapping[str, str]) -> dict[str, float]:
    """The invented distribution of a variable for a work with these codes so far."""
    when = PERIODS.index(period)
    if variable == "human_coding":
        a, b = HUMAN[group]
        return {"quantitative": a, "qualitative": b, "none": 1 - a - b}
    if variable == "reliability_reported":
        most = 0.4 + 0.07 * when if codes["human_coding"] == "quantitative" else 0.1
        rest = (1 - most) / 4
        others = {"words_only": rest, "discussion_only": rest, "not_mentioned": 2 * rest}
        return {"figure": most, **others}
    if variable == "automated_coding":
        p = AUTOMATED[group]
        some = {"prompted_language_model": 0.02 * when * p, "machine_learning": 0.5 * p}
        return {**some, "dictionary_or_rules": p - sum(some.values()), "none": 1 - p}
    if variable == "data_sharing":
        p = 0.02 + 0.045 * when + (0.08 if group == COMPUTATIONAL else 0)
        some = {"repository_or_link": p, "in_article_or_supplement": 0.03, "on_request": 0.12}
        return {**some, "not_shared_with_reason": 0.05, "not_mentioned": 0.8 - p}
    if variable == "code_sharing":
        p = 0.005 + 0.015 * when + (0.12 if group == COMPUTATIONAL else 0)
        some = {"repository_or_link": p, "in_article_or_supplement": 0.01, "on_request": 0.02}
        return {**some, "not_mentioned": 0.97 - p}
    return FIXED[variable]


def _pick(rng: random.Random, table: Mapping[str, float]) -> str:
    return rng.choices(list(table), weights=list(table.values()))[0]


def invent(rng: random.Random, group: str, period: str) -> dict[str, str]:
    codes: dict[str, str] = {}
    for v in VARIABLES:
        codes[v] = off_code(v, codes) or _pick(rng, chances(v, group, period, codes))
    return codes


def misread(
    rng: random.Random, true: Mapping[str, str], group: str, period: str, rates: Sequence[float]
) -> dict[str, str]:
    """The same work with invented errors, which keep to the codebook's rules."""
    gates, others, missed = rates
    codes: dict[str, str] = {}
    for v in VARIABLES:
        if off := off_code(v, codes):
            codes[v] = off
            continue
        rate = gates if v in ("human_coding", "automated_coding") else others
        same = true[v] if not off_code(v, true) else None
        new = same is None or rng.random() < rate
        codes[v] = _pick(rng, chances(v, group, period, codes)) if new else str(same)
        if v == "reliability_reported" and codes[v] == "figure" and rng.random() < missed:
            codes[v] = "words_only"
    return codes


@dataclass(frozen=True)
class Invented:
    """A work of the invented frame."""

    work: figures.SampleWork
    true: dict[str, str]
    model: dict[str, str | None]
    outside: bool
    usable: bool


@functools.lru_cache(maxsize=2)
def invented_frame(scenario: str, seed: int = 1) -> dict[figures.CellKey, list[Invented]]:
    rng = random.Random(f"{scenario}:{seed}")
    out: dict[figures.CellKey, list[Invented]] = {}
    for c in json.loads(FRAME.read_text(encoding="utf-8"))["cells"]:
        g, p = c["group"], c["period"]
        out[g, p] = []
        for n in range(c["frame"]):
            true = invent(rng, g, p)
            model: dict[str, str | None] = dict(misread(rng, true, g, p, SCENARIOS[scenario]))
            if rng.random() < 0.004:
                model = dict.fromkeys(VARIABLES)
            open_ = true["data_sharing"] != "not_mentioned" or true["preregistration"] != "none"
            work = figures.SampleWork(
                f"W{len(out)}{n:05d}",
                g,
                p,
                term=rng.random() < (0.92 if open_ else 0.3),
                largest_journal=rng.random() < 0.1,
                tags={
                    "method_manual_content_analysis": int(g == CONTENT_ANALYSIS),
                    "primary_method": "computational" if g == COMPUTATIONAL else "survey",
                    "empirical": "empirical",
                },
            )
            outside = rng.random() < (0.15 if g == OTHER else 0.05)
            out[g, p].append(Invented(work, true, model, outside, rng.random() > 0.03))
    return out


#: The versions in use in the simulation: every variable in full, `empirical` not validated.
USED: dict[str, str | None] = {**dict.fromkeys(VARIABLES, scores.FULL), "empirical": None}


def draw_study(
    frame: Mapping[figures.CellKey, Sequence[Invented]], rng: random.Random, scenario: str
) -> tuple[figures.Study, dict[str, Any]]:
    """One study from the invented frame, and the two people's codes."""
    cells, without, works, there = {}, {}, [], []
    held: dict[str, Invented] = {}
    for cell, all_ in frame.items():
        order, taken, tried = rng.sample(all_, len(all_)), [], []
        for w in order:
            if len(taken) == reporting.cell_sample(*cell):
                break
            tried.append(w)
            if w.usable and not w.outside:
                taken.append(w)
        few = [w for w in tried if not w.work.largest_journal]
        cells[cell] = figures.Cell(len(all_), len(tried), sum(w.outside for w in tried))
        without[cell] = figures.Cell(
            sum(not w.work.largest_journal for w in all_), len(few), sum(w.outside for w in few)
        )
        works += [w.work for w in taken]
        there += [w.work for w in taken[: math.ceil(THERE * len(taken))]]
        held |= {w.work.id: w for w in taken}
    drawn = gold.draw([gold.Usable(w.id, w.group, w.period, w.term) for w in there])
    first = {r["id"]: held[r["id"]].true for r in drawn}
    second = {
        r["id"]: misread(rng, first[r["id"]], r["group"], r["period"], (0.02, 0.05, 0.02))
        for r in drawn
        if r["second"]
    }
    cannot = rng.sample(sorted(first), 2)
    truth = scores.gold_codes(first, second, cannot, VARIABLES, person=True)
    codes = {
        scores.STUDY: {w.id: held[w.id].model for w in works},
        scores.COMPARISON: {
            w.id: misread(rng, held[w.id].true, w.group, w.period, SCENARIOS["many_errors"])
            for w in works
        },
    }
    study = figures.Study(cells, without, works, codes, truth.codes, USED)
    return study, {"gold": truth, "first": first, "second": second}


def population_shares(
    frame: Mapping[figures.CellKey, Sequence[Invented]], figure: figures.Figure, of: str
) -> dict[str, float]:
    """A figure's share in the whole invented population, overall, by period and by group, from
    the true codes or from those that the model would give."""
    has: Counter[str] = Counter()
    count: Counter[str] = Counter()
    for (g, p), works in frame.items():
        for w in works:
            v = None if w.outside else figures.value(getattr(w, of), figure, USED)
            if v is not None:
                for scope in ("overall", p, g):
                    has[scope] += v[0]
                    count[scope] += v[1]
    return {s: has[s] / count[s] for s in count if count[s]}


def one_study(task: tuple[str, int, int]) -> dict[str, dict[str, Any]]:
    """What one study's intervals held: {figure: {what: ...}}."""
    scenario, number, draws = task
    frame = invented_frame(scenario)
    study, _ = draw_study(frame, random.Random(f"{scenario}:study:{number}"), scenario)
    out = {}
    for f in figures.MAIN:
        true, model = (population_shares_of(scenario, f.name, of) for of in ("true", "model"))
        r = figures.figure_record(study, f, draws=draws)
        overall, fixed = r["overall"], r["corrected"]
        inside = r.get("corrected_in_group", {"share": None, "group": ""})
        gap = r["last_period_minus_first"]
        ends = (PERIODS[-1], PERIODS[0])
        out[f.name] = {
            "share": overall["share"],
            "holds_the_models_share": _holds(overall, model["overall"]),
            "holds_the_true_share": _holds(overall, true["overall"]),
            "by_period": [_holds(r["by_period"][p], model[p]) for p in PERIODS],
            "difference": gap and _holds(gap, model[ends[0]] - model[ends[1]]),
            "corrected": fixed["share"],
            "corrected_width": fixed["high"] - fixed["low"] if fixed["share"] is not None else None,
            "corrected_holds": _holds(fixed, true["overall"]),
            "in_group": _holds(inside, true.get(inside["group"], 0.0)),
        }
    return out


@functools.cache
def population_shares_of(scenario: str, name: str, of: str) -> dict[str, float]:
    figure = next(f for f in figures.MAIN if f.name == name)
    return population_shares(invented_frame(scenario), figure, of)


def _holds(r: Mapping[str, Any], true: float) -> bool | None:
    if r.get("share", r.get("difference")) is None:
        return None
    return bool(r["low"] - 1e-9 <= true <= r["high"] + 1e-9)


def _rate(values: Sequence[bool | None]) -> float | None:
    held = [v for v in values if v is not None]
    return round(mean(held), 4) if held else None


def summary(scenario: str, done: Sequence[Mapping[str, Mapping[str, Any]]]) -> dict[str, Any]:
    out = {}
    for f in figures.MAIN:
        rows = [d[f.name] for d in done]
        fixed = [r["corrected"] for r in rows if r["corrected"] is not None]
        widths = [r["corrected_width"] for r in rows if r["corrected"] is not None]
        shares = {of: population_shares_of(scenario, f.name, of)["overall"] for of in _OF}
        out[f.name] = {
            "true_share": round(shares["true"], 4),
            "models_share": round(shares["model"], 4),
            "mean_estimate": round(mean(r["share"] for r in rows), 4),
            "mean_corrected": round(mean(fixed), 4) if fixed else None,
            "mean_width_of_the_corrected_interval": round(mean(widths), 4) if widths else None,
            "corrected_share_given": round(len(fixed) / len(rows), 4),
            "how_often_the_95%_interval_holds": {
                "the_models_share": _rate([r["holds_the_models_share"] for r in rows]),
                "the_same_in_one_period": _rate([h for r in rows for h in r["by_period"]]),
                "the_same_for_the_difference_of_periods": _rate([r["difference"] for r in rows]),
                "the_true_share_uncorrected": _rate([r["holds_the_true_share"] for r in rows]),
                "the_true_share_corrected": _rate([r["corrected_holds"] for r in rows]),
                "the_true_share_corrected_in_its_group": _rate([r["in_group"] for r in rows]),
            },
        }
    return out


_OF = ("true", "model")


def simulate(studies: int, draws: int, scenarios: Sequence[str] = tuple(SCENARIOS)) -> dict:
    out = {}
    with ProcessPoolExecutor() as pool:
        for s in scenarios:
            tasks = [(s, n, draws) for n in range(studies)]
            out[s] = summary(s, list(pool.map(one_study, tasks, chunksize=4)))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=str(__doc__).splitlines()[0])
    parser.add_argument("--studies", type=int, default=400, help="invented studies by scenario")
    parser.add_argument("--draws", type=int, default=figures.DRAWS)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    done = simulate(args.studies, args.draws)
    record = {
        "what": "Invented studies with known true shares: how often the intervals of the "
        "reporting study hold them (scripts/simulate_reporting_study.py). No real work.",
        "studies_by_scenario": args.studies,
        "bootstrap_draws": args.draws,
        "scenarios": {s: dict(zip(ERRORS, r, strict=True)) for s, r in SCENARIOS.items()},
        "results": done,
    }
    if args.json:
        args.json.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    for s, by_figure in done.items():
        print(s)
        for name, r in by_figure.items():
            h = list(r["how_often_the_95%_interval_holds"].values())
            print(
                f"  {name:26} true {r['true_share']:.3f} model {r['models_share']:.3f}"
                f" mean {r['mean_estimate']:.3f} corrected {r['mean_corrected']} | {h}"
            )


if __name__ == "__main__":
    main()
