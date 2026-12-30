"""The scoring of the reporting study's gold set (``docs/reporting-study.md``, section 6, and
section 10, items 19, 24 and 27). It runs once, for both set-ups at the same time.

- **The gold codes** are the first coder's. On the works that a second person coded too, only the
  cells on which the two agree stand; the others are left out and counted. When the first coder
  coded those works again instead, that second coding only gives an agreement to report.
- **A work that a coder could not code** is left out for every variable.
- **The bar** is Krippendorff's alpha (nominal, from reliacode) of at least 0.70 between the
  study's set-up and the gold codes. Works to which both sides say that a variable does not apply
  don't count. A variable with fewer than 5 works off the most common code, on either side, is
  "not validated". Only then, or when it fails, its one coarser version is scored.
- **The bar is applied to the study's set-up alone.** It decides which variables are used, and in
  which version. The comparison's agreement and that of the second coding stand beside it.

The record holds counts and figures only: no id, no text, no note.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import reliacode

from commatlas import reporting_gold as gold
from commatlas import reporting_sample as sample
from commatlas import tagging
from commatlas.config import Paths
from commatlas.reporting import SEED, ReportingError
from commatlas.reporting_cli import _sha, _study_codebook, tracked
from commatlas.usage import utc_now

BAR = 0.70
MIN_OFF = 5
RESAMPLES = 2000
FULL, COARSER = "full", "coarser"
STUDY, COMPARISON = sample.STUDY, sample.COMPARISON
SETUPS = (STUDY, COMPARISON)
NOT_APPLICABLE, NONE = "not_applicable", "none"
#: The code that says that a variable does not apply to a work.
DOES_NOT_APPLY = {
    **dict.fromkeys(
        (
            "coders",
            "reliability_reported",
            "reliability_sample",
            "codebook_shared",
            "automated_validation",
        ),
        NOT_APPLICABLE,
    ),
    **dict.fromkeys(("reliability_index", "reliability_level", "reliability_lowest"), NONE),
}


def _merge(**groups: str) -> dict[str, str]:
    return {code: label for label, codes in groups.items() for code in codes.split()}


#: The one coarser version of each variable (section 6). A code that is not named stays itself.
COARSER_CODES: dict[str, dict[str, str]] = {
    "human_coding": _merge(not_quantitative="qualitative none"),
    "coders": _merge(two_or_more="two three_or_more"),
    "reliability_reported": _merge(no_figure="words_only discussion_only not_mentioned"),
    "reliability_index": _merge(
        corrects_for_chance="krippendorff_alpha kappa scott_pi other_chance_corrected",
        does_not_correct="agreement_only not_named",
    ),
    "reliability_level": _merge(less_than_every_variable="some_or_range overall"),
    "reliability_lowest": _merge(from_70="from_70_to_79 from_80"),
    "reliability_sample": _merge(size="size_and_how_chosen size_only"),
    "codebook_shared": _merge(not_shared="on_request not_mentioned"),
    "automated_coding": _merge(any="prompted_language_model machine_learning dictionary_or_rules"),
    "automated_validation": _merge(no_human_codes_with_figure="other_check none_reported"),
    "data_sharing": _merge(
        shared="repository_or_link in_article_or_supplement",
        not_shared="on_request not_shared_with_reason not_mentioned",
    ),
    "code_sharing": _merge(
        shared="repository_or_link in_article_or_supplement",
        not_shared="on_request not_mentioned",
    ),
    "preregistration": _merge(reported="link claimed"),
}

#: The codes of a set of works: {id: {variable: code, or None where there is none}}.
Codes = Mapping[str, Mapping[str, str | None]]


def scores_path(paths: Paths) -> Path:
    return paths.results / "reporting_gold_scores_v1.json"


def in_version(variable: str, version: str, code: str) -> str:
    return code if version == FULL else COARSER_CODES[variable].get(code, code)


def shows(variable: str, version: str | None, codes: Iterable[str]) -> bool:
    """Whether a version still tells these codes from the variable's others: no coarser category
    holds some of them and others too."""
    if version is None or version == FULL:
        return version == FULL
    wanted, merged = set(codes), COARSER_CODES[variable]
    parts: dict[str, set[str]] = {}
    for code, label in merged.items():
        parts.setdefault(label, set()).add(code)
    return all(part <= wanted or not part & wanted for part in parts.values())


# -- the gold codes -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Gold:
    """The gold codes, and what was left out of them."""

    codes: dict[str, dict[str, str | None]]
    #: Cells on which two people differ, by variable; empty without a second person.
    differ: dict[str, int]
    left_out: tuple[str, ...]


def gold_codes(
    first: Codes, second: Codes, cannot: Iterable[str], names: Sequence[str], *, person: bool
) -> Gold:
    """The gold codes. ``person`` says whether the second coding is a second person's."""
    out: dict[str, dict[str, str | None]] = {}
    left_out = set(cannot)
    differ: Counter[str] = Counter()
    for work, codes in first.items():
        if work in left_out:
            continue
        out[work] = {v: codes.get(v) for v in names}
        if person and work in second:
            for v in names:
                if second[work].get(v) != codes.get(v):
                    out[work][v] = None
                    differ[v] += 1
    return Gold(out, dict(differ), tuple(sorted(left_out)))


