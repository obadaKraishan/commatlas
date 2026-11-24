"""The blind recheck: each coder codes some gold works a second time.

Agreement between two coders is bounded by each coder's agreement with themself: a coder who
gives one work different codes on different days caps what anyone can agree with. So after
the gold sheets come back, each coder gets a **recheck copy**: a blank sheet of the same few
works (30 for gold v2), drawn with a seed from the works both coders coded without a problem
in either sheet, in a fresh shuffled order that differs between the coders. The copy carries
a date in its file name, and its about sheet asks the coder to code the works as any others,
alone and without looking at the gold sheet.

- **The design file** (``data/gold/recheck_<sample>_<version>.csv``) is tracked: the ids,
  the seed, each coder's order and the date. It names the coders ``coder_1`` and ``coder_2``,
  never their initials.
- **The copies** hold titles and abstracts, so they live in
  ``data/interim/coding/recheck/`` (gitignored).
- **The score** (``score``) sets one coder's first pass, the gold sheet, against the same
  coder's second pass, the recheck copy: per variable the works, the percent agreement and
  nominal alpha with a bootstrap interval, and the topics as a set. It returns figures and
  counts, never an id or a code of a work.

Its figures are reliacode's, as in ``commatlas.agreement``.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from typing import Any

from commatlas.agreement import NOTE, RESAMPLES, SEED, compare, row_status
from commatlas.coding import CODER_RE, CheckResult, CodingError

SAMPLE = "recheck"
N = 30
DESIGN_COLUMNS = [
    "id",
    "sample",
    "source",
    "seed",
    "coder_1_position",
    "coder_2_position",
    "not_before",
]
POSITION = {"coder_1": "coder_1_position", "coder_2": "coder_2_position"}
READ_ME = (
    "Code these {n} works as you would any others, alone, and without looking at your gold "
    "sheet. The point is to see how steady one person's coding is; nobody is graded."
)


def eligible(
    sheet_1: Sequence[Mapping[str, str]],
    sheet_2: Sequence[Mapping[str, str]],
    checks: Sequence[CheckResult],
    variables: Sequence[str],
) -> list[str]:
    """The works both coders coded, with no problem in either sheet's check, in coder_1's
    order. A work marked in ``cannot_code`` by either coder is not eligible."""
    rows = [{r["id"]: r for r in s if r.get("id")} for s in (sheet_1, sheet_2)]
    has_col = [bool(s) and "cannot_code" in s[0] for s in (sheet_1, sheet_2)]
    flagged = {p.where for c in checks for p in c.problems}
    return [
        w
        for w in rows[0]
        if w in rows[1]
        and w not in flagged
        and all(row_status(rows[k][w], variables, has_column=has_col[k]) == "coded" for k in (0, 1))
    ]


def draw(pool: Sequence[str], n: int = N, seed: int = SEED) -> tuple[list[str], list[list[str]]]:
    """The recheck works and each coder's order: ``n`` works drawn from ``pool`` with the
    seed, then two shuffles from the same generator, drawn again until they differ."""
    if n > len(pool):
        raise CodingError(f"the recheck needs {n} works, but only {len(pool)} are eligible")
    rng = random.Random(seed)
    chosen = set(rng.sample(list(pool), n))
    works = [w for w in pool if w in chosen]
    first = rng.sample(works, n)
    second = rng.sample(works, n)
    while n > 1 and second == first:
        second = rng.sample(works, n)
    return works, [first, second]


def design_rows(
    works: Sequence[str],
    orders: Sequence[Sequence[str]],
    *,
    source: str,
    seed: int,
    not_before: str,
) -> list[dict[str, Any]]:
    """The design file's rows, sorted by id: each work's place in each coder's order."""
    places = [{w: i for i, w in enumerate(order, start=1)} for order in orders]
    return [
        {
            "id": w,
            "sample": SAMPLE,
            "source": source,
            "seed": seed,
            "coder_1_position": places[0][w],
            "coder_2_position": places[1][w],
            "not_before": not_before,
        }
        for w in sorted(works)
    ]


