"""Scoring model tags against reference codes, by the validation plan (docs/validation-plan.md).

The reference is the gold standard (the cells on which the two coders agree), or, for
development, the pilot's codes. A run is a tagging run's parts (``commatlas.tagging``). For
each tag, with the model as one coder and the reference as the other:
- reliacode's Krippendorff's alpha and Cohen's kappa, with 95% bootstrap intervals over works
  (seed 20261124 by default);
- the percent agreement, the works compared, each side's code counts, and the model's missing
  codes;
- the verdict against the bar of alpha 0.70.

The tags are `primary_topic`, the topics as a set (one present/absent indicator per topic),
`empirical`, `primary_method` and the method flags. `secondary_topic_1` and
`secondary_topic_2` are diagnostic only. A flag or topic marked present on fewer than 5 works,
by either side, is "not validated": it gets its counts and no alpha.

Beside the scores:
- for each pair of runs, the cells where one matches the reference and the other does not;
- the agreement of two runs with each other, the same model's twice for a repeatability check;
- how often a run's codes break the codebook's cross-variable rules, the same rules
  `coding check` applies.

Everything returned is codes and counts: no work id, title, abstract or answer.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import reliacode

from commatlas.agreement import (
    ABSENT,
    MIN_POSITIVES,
    PRESENT,
    TOPIC_VARIABLES,
    topic_codebook,
    topic_set,
)
from commatlas.coding import METHOD_PREFIX, RULE_SENTENCES, rule_problems

BAR = 0.70
SEED = 20261124
RESAMPLES = 2000
DIAGNOSTIC = ("secondary_topic_1", "secondary_topic_2")

#: (work, variable) -> code, or None when the code is missing.
Codes = dict[tuple[str, str], "str | None"]


def run_codes(run_dir: Path) -> Codes:
    """Every (work, variable) code of a tagging run's parts; None where there is none."""
    out: Codes = {}
    for path in sorted((Path(run_dir) / "parts").glob("part-*.parquet")):
        for r in pq.read_table(path, columns=["id", "variable", "code"]).to_pylist():
            out[(r["id"], r["variable"])] = r["code"]
    return out


def read_reference(path: Path) -> Codes:
    """A reference file in reliacode's long form (``unit``, ``coder``, ``variable``,
    ``value``); an empty value is None."""
    import csv

    with Path(path).open(newline="", encoding="utf-8") as handle:
        return {(r["unit"], r["variable"]): (r["value"] or None) for r in csv.DictReader(handle)}


def topic_marks(codes: Codes, topics: Sequence[str]) -> Codes:
    """A run's topics read as a set: present or absent per topic, from its three topic
    variables. When one of the three is missing, the work's indicators are missing."""
    works = {w for w, _ in codes}
    out: Codes = {}
    for w in works:
        values = {v: codes.get((w, v)) for v in TOPIC_VARIABLES}
        known = all(values[v] is not None for v in TOPIC_VARIABLES)
        found = topic_set({v: c or "" for v, c in values.items()}) if known else set()
        for t in topics:
            out[(w, f"topic_{t}")] = (PRESENT if t in found else ABSENT) if known else None
    return out


def _long(codes: Codes, coder: str, works: set[str], names: Sequence[str]) -> list[dict]:
    return [
        {"unit": w, "coder": coder, "variable": v, "value": codes.get((w, v))}
        for w in sorted(works)
        for v in names
    ]


def verdict(name: str, alpha: float | None, low: float | None, either: int | None) -> str:
    if name in DIAGNOSTIC:
        return "diagnostic"
    if either is not None and either < MIN_POSITIVES:
        return f"not validated (fewer than {MIN_POSITIVES} works marked present)"
    if alpha is None:
        return "not defined"
    if alpha < BAR:
        return "fails"
    return "passes" if low is None or low >= BAR else "passes, interval below 0.70"