# -- one variable ---------------------------------------------------------------------------------


def pairs(a: Codes, b: Codes, variable: str, version: str = FULL) -> list[tuple[str, str]]:
    """The two sides' codes for the works that count: both have a code, and it is not that both
    say that the variable does not apply."""
    off = DOES_NOT_APPLY.get(variable)
    out = []
    for work in sorted(set(a) & set(b)):
        x, y = a[work].get(variable), b[work].get(variable)
        if x and y and not x == y == off:
            out.append((in_version(variable, version, x), in_version(variable, version, y)))
    return out


def off_the_mode(codes: Sequence[str]) -> int:
    """How many of the codes are not the most common one."""
    return len(codes) - max(Counter(codes).values(), default=0)


def agreement(found: Sequence[tuple[str, str]], variable: str) -> dict[str, Any]:
    """Alpha with its interval, from reliacode, and the percentage of works that agree."""
    labels = sorted({c for pair in found for c in pair})
    if len(labels) < 2:
        same = 100.0 if found else None
        return {"percent": same, "alpha": None, "low": None, "high": None}
    book = reliacode.Codebook(
        name="reporting_study_scoring",
        variables=(
            reliacode.Variable(
                name=variable,
                definition="One variable of the reporting study, in the version that is scored.",
                categories=tuple(reliacode.Category(code=c, definition=c) for c in labels),
            ),
        ),
    )
    rows = [
        {"unit": f"{n:04d}", "coder": side, "variable": variable, "value": code}
        for n, pair in enumerate(found)
        for side, code in zip(("a", "b"), pair, strict=True)
    ]
    done = reliacode.variable_reliability(
        book, reliacode.read_codes(book, rows), variable, resamples=RESAMPLES, seed=SEED
    ).alpha
    return {
        "percent": done.percent_agreement,
        "alpha": done.value,
        "low": done.interval.low if done.interval else None,
        "high": done.interval.high if done.interval else None,
    }


def verdict(alpha: float | None, low: float | None, off: tuple[int, int]) -> str:
    if min(off) < MIN_OFF or alpha is None:
        return "not validated"
    if alpha < BAR:
        return "fails"
    return "passes" if low is not None and low >= BAR else "passes, interval below 0.70"


def score_version(gold_: Codes, model: Codes, variable: str, version: str) -> dict[str, Any]:
    """One variable in one version: the model beside the gold codes."""
    found = pairs(gold_, model, variable, version)
    off = off_the_mode([x for x, _ in found]), off_the_mode([y for _, y in found])
    table = Counter(found)
    figures = agreement(found, variable)
    result = verdict(figures["alpha"], figures["low"], off)
    if result == "not validated":
        figures |= {"alpha": None, "low": None, "high": None}
    return {
        "works": len(found),
        "off_the_most_common_code": {"gold": off[0], "model": off[1]},
        **figures,
        "verdict": result,
        "gold_then_model": {
            x: {y: table[x, y] for y in sorted({b for _, b in found}) if table[x, y]}
            for x in sorted({a for a, _ in found})
        },
    }


def passes(scored: Mapping[str, Any]) -> bool:
    return str(scored["verdict"]).startswith("passes")


def score_all(
    names: Sequence[str],
    gold_: Gold,
    models: Mapping[str, Codes],
    first: Codes,
    second: Codes,
) -> dict[str, dict[str, Any]]:
    """Every variable, for both set-ups and the second coding, and the version that is used."""
    both = {w: c for w, c in second.items() if w in gold_.codes}
    own = {w: first[w] for w in both}
    out = {}
    for v in names:
        versions = [FULL]
        done = {s: {FULL: score_version(gold_.codes, models[s], v, FULL)} for s in SETUPS}
        used = FULL if passes(done[STUDY][FULL]) else None
        if used is None and v in COARSER_CODES:
            versions.append(COARSER)
            for s in SETUPS:
                done[s][COARSER] = score_version(gold_.codes, models[s], v, COARSER)
            used = COARSER if passes(done[STUDY][COARSER]) else None
        held = Counter(c[v] for c in gold_.codes.values() if c[v])
        held.pop(DOES_NOT_APPLY.get(v, ""), None)
        out[v] = {
            "used": used,
            **done,
            "second_coding": {
                version: {
                    "works": len(found := pairs(own, both, v, version)),
                    **agreement(found, v),
                }
                for version in versions
            },
            "cells_on_which_two_people_differ": gold_.differ.get(v, 0),
            "without_a_model_code": {
                s: sum(1 for w, c in gold_.codes.items() if c[v] and not models[s][w].get(v))
                for s in SETUPS
            },
            "gold_works_by_code": dict(sorted(held.items())),
            "codes_with_few_gold_works": sorted(c for c, n in held.items() if n < MIN_OFF),
        }
    return out