def coder_order(design: Sequence[Mapping[str, str]], coder: str) -> list[str]:
    """One coder's order of the recheck works, from the design file."""
    column = POSITION[coder]
    return [r["id"] for r in sorted(design, key=lambda r: int(r[column]))]


def sheet_name(not_before: str, source: str, initials: str) -> str:
    """``DO-NOT-OPEN-BEFORE-<date>_<source>_recheck_<initials>.xlsx``."""
    if not CODER_RE.match(initials):
        raise CodingError("the coder is given by 2 to 4 letters (initials)")
    return f"DO-NOT-OPEN-BEFORE-{not_before}_{source}_recheck_{initials}.xlsx"


def about_lines(n: int, not_before: str) -> list[tuple[str, str]]:
    """The read-me lines at the top of a recheck copy's about sheet."""
    return [
        ("read me", READ_ME.format(n=n)),
        ("not before", f"Open and code this sheet on or after {not_before}."),
    ]


def sheet_coder(check: CheckResult) -> str:
    """The one set of initials in a sheet's ``coder`` column."""
    coders = [c for c in check.coders if c]
    if len(coders) != 1 or not CODER_RE.match(coders[0]):
        raise CodingError("a sheet's coder column must hold one set of initials (2 to 4 letters)")
    return coders[0]


def score(
    first: Sequence[Mapping[str, str]],
    second: Sequence[Mapping[str, str]],
    design: Sequence[Mapping[str, str]],
    codebook: Any,
    *,
    coder: str,
    codebook_label: str,
    resamples: int = RESAMPLES,
    seed: int = SEED,
) -> dict[str, Any]:
    """One coder's first pass (the gold sheet) against the second (the recheck copy), on the
    recheck works: figures and counts only."""
    ids = {r["id"] for r in design}
    first_rows = [r for r in first if r.get("id") in ids]
    c = compare(
        first_rows,
        list(second),
        codebook,
        sample=SAMPLE,
        codebook_label=codebook_label,
        resamples=resamples,
        seed=seed,
    )
    rename = {
        "rows": "works",
        "coder_1_present": "first_present",
        "coder_2_present": "second_present",
        "both_present": "both_present",
        "either_present": "either_present",
    }
    variables = []
    for r in c.variables:
        d = asdict(r)
        variables.append({rename.get(k, k): v for k, v in d.items()})
    reasons = Counter(
        item["reason"].replace("coder_1", "first pass").replace("coder_2", "second pass")
        for item in c.left_out
    )
    t = c.topics
    return {
        "coder": coder,
        "design_works": len(ids),
        "works": c.works,
        "left_out": {"works": len(c.left_out), "by_reason": dict(sorted(reasons.items()))},
        "variables": variables,
        "topics": {
            k: t[k]
            for k in (
                "works",
                "exact_match",
                "mean_jaccard",
                "pooled_alpha",
                "pooled_low",
                "pooled_high",
            )
        },
        "works_agreed_on_everything": len(c.agreed_ids),
        "settings": {**c.settings, "first": "the gold sheet", "second": "the recheck copy"},
        "note": NOTE,
    }


def summary_lines(result: Mapping[str, Any]) -> list[str]:
    """The printed score: figures and counts only."""
    out = [
        f"recheck, {result['coder']}: {result['works']} of {result['design_works']} works coded "
        f"in both passes; {result['works_agreed_on_everything']} agreed on everything",
        f"  {'variable':<34}{'works':>6}{'agree':>8}{'alpha':>8}  95% interval",
    ]
    for r in result["variables"]:
        alpha = "n/a" if r["alpha"] is None else f"{r['alpha']:.2f}"
        interval = f"[{r['low']:.2f}, {r['high']:.2f}]" if r["low"] is not None else r["note"]
        pct = "n/a" if r["percent"] is None else f"{r['percent']:.0%}"
        out.append(f"  {r['variable']:<34}{r['works']:>6}{pct:>8}{alpha:>8}  {interval}")
    t = result["topics"]
    alpha = "n/a" if t["pooled_alpha"] is None else f"{t['pooled_alpha']:.2f}"
    out.append(f"  topics as a set: {t['exact_match']} of {t['works']} match; pooled alpha {alpha}")
    return out
