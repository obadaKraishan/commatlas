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
from commatlas.coding import METHOD_PREFIX, rule_problems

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


def run_record(run_dir: Path) -> dict[str, Any]:
    """A run's counts from its manifest, ledger and parts: no text."""
    import json

    manifest = json.loads((Path(run_dir) / "manifest.json").read_text(encoding="utf-8"))
    entries = reliacode.read_ledger(Path(run_dir) / "ledger.jsonl")
    totals = reliacode.summarize(entries).total
    codes = run_codes(run_dir)
    times = sorted(e.at for e in entries)
    span = (times[-1] - times[0]).total_seconds() if len(times) > 1 else None
    refused = 0
    for path in sorted((Path(run_dir) / "parts").glob("part-*.parquet")):
        t = pq.read_table(path, columns=["finish_reason"]).to_pylist()
        refused += sum(1 for r in t if r["finish_reason"] == "refused")
    return {
        "run_id": manifest["run_id"],
        "model": manifest["model"],
        "model_revision": manifest.get("model_revision"),
        "temperature": manifest.get("temperature"),
        "seed": manifest.get("seed"),
        "workers": manifest.get("workers"),
        "codes": len(codes),
        "missing": sum(1 for c in codes.values() if c is None),
        "refused": refused,
        "calls": totals.calls,
        "asked_again": totals.asked_again,
        "failed": totals.failed,
        "input_tokens": totals.input_tokens,
        "output_tokens": totals.output_tokens,
        "first_to_last_call_seconds": span,
        "calls_per_second": round(totals.calls / span, 3) if span else None,
    }


def resolved_codes(path: Path) -> dict[tuple[str, str], str]:
    """The pilot's consensus file (``coding consensus``): (work, variable) -> agreed code."""
    import csv

    with Path(path).open(newline="", encoding="utf-8") as handle:
        return {(r["id"], r["variable"]): r["agreed_code"] for r in csv.DictReader(handle)}


def as_codes(rows: Sequence[Mapping[str, str]]) -> Codes:
    return {(r["unit"], r["variable"]): (r["value"] or None) for r in rows}