# -- the command ----------------------------------------------------------------------------------


def codes_sha256(codes: Codes) -> str:
    """The SHA-256 of a set of codes, whatever the order they were read in."""
    text = json.dumps({w: dict(sorted(codes[w].items())) for w in sorted(codes)}, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def read_all(paths: Paths) -> tuple[Gold, dict[str, Any], dict[str, Codes], Codes, Codes, str]:
    """The gold codes, the two readings and the two codings, each from its locked or finished
    record; every refusal of the readings holds here too."""
    codebook, _ = _study_codebook()
    names = [v.name for v in codebook.variables]
    first, second, name = gold.both_locked(paths)
    freeze = sample.read_freeze(paths)
    models = {s: sample.sample_codes(paths, s) for s in SETUPS}
    cannot = {**first.cannot_code, **second.cannot_code}
    held = gold_codes(first.codes, second.codes, cannot, names, person=name == gold.SECOND_PERSON)
    if lost := set(held.codes) - set(models[STUDY]):
        raise ReportingError(f"{len(lost)} gold works are not in the sample")
    return held, freeze, models, first.codes, second.codes, name


def cmd_score(args: argparse.Namespace, paths: Paths) -> int:
    """Score both set-ups against the gold set. It runs once."""
    out = scores_path(paths)
    if out.exists():
        raise ReportingError(f"the gold set is scored once, and {out.name} is there already")
    codebook, _ = _study_codebook()
    held, freeze, models, first, second, name = read_all(paths)
    names = [v.name for v in codebook.variables]
    done = score_all(names, held, models, first, second)
    cannot = Counter(
        reason
        for sheet in gold.read_locks(paths).values()
        for reason, n in sheet["cannot_code"].items()
        for _ in range(n)
    )
    record = {
        "what": "The reporting study's gold set, scored once for both set-ups "
        "(docs/reporting-study.md, section 6). Counts and agreement only.",
        "scored_utc": f"{utc_now():%Y-%m-%dT%H:%M:%SZ}",
        "bar": BAR,
        "resamples": RESAMPLES,
        "seed": SEED,
        "models": {s: freeze[s]["settings"]["model"] for s in SETUPS},
        "second_coding": {
            "by": name,
            "works": sum(1 for w in second if w in held.codes),
            "is": "another person's"
            if name == gold.SECOND_PERSON
            else "the first coder's own, at least two weeks later",
        },
        "gold_works": {
            "drawn": len(gold.gold_works(paths)),
            "scored": len(held.codes),
            "left_out": len(held.left_out),
            "reasons_on_the_two_sheets": dict(sorted(cannot.items())),
        },
        "sha256": {
            "codebook": codebook.content_hash(),
            "freeze_file": _sha(tracked(paths) / sample.FREEZE),
            "gold_set": _sha(gold.gold_path(paths)),
            "locks": _sha(gold.locks_path(paths)),
            "gold_codes": codes_sha256(held.codes),
            **{f"codes_{s}": codes_sha256(models[s]) for s in SETUPS},
        },
        "reliacode": tagging.installed_reliacode_commit(),
        "variables": done,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8") as f:
        f.write(json.dumps(record, indent=1) + "\n")
    print(f"{len(held.codes)} gold works scored, once, for both set-ups: {out}")
    for v, r in done.items():
        _print_variable(v, r)
    return 0


def _print_variable(name: str, r: Mapping[str, Any]) -> None:
    version = r["used"] or (COARSER if COARSER in r[STUDY] else FULL)

    def alpha(scored: Mapping[str, Any]) -> str:
        return "  -- " if scored["alpha"] is None else f"{scored['alpha']:5.2f}"

    low = r[STUDY][version]["low"]
    print(
        f"  {name:22} {version:8} alpha {alpha(r[STUDY][version])}"
        f"{'' if low is None else f' (from {low:.2f})'}, comparison "
        f"{alpha(r[COMPARISON][version])}, second coding {alpha(r['second_coding'][version])}: "
        f"{r[STUDY][version]['verdict']}{'' if r['used'] else '; not used in any result'}"
    )


def read_scores(paths: Paths) -> dict[str, Any]:
    path = scores_path(paths)
    if not path.is_file():
        raise ReportingError("the gold set is not scored yet")
    return dict(json.loads(path.read_text(encoding="utf-8")))


def add_command(sub: Any) -> None:
    p = sub.add_parser("score", help="score both set-ups against the gold set (once)")
    p.set_defaults(func=cmd_score)