def _figures(
    codebook: Any,
    first: Codes,
    second: Codes,
    names: Sequence[str],
    works: set[str],
    coders: tuple[str, str],
    *,
    seed: int,
    resamples: int,
    flags: set[str],
) -> list[dict[str, Any]]:
    rows = _long(first, coders[0], works, names) + _long(second, coders[1], works, names)
    codes = reliacode.read_codes(codebook, rows)
    result = reliacode.codebook_reliability(
        codebook, codes, variables=list(names), coders=list(coders), resamples=resamples, seed=seed
    )
    out = []
    for r in result.variables:
        a, k = r.alpha, r.kappa
        reference_has = [w for w in works if first.get((w, r.variable)) is not None]
        missing = sum(1 for w in reference_has if second.get((w, r.variable)) is None)
        either = None
        if r.variable in flags:
            pairs = [(first.get((w, r.variable)), second.get((w, r.variable))) for w in works]
            either = sum(1 for x, y in pairs if x and y and PRESENT in (x, y))
        withheld = either is not None and either < MIN_POSITIVES
        low = a.interval.low if a.interval and not withheld else None
        alpha = None if withheld else a.value
        out.append(
            {
                "tag": r.variable,
                "works": a.units,
                "percent": a.percent_agreement,
                "alpha": alpha,
                "alpha_low": low,
                "alpha_high": a.interval.high if a.interval and not withheld else None,
                "kappa": None if withheld or k is None else k.value,
                "kappa_low": k.interval.low if k and k.interval and not withheld else None,
                "kappa_high": k.interval.high if k and k.interval and not withheld else None,
                "missing": missing,
                "either_present": either,
                "counts": a.coder_counts,
                "verdict": verdict(r.variable, alpha, low, either),
            }
        )
    return out


def score(
    codebook: Any,
    reference: Codes,
    reference_topics: Codes,
    run: Codes,
    *,
    coders: tuple[str, str] = ("reference", "model"),
    seed: int = SEED,
    resamples: int = RESAMPLES,
) -> dict[str, Any]:
    """One run against the reference, tag by tag. The works compared are those with a
    reference code and a row in the run."""
    names = [v.name for v in codebook.variables]
    topics = list(codebook.variables[0].codes)
    run_works = {w for w, _ in run}
    works = {w for w, _ in reference if w in run_works}
    flags = {v for v in names if v.startswith(METHOD_PREFIX)}
    variables = _figures(
        codebook, reference, run, names, works, coders, seed=seed, resamples=resamples, flags=flags
    )
    tcb = topic_codebook(topics)
    tnames = [f"topic_{t}" for t in topics]
    marks = topic_marks(run, topics)
    topic_rows = _figures(
        tcb,
        reference_topics,
        marks,
        tnames,
        works,
        coders,
        seed=seed,
        resamples=resamples,
        flags=set(tnames),
    )
    verdicts = Counter(r["verdict"] for r in [*variables, *topic_rows])
    return {
        "works": len(works),
        "bar": BAR,
        "seed": seed,
        "resamples": resamples,
        "variables": variables,
        "topics": [r for r in topic_rows if (r["either_present"] or 0) > 0],
        "verdicts": dict(sorted(verdicts.items())),
    }


def paired(reference: Codes, a: Codes, b: Codes, names: Sequence[str]) -> dict[str, dict[str, int]]:
    """Per variable, the cells where run a matches the reference and run b does not, and the
    other way round, over the cells with a reference code."""
    out = {}
    for v in names:
        cells = [w for (w, var), code in reference.items() if var == v and code is not None]
        a_only = sum(1 for w in cells if a.get((w, v)) == reference[(w, v)] != b.get((w, v)))
        b_only = sum(1 for w in cells if b.get((w, v)) == reference[(w, v)] != a.get((w, v)))
        out[v] = {"first_only": a_only, "second_only": b_only}
    return out


