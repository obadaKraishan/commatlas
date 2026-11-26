"""The tags of the release: the maintainer's decisions on the tags that failed the bar, the
merged flag, and the list of tags released (the maintainer, 2026-11-25).

**The rule, fixed before the merged figure existed.**
- **One merge.** ``method_computational`` and ``method_secondary_archival`` become one flag,
  ``method_existing_data``: the analysis of existing data or records, by computational or
  archival methods. It is present when either flag is present, for each coder and for the
  model (``merged_value``).
- **Its gold cell** is rebuilt from each coder's own codes, and it is in the gold standard only
  where the two coders' merged values agree, as for every other cell (``merged_gold``).
- **It is scored once** against the gold run's codes, by docs/validation-plan.md, and released
  only if its alpha is at least 0.70 ("passes, interval below 0.70" where the interval's lower
  end is under it). Otherwise both flags are dropped (``score_merged``).
- **Dropped:** the tags that fail the bar and are not merged, and the three that are not
  validated (``DROPPED``). ``not_communication`` stays a code of ``primary_topic``.
- **The model still codes every variable,** since its prompt is frozen: the internal table
  keeps every column, and the release leaves the dropped ones out (``release_tags``).
- **The two main variables keep every category.** Their agreement per category is a diagnostic
  (``by_category``).

Everything returned is codes and counts: no work id, title, abstract or answer.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from commatlas.agreement import ABSENT, GOLD_CODER, PRESENT, indicator_codebook, pair_sheets
from commatlas.score import BAR, DIAGNOSTIC, RESAMPLES, SEED, Codes, _figures, verdict

DECIDED_ON = "2026-11-25"
MERGED = "method_existing_data"
MERGED_FROM = ("method_computational", "method_secondary_archival")
MERGED_DEFINITION = "analysis of existing data or records, by computational or archival methods"
#: The main variables: released with every category.
MAIN = ("primary_topic", "empirical", "primary_method")
#: The tags dropped from the release, and why (the maintainer, 2026-11-25).
FAILS = "fails the bar of alpha 0.70 against the gold codes; dropped (the maintainer, 2026-11-25)"
NOT_VALIDATED = (
    "not validated: fewer than 5 works marked present by one side (the gold codes); dropped "
    "(the maintainer, 2026-11-25)"
)
DROPPED = {
    "method_case_study": FAILS,
    "topic_media_effects": FAILS,
    "topic_global": FAILS,
    "topic_theory_critique": FAILS,
    "method_other": NOT_VALIDATED,
    "topic_other": NOT_VALIDATED,
    "topic_not_communication": NOT_VALIDATED
    + "; not_communication stays a code of primary_topic, which passes",
}
RULE = (
    "method_computational and method_secondary_archival become one flag, method_existing_data "
    f'("{MERGED_DEFINITION}"): present when either flag is present, for each coder and for the '
    "model. The merged gold cell is rebuilt from each coder's own codes, and it is in the gold "
    "standard only where the two coders' merged values agree. It is scored once against the "
    "gold run's codes, by docs/validation-plan.md, and released only if its alpha is at least "
    "0.70 (labelled 'passes, interval below 0.70' where the interval's lower end is under it); "
    "otherwise both flags are dropped. (The maintainer, 2026-11-25, fixed before the merged "
    "figure existed.)"
)


def merged_value(a: str | None, b: str | None) -> str | None:
    """The merged flag of two flags' codes: present when either is present, absent when both
    are absent, and missing otherwise (one absent and the other missing, or both missing)."""
    if PRESENT in (a, b):
        return PRESENT
    if a == b == ABSENT:
        return ABSENT
    return None


def merged_codes(codes: Codes) -> Codes:
    """The merged flag of every work in a run's codes: (work, ``MERGED``) -> code or None."""
    works = {w for w, _ in codes}
    return {(w, MERGED): merged_value(*(codes.get((w, f)) for f in MERGED_FROM)) for w in works}