def between_runs(
    codebook: Any, a: Codes, b: Codes, *, seed: int = SEED, resamples: int = RESAMPLES
) -> list[dict[str, Any]]:
    """Two runs' agreement with each other, per variable and per topic: the same model's two
    runs, for how often it agrees with itself."""
    names = [v.name for v in codebook.variables]
    topics = list(codebook.variables[0].codes)
    works = {w for w, _ in a} & {w for w, _ in b}
    flags = {v for v in names if v.startswith(METHOD_PREFIX)}
    rows = _figures(
        codebook,
        a,
        b,
        names,
        works,
        ("first", "second"),
        seed=seed,
        resamples=resamples,
        flags=flags,
    )
    tnames = [f"topic_{t}" for t in topics]
    rows += [
        r
        for r in _figures(
            topic_codebook(topics),
            topic_marks(a, topics),
            topic_marks(b, topics),
            tnames,
            works,
            ("first", "second"),
            seed=seed,
            resamples=resamples,
            flags=set(tnames),
        )
        if (r["either_present"] or 0) > 0
    ]
    return rows


#: The cross-variable rules, named by the words of rule_problems' messages.
RULES = (
    ("repeats primary_topic", "a secondary topic repeats the primary topic"),
    ("has no secondary topic", "a not_communication work has a secondary topic"),
    ("repeats secondary_topic_1", "the two secondary topics are the same"),
    ("while secondary_topic_1 is none", "a second secondary topic without a first"),
    ("only for a not_empirical work", "theoretical, but empirical"),
    ("a not_empirical work is theoretical", "not_empirical, but a method other than theoretical"),
    ("is mixed_methods", "mixed_methods with fewer than two flags present"),
    ("is absent", "the main method's flag is absent"),
)


def rule_breaks(run: Codes) -> dict[str, Any]:
    """How many works break each cross-variable rule (``coding.rule_problems``)."""
    by_work: dict[str, dict[str, str]] = {}
    for (w, v), code in run.items():
        if code is not None:
            by_work.setdefault(w, {})[v] = code
    counts: Counter[str] = Counter()
    broken = 0
    for values in by_work.values():
        problems = rule_problems(values)
        if problems:
            broken += 1
        for _, message in problems:
            name = next((label for key, label in RULES if key in message), "other")
            counts[name] += 1
    return {"works": len(by_work), "works_with_a_break": broken, "by_rule": dict(counts)}


#: Words of an answer's missing reason, and the kind they name (reliacode's reasons). The
#: rule kinds are found by the rule's sentence.
REASON_KINDS = (
    ("refused:", "refused for the context"),
    ("not a JSON object", "not a JSON object"),
    ("is empty", "empty answer"),
    ("has no field", "no field for the variable"),
    ("is not text", "a value that is not text"),
    ("not one of its codes", "a code outside the variable's codes"),
    ("not one of the codes", "a code outside the variable's codes"),
)
#: The cross-variable rules, numbered as in ``coding.RULE_SENTENCES`` (and the unit prompt).
RULE_NAMES = {text: f"rule {n}" for n, (text, _) in enumerate(RULE_SENTENCES, 1)}


def reason_kinds(reason: str) -> list[str]:
    """The kinds of a missing code's reason: every rule it names, or the kind of answer it got.
    Kinds only, never the words of an answer."""
    rules = [name for text, name in RULE_NAMES.items() if text in reason]
    if rules:
        return rules
    return [next((kind for words, kind in REASON_KINDS if words in reason), "other")]


def run_missing(run_dir: Path) -> tuple[dict[str, Any], set[str]]:
    """A run's missing codes by kind of reason, and the works with a code missing because the
    last answer broke a cross-variable rule, by rule (counts), with those works' ids apart, for
    ``breaking_works``: the ids never go into the record."""
    cells: Counter[str] = Counter()
    rule_works: dict[str, set[str]] = {}
    for path in sorted((Path(run_dir) / "parts").glob("part-*.parquet")):
        columns = ["id", "variable", "code", "missing_reason"]
        for r in pq.read_table(path, columns=columns).to_pylist():
            if r["code"] is not None:
                continue
            for kind in reason_kinds(r["missing_reason"] or ""):
                cells[kind] += 1
                if kind.startswith("rule "):
                    rule_works.setdefault(kind, set()).add(r["id"])
    every = set().union(*rule_works.values()) if rule_works else set()
    return {
        "missing_codes_by_kind": dict(sorted(cells.items())),
        "works_missing_for_a_rule": len(every),
        "works_missing_by_rule": {k: len(v) for k, v in sorted(rule_works.items())},
    }, every


def breaking_works(run: Codes, missing_for_a_rule: set[str]) -> int:
    """The works breaking a rule: their final codes break one (``rule_problems``), or a code is
    missing because the last answer broke one."""
    by_work: dict[str, dict[str, str]] = {}
    for (w, v), code in run.items():
        if code is not None:
            by_work.setdefault(w, {})[v] = code
    final = {w for w, values in by_work.items() if rule_problems(values)}
    return len(final | missing_for_a_rule)


def run_record(run_dir: Path) -> dict[str, Any]:
    """A run's counts from its manifest, ledger, parts and start records: no text."""
    import json

    run_dir = Path(run_dir)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    entries = reliacode.read_ledger(run_dir / "ledger.jsonl")
    totals = reliacode.summarize(entries).total
    codes = run_codes(run_dir)
    works = len({w for w, _ in codes})
    times = sorted(e.at for e in entries)
    span = (times[-1] - times[0]).total_seconds() if len(times) > 1 else None
    refused = 0
    for path in sorted((run_dir / "parts").glob("part-*.parquet")):
        t = pq.read_table(path, columns=["finish_reason"]).to_pylist()
        refused += sum(1 for r in t if r["finish_reason"] == "refused")
    reasoning = [e.reasoning_tokens for e in entries if e.reasoning_tokens is not None]
    applied: Counter[str] = Counter()
    for e in entries:
        if e.parameters is not None:
            p = e.parameters
            shown = {
                "temperature": p.temperature,
                "seed": p.seed,
                "max_tokens": p.max_tokens,
                "structured_output": p.structured_output,
                "extra_body": p.extra_body,
            }
            applied[json.dumps(shown, sort_keys=True)] += 1
    ends = []
    path = run_dir / "invocations.jsonl"
    if path.exists():
        lines = path.read_text(encoding="utf-8").splitlines()
        ends = [e for e in map(json.loads, lines) if e.get("event") == "end"]
    served: Counter[str] = Counter()
    asks: Counter[str] = Counter()
    for e in ends:
        served.update(e.get("served_by") or {})
        asks.update(e.get("ask_problems") or {})
    finishes = Counter(e.finish_reason for e in entries if e.finish_reason)

    def per_work(n: int | None) -> float | None:
        return round(n / works, 1) if n is not None and works else None

    return {
        "run_id": manifest["run_id"],
        "model": manifest["model"],
        "model_revision": manifest.get("model_revision"),
        "recipe": manifest.get("recipe", "per_variable"),
        "unit_prompt": manifest.get("unit_prompt") or None,
        "temperature": manifest.get("temperature"),
        "seed": manifest.get("seed"),
        "max_tokens": manifest.get("max_tokens"),
        "workers": manifest.get("workers"),
        "works": works,
        "codes": len(codes),
        "missing": sum(1 for c in codes.values() if c is None),
        "refused": refused,
        "calls": totals.calls,
        "asked_again": totals.asked_again,
        "second_asks": sum(1 for e in entries if e.ask > 1),
        "failed": totals.failed,
        "finish_reasons": dict(sorted(finishes.items())),
        "cut_off_by_the_limit": finishes.get("length", 0),
        "input_tokens": totals.input_tokens,
        "output_tokens": totals.output_tokens,
        "reasoning_tokens": sum(reasoning) if reasoning else None,
        "answers_reporting_reasoning": len(reasoning),
        "input_tokens_per_work": per_work(totals.input_tokens),
        "output_tokens_per_work": per_work(totals.output_tokens),
        "reasoning_tokens_per_work": per_work(sum(reasoning)) if reasoning else None,
        "applied_settings": [
            {**json.loads(k), "calls": n} for k, n in sorted(applied.items(), key=lambda x: -x[1])
        ],
        "cost": ends[-1].get("ledger_cost") if ends else None,
        "served_by": dict(sorted(served.items())),
        "cached_prompt_tokens": sum(e.get("cached_prompt_tokens") or 0 for e in ends),
        "ask_problems": dict(sorted(asks.items())),
        "seconds": round(sum(e.get("seconds") or 0 for e in ends), 1) if ends else None,
        "first_to_last_call_seconds": span,
        "calls_per_second": round(totals.calls / span, 3) if span else None,
    }