def merged_gold(
    sheet_1: Sequence[Mapping[str, str]], sheet_2: Sequence[Mapping[str, str]], codebook: Any
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """The merged flag's gold cells, in reliacode's long form (coder "gold"), from the two
    coders' sheets: the works both coded (``agreement.pair_sheets``, the same works and the
    same code checks as ``agreed_cells``), each coder's own merged value, and the cell only
    where the two agree (empty where they differ). Returns the rows and their counts."""
    pairing = pair_sheets(sheet_1, sheet_2, codebook)
    rows = []
    coder_present = [0, 0]
    tally: Counter[str] = Counter()
    for w in pairing.works:
        values = [merged_value(*(pairing.cell(k, w, f) for f in MERGED_FROM)) for k in (0, 1)]
        for k in (0, 1):
            coder_present[k] += values[k] == PRESENT
        agreed = values[0] if values[0] is not None and values[0] == values[1] else ""
        tally[agreed or "differ"] += 1
        rows.append({"unit": w, "coder": GOLD_CODER, "variable": MERGED, "value": agreed})
    counts = {
        "works": len(pairing.works),
        "agreed": tally[PRESENT] + tally[ABSENT],
        "differ": tally["differ"],
        "agreed_present": tally[PRESENT],
        "agreed_absent": tally[ABSENT],
        "each_coders_present": coder_present,
    }
    return rows, counts


def score_merged(
    reference: Codes, run: Codes, *, seed: int = SEED, resamples: int = RESAMPLES
) -> dict[str, Any]:
    """The merged flag scored once against the reference (its gold cells), by the validation
    plan: reliacode's alpha and kappa with their intervals, the percent agreement, each side's
    counts, the rule of few positives; then the decision by the rule."""
    run_works = {w for w, _ in run}
    works = {w for w, _ in reference if w in run_works}
    codebook = indicator_codebook("commatlas_merged_flags", [MERGED])
    (row,) = _figures(
        codebook,
        reference,
        merged_codes(run),
        [MERGED],
        works,
        ("reference", "model"),
        seed=seed,
        resamples=resamples,
        flags={MERGED},
    )
    released = row["alpha"] is not None and row["alpha"] >= BAR
    return {
        "works": len(works),
        "bar": BAR,
        "seed": seed,
        "resamples": resamples,
        "score": row,
        "decision": (
            f"released: {MERGED} ({row['verdict']})"
            if released
            else f"dropped: both {MERGED_FROM[0]} and {MERGED_FROM[1]} ({row['verdict']})"
        ),
        "released": released,
    }


def _present(row: Mapping[str, Any]) -> list[int] | None:
    """A flag's or topic's counts of works marked present, (reference, model)."""
    counts = row.get("counts") or {}
    if "reference" not in counts or "model" not in counts:
        return None
    return [counts["reference"].get(PRESENT, 0), counts["model"].get(PRESENT, 0)]


def release_tags(score: Mapping[str, Any], merged: Mapping[str, Any]) -> list[dict[str, Any]]:
    """One row per tag of the gold scoring (``score.score``'s result) and the merged flag: its
    figures, its verdict by the plan (the rule of few positives counted per side), whether it
    is released, and why. Figures are the ones the scoring wrote; nothing is scored again."""
    rows = []
    for t in [*score["variables"], *score["topics"]]:
        tag = t["tag"]
        flag = tag.startswith(("method_", "topic_"))
        present = _present(t) if flag else None
        plan = verdict(tag, t["alpha"], t["alpha_low"], min(present) if present else None)
        if tag in MAIN:
            kind, released = "variable", plan.startswith("passes")
            reason = (
                "passes; released with every category"
                if released
                else "fails the bar: a merge of categories is for the maintainer"
            )
        elif tag in DIAGNOSTIC:
            kind, released = "diagnostic", False
            reason = "diagnostic: released only as part of the topic set"
        elif tag in MERGED_FROM:
            kind = "flag"
            released = False
            reason = (
                f"merged into {MERGED}, which is released"
                if merged["released"]
                else f"fails the bar; merged into {MERGED}, which fails too: both dropped"
            )
        elif tag in DROPPED:
            kind = "flag" if tag.startswith("method_") else "topic"
            released, reason = False, DROPPED[tag]
        else:
            kind = "flag" if tag.startswith("method_") else "topic"
            released = plan.startswith("passes")
            reason = plan if released else "fails the bar, with no decision recorded"
        rows.append(_row(tag, kind, t, present, plan, released, reason))
    m = merged["score"]
    present = m.get("present_by_side")
    rows.append(
        _row(
            MERGED,
            "merged flag",
            m,
            present,
            m["verdict"],
            merged["released"],
            f"merged from {MERGED_FROM[0]} and {MERGED_FROM[1]} ({DECIDED_ON}): "
            + ("released by the rule" if merged["released"] else "dropped by the rule"),
        )
    )
    return rows


def _row(
    tag: str,
    kind: str,
    t: Mapping[str, Any],
    present: list[int] | None,
    plan: str,
    released: bool,
    reason: str,
) -> dict[str, Any]:
    return {
        "tag": tag,
        "kind": kind,
        "works": t["works"],
        "percent": t["percent"],
        "alpha": t["alpha"],
        "alpha_low": t["alpha_low"],
        "alpha_high": t["alpha_high"],
        "kappa": t["kappa"],
        "present_gold_model": present,
        "verdict_by_the_plan": plan,
        "released": released,
        "reason": reason,
    }


def by_category(
    reference: Codes,
    run: Codes,
    variable: str,
    categories: Sequence[str],
    *,
    seed: int = SEED,
    resamples: int = RESAMPLES,
) -> dict[str, Any]:
    """A diagnostic of one variable with categories: on the works both sides coded, for each
    category the reference's count, the model's, the works both gave it, and one-vs-rest
    figures (the category against all others: percent agreement and alpha, by the same rule
    of few positives); and the confusion counts (reference code -> model code). Counts only."""
    pairs = {
        w: (code, run.get((w, v)))
        for (w, v), code in reference.items()
        if v == variable and code is not None and run.get((w, v)) is not None
    }
    names = [f"{variable}__{c}" for c in categories]
    first: Codes = {}
    second: Codes = {}
    for w, (r, m) in pairs.items():
        for c in categories:
            first[(w, f"{variable}__{c}")] = PRESENT if r == c else ABSENT
            second[(w, f"{variable}__{c}")] = PRESENT if m == c else ABSENT
    figures = _figures(
        indicator_codebook(f"{variable}_by_category", names),
        first,
        second,
        names,
        set(pairs),
        ("reference", "model"),
        seed=seed,
        resamples=resamples,
        flags=set(names),
    )
    by_name = {f["tag"]: f for f in figures}
    rows = []
    for c in categories:
        f = by_name[f"{variable}__{c}"]
        rows.append(
            {
                "category": c,
                "reference": sum(1 for r, _ in pairs.values() if r == c),
                "model": sum(1 for _, m in pairs.values() if m == c),
                "both": sum(1 for r, m in pairs.values() if r == m == c),
                "one_vs_rest_percent": f["percent"],
                "one_vs_rest_alpha": f["alpha"],
                "one_vs_rest_alpha_low": f["alpha_low"],
                "one_vs_rest_alpha_high": f["alpha_high"],
            }
        )
    confusion: dict[str, dict[str, int]] = {}
    for r, m in pairs.values():
        if r != m:
            confusion.setdefault(r, Counter())[m] += 1
    return {
        "variable": variable,
        "works": len(pairs),
        "agree": sum(1 for r, m in pairs.values() if r == m),
        "categories": rows,
        "confusions": {r: dict(Counter(c).most_common()) for r, c in sorted(confusion.items())},
        "note": (
            "A diagnostic only: the variable passes as a whole and keeps every category. A "
            "category's one-vs-rest alpha is withheld when one side gives it to fewer than 5 "
            "works."
        ),
    }