#: The two main variables of the rule for the choice (docs/tagging-model-options.md).
MAIN = ("primary_topic", "primary_method")


def matches(reference: Codes, run: Codes, variable: str) -> int:
    """The works whose code equals the reference's; a missing code is no match."""
    return sum(
        1
        for (w, v), code in reference.items()
        if v == variable and code is not None and run.get((w, v)) == code
    )


def same(a: Codes, b: Codes, variable: str, works: set[str]) -> int:
    """The works where two runs give the same code; a missing code is a disagreement."""
    return sum(
        1
        for w in works
        if a.get((w, variable)) is not None and a.get((w, variable)) == b.get((w, variable))
    )


def choice_rule(
    reference: Codes,
    champion: tuple[Codes, Codes],
    challenger: tuple[Codes, Codes],
    champion_breaks: tuple[int, int],
    challenger_breaks: tuple[int, int],
    *,
    margin: int = 2,
    repeat: float = 0.90,
) -> dict[str, Any]:
    """The rule for the choice, fixed before the runs (docs/tagging-model-options.md). The
    challenger is preferred if all three hold:
    1. on each main variable, the mean of its two runs' matches with the reference is at most
       ``margin`` works below the champion's mean;
    2. its mean number of works breaking a rule is no higher than the champion's;
    3. its two runs give the same code on at least ``repeat`` of the works, on each main
       variable.
    Otherwise the champion is the choice."""
    works = {w for w, _ in reference}

    def mean(pair: tuple[float, float]) -> float:
        return (pair[0] + pair[1]) / 2

    first = {}
    for v in MAIN:
        c = tuple(matches(reference, run, v) for run in champion)
        x = tuple(matches(reference, run, v) for run in challenger)
        first[v] = {
            "champion_matches": c,
            "challenger_matches": x,
            "champion_mean": mean(c),
            "challenger_mean": mean(x),
            "holds": mean(x) >= mean(c) - margin,
        }
    second = {
        "champion_works_breaking": champion_breaks,
        "challenger_works_breaking": challenger_breaks,
        "champion_mean": mean(champion_breaks),
        "challenger_mean": mean(challenger_breaks),
        "holds": mean(challenger_breaks) <= mean(champion_breaks),
    }
    third = {}
    for v in MAIN:
        n = same(*challenger, v, works)
        third[v] = {
            "challenger_same": n,
            "champion_same": same(*champion, v, works),
            "share": round(n / len(works), 4) if works else None,
            "holds": bool(works) and n / len(works) >= repeat,
        }
    holds = (
        all(f["holds"] for f in first.values())
        and second["holds"]
        and all(t["holds"] for t in third.values())
    )
    return {
        "works": len(works),
        "margin_works": margin,
        "repeat_share": repeat,
        "1_agreement_with_the_reference": first,
        "2_works_breaking_a_rule": second,
        "3_runs_agree_with_each_other": third,
        "verdict": "challenger" if holds else "champion",
    }


def resolved_codes(path: Path) -> dict[tuple[str, str], str]:
    """The pilot's consensus file (``coding consensus``): (work, variable) -> agreed code."""
    import csv

    with Path(path).open(newline="", encoding="utf-8") as handle:
        return {(r["id"], r["variable"]): r["agreed_code"] for r in csv.DictReader(handle)}


def as_codes(rows: Sequence[Mapping[str, str]]) -> Codes:
    return {(r["unit"], r["variable"]): (r["value"] or None) for r in rows}
