"""The order check: does agreement, or a coder's way of coding, drift along the sheet?

Both coders code a sample's works in the same order, and a long sitting can leave a trace: a
coder tires, settles into a habit or reads a definition differently by the end. This splits
the shared order into blocks (three blocks of 100 for the gold set) and gives, per block:

- **Agreement** on ``primary_topic``, ``primary_method`` and ``empirical`` (percent with a
  Wilson 95% interval; nominal alpha with a bootstrap interval within the block), and on the
  topics as a set (exact matches; alpha pooled over the topic indicators).
- **Each coder's habits:** the share of ``other`` in ``primary_topic`` and in
  ``primary_method``, the share of works with no secondary topic, the mean number of method
  flags marked present, and the ``cannot_code`` count.

**More than noise?** For each figure, a seeded permutation test asks how often the blocks'
range (the largest block figure minus the smallest) would be as wide if the same works were
dealt into blocks at random. The p-values are given raw and Holm-adjusted over every figure
tested, since some test comes out small by chance when many are run.

Only counts, shares and figures are returned: no work id, no title, no abstract, no note.
Its alphas use ``commatlas.agreement``'s own alpha, which equals reliacode's (a test holds
them equal): the permutation test recomputes alpha many thousand times, and reliacode has no
permutation test.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from commatlas.agreement import (
    CODERS,
    LEVEL,
    NO_TOPIC,
    PRESENT,
    RESAMPLES,
    SEED,
    alpha_from_stats,
    bootstrap,
    combine_stats,
    resample_indices,
    row_status,
    topic_set,
    unit_stats,
)
from commatlas.coding import METHOD_PREFIX, cannot_code_of

BLOCK_VARIABLES = ("primary_topic", "primary_method", "empirical")
OTHER_CODE = "other"
OTHER_VARIABLES = ("primary_topic", "primary_method")
PERMUTATIONS = 2000
#: The Holm-adjusted p below which a figure is said to move by more than the noise.
NOISE_LEVEL = 0.05
Z = 1.959963984540054  # the standard normal's 97.5% point


def wilson(k: int, n: int, z: float = Z) -> tuple[float | None, float | None]:
    """The Wilson score interval for a share of k in n."""
    if n == 0:
        return None, None
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def block_labels(n_items: int, blocks: int) -> list[int]:
    """The block of each position: equal runs of the order (0 … blocks - 1)."""
    return [i * blocks // n_items for i in range(n_items)]


def permutation_p(
    labels: Sequence[int],
    statistic: Callable[[Sequence[int]], float | None],
    blocks: int,
    permutations: int = PERMUTATIONS,
    seed: int = SEED,
) -> tuple[float | None, float | None]:
    """The observed range of ``statistic`` across the blocks, and its permutation p-value.

    ``labels`` gives each item's block. The labels are shuffled ``permutations`` times (the
    blocks keep their sizes), and p = (1 + permuted ranges at least as wide) / (1 + defined
    permutations). Both are None when a block's figure is not defined."""

    def spread(lab: Sequence[int]) -> float | None:
        groups: list[list[int]] = [[] for _ in range(blocks)]
        for i, b in enumerate(lab):
            groups[b].append(i)
        values = [statistic(g) for g in groups]
        if any(v is None for v in values):
            return None
        return max(values) - min(values)  # type: ignore[type-var,operator]

    observed = spread(labels)
    if observed is None:
        return None, None
    rng = random.Random(seed)
    shuffled = list(labels)
    wider = defined = 0
    for _ in range(permutations):
        rng.shuffle(shuffled)
        r = spread(shuffled)
        if r is None:
            continue
        defined += 1
        wider += r >= observed - 1e-12
    return observed, (1 + wider) / (1 + defined)


def holm(pvalues: Sequence[float | None]) -> list[float | None]:
    """Holm's step-down adjustment; a None stays None and is not counted."""
    ranked = sorted((p, i) for i, p in enumerate(pvalues) if p is not None)
    m = len(ranked)
    out: list[float | None] = [None] * len(pvalues)
    running = 0.0
    for rank, (p, i) in enumerate(ranked):
        running = max(running, min(1.0, (m - rank) * p))
        out[i] = running
    return out


def _share(hits: Sequence[bool | None], idx: Sequence[int]) -> float | None:
    """The share of True among the items of ``idx`` whose hit is not None."""
    kept = [i for i in idx if hits[i] is not None]
    return sum(bool(hits[i]) for i in kept) / len(kept) if kept else None


def _mean(values: Sequence[float], idx: Sequence[int]) -> float | None:
    return sum(values[i] for i in idx) / len(idx) if idx else None


def _blocks_of(labels: Sequence[int], blocks: int) -> list[list[int]]:
    groups: list[list[int]] = [[] for _ in range(blocks)]
    for i, b in enumerate(labels):
        groups[b].append(i)
    return groups


def _figure(
    name: str,
    kind: str,
    labels: Sequence[int],
    blocks: int,
    statistic: Callable[[Sequence[int]], float | None],
    *,
    hits: Sequence[bool | None] | None = None,
    resamples: int,
    permutations: int,
    seed: int,
) -> dict[str, Any]:
    """One figure per block, with its interval, and the permutation test of their range.
    A share (``hits`` given; None for a work it does not count) gets a Wilson interval;
    anything else a bootstrap within the block."""
    per_block = []
    for b, idx in enumerate(_blocks_of(labels, blocks), start=1):
        value = statistic(idx)
        if hits is not None:
            kept = [i for i in idx if hits[i] is not None]
            k = sum(bool(hits[i]) for i in kept)
            low, high = wilson(k, len(kept))
            per_block.append(
                {
                    "block": b,
                    "works": len(kept),
                    "count": k,
                    "value": value,
                    "low": low,
                    "high": high,
                }
            )
            continue
        low = high = None
        if value is not None and idx:
            draws = resample_indices(len(idx), resamples, seed + b)
            low, high, _ = bootstrap(lambda d, idx=idx: statistic([idx[j] for j in d]), draws)
        per_block.append({"block": b, "works": len(idx), "value": value, "low": low, "high": high})
    observed, p = permutation_p(labels, statistic, blocks, permutations, seed)
    return {"figure": name, "kind": kind, "blocks": per_block, "range": observed, "p": p}


def order_check(
    sheet_1: Sequence[Mapping[str, str]],
    sheet_2: Sequence[Mapping[str, str]],
    codebook: Any,
    *,
    blocks: int = 3,
    resamples: int = RESAMPLES,
    permutations: int = PERMUTATIONS,
    seed: int = SEED,
) -> dict[str, Any]:
    """The order check on two sheets that hold the same works in the same order."""
    ids_1 = [r["id"] for r in sheet_1 if r.get("id")]
    ids_2 = [r["id"] for r in sheet_2 if r.get("id")]
    if ids_1 != ids_2:
        return {"skipped": "the two sheets do not hold the same works in the same order"}
    if len(ids_1) < blocks:
        return {"skipped": f"fewer works than blocks ({len(ids_1)} < {blocks})"}
    variables = [v.name for v in codebook.variables]
    codes = {v.name: set(v.codes) for v in codebook.variables}
    flags = [v for v in variables if v.startswith(METHOD_PREFIX)]
    sheets = [{r["id"]: r for r in s if r.get("id")} for s in (sheet_1, sheet_2)]
    has_col = [bool(s) and "cannot_code" in s[0] for s in (sheet_1, sheet_2)]
    status = [
        {w: row_status(sheets[k][w], variables, has_column=has_col[k]) for w in ids_1}
        for k in (0, 1)
    ]
    position_block = dict(zip(ids_1, block_labels(len(ids_1), blocks), strict=True))
    settings = {"resamples": resamples, "permutations": permutations, "seed": seed}

    def code(k: int, w: str, v: str) -> str | None:
        value = sheets[k][w].get(v) or ""
        return value if value in codes[v] else None

    # Agreement, on the works both coders coded.
    both = [w for w in ids_1 if status[0][w] == status[1][w] == "coded"]
    labels = [position_block[w] for w in both]
    agreement = []
    for v in BLOCK_VARIABLES:
        pairs = [(code(0, w, v), code(1, w, v)) for w in both]
        hits = [None if a is None or b is None else a == b for a, b in pairs]
        parts = [unit_stats(p) for p in pairs]
        agreement.append(
            _figure(
                f"{v}: percent agreement",
                "percent",
                labels,
                blocks,
                lambda idx, hits=hits: _share(hits, idx),
                hits=hits,
                resamples=resamples,
                permutations=permutations,
                seed=seed,
            )
        )
        agreement.append(
            _figure(
                f"{v}: alpha",
                "alpha",
                labels,
                blocks,
                lambda idx, parts=parts: alpha_from_stats(parts[i] for i in idx),
                resamples=resamples,
                permutations=permutations,
                seed=seed,
            )
        )
    topics = [c for c in codebook.variables[0].codes]
    sets = [(topic_set(sheets[0][w]), topic_set(sheets[1][w])) for w in both]
    exact = [a == b for a, b in sets]
    topic_parts = [
        combine_stats(
            unit_stats((PRESENT if t in a else "absent", PRESENT if t in b else "absent"))
            for t in topics
        )
        for a, b in sets
    ]
    agreement.append(
        _figure(
            "topics as a set: exact match",
            "percent",
            labels,
            blocks,
            lambda idx: _share(exact, idx),
            hits=exact,
            resamples=resamples,
            permutations=permutations,
            seed=seed,
        )
    )
    agreement.append(
        _figure(
            "topics as a set: pooled alpha",
            "alpha",
            labels,
            blocks,
            lambda idx: alpha_from_stats(topic_parts[i] for i in idx),
            resamples=resamples,
            permutations=permutations,
            seed=seed,
        )
    )

    # Each coder's habits, on the works that coder coded.
    coders: dict[str, list[dict[str, Any]]] = {}
    for k, name in enumerate(CODERS):
        coded = [w for w in ids_1 if status[k][w] == "coded"]
        lab = [position_block[w] for w in coded]
        figures = []
        for v in OTHER_VARIABLES:
            hits = [code(k, w, v) == OTHER_CODE for w in coded]
            figures.append(
                _figure(
                    f"share of {v} = {OTHER_CODE}",
                    "share",
                    lab,
                    blocks,
                    lambda idx, hits=hits: _share(hits, idx),
                    hits=hits,
                    resamples=resamples,
                    permutations=permutations,
                    seed=seed,
                )
            )
        hits = [code(k, w, "secondary_topic_1") == NO_TOPIC for w in coded]
        figures.append(
            _figure(
                "share with no secondary topic",
                "share",
                lab,
                blocks,
                lambda idx, hits=hits: _share(hits, idx),
                hits=hits,
                resamples=resamples,
                permutations=permutations,
                seed=seed,
            )
        )
        counts = [float(sum(code(k, w, f) == PRESENT for f in flags)) for w in coded]
        figures.append(
            _figure(
                "mean method flags present",
                "mean",
                lab,
                blocks,
                lambda idx, counts=counts: _mean(counts, idx),
                resamples=resamples,
                permutations=permutations,
                seed=seed,
            )
        )
        marked = [0] * blocks
        for w in ids_1:
            if cannot_code_of(sheets[k][w], variables, has_column=has_col[k]):
                marked[position_block[w]] += 1
        figures.append(
            {
                "figure": "cannot_code",
                "kind": "count",
                "blocks": [{"block": b + 1, "count": n} for b, n in enumerate(marked)],
            }
        )
        coders[name] = figures

    tested = [f for f in agreement if f.get("p") is not None] + [
        f for figs in coders.values() for f in figs if f.get("p") is not None
    ]
    for f, adjusted in zip(tested, holm([f["p"] for f in tested]), strict=True):
        f["p_holm"] = adjusted
    moved = [f["figure"] for f in tested if f["p_holm"] is not None and f["p_holm"] < NOISE_LEVEL]
    raw = sum(1 for f in tested if f["p"] < NOISE_LEVEL)
    smallest = min((f["p_holm"] for f in tested if f["p_holm"] is not None), default=None)
    return {
        "blocks": blocks,
        "block_sizes": [sum(1 for b in position_block.values() if b == i) for i in range(blocks)],
        "order": "the sheets' shared order, split into equal runs",
        "works_coded_by_both": len(both),
        "agreement": agreement,
        "coders": coders,
        "tests": len(tested),
        "raw_p_below_0.05": raw,
        "verdict": verdict(moved, raw, len(tested), smallest),
        "settings": {
            **settings,
            "interval": f"Wilson {LEVEL:.0%} for shares; bootstrap percentile {LEVEL:.0%} "
            "within the block for alphas and means",
            "test": "permutation of the block labels; statistic: the range across blocks; "
            "p-values Holm-adjusted over every figure tested",
        },
    }


def verdict(moved: Sequence[str], raw: int, tests: int, smallest: float | None) -> str:
    """One plain sentence on what the order check shows."""
    if moved:
        return (
            f"{len(moved)} of {tests} figures move across the blocks by more than the noise "
            f"(Holm-adjusted p below {NOISE_LEVEL}): {', '.join(moved)}."
        )
    low = f"; the smallest Holm-adjusted p is {smallest:.2f}" if smallest is not None else ""
    return (
        f"No figure moves across the blocks by more than the noise: none of the {tests} figures "
        f"tested has a Holm-adjusted p below {NOISE_LEVEL} ({raw} had a raw p below "
        f"{NOISE_LEVEL}{low})."
    )


def _v(x: float | None, kind: str) -> str:
    if x is None:
        return "n/a"
    return f"{x:.0%}" if kind in ("percent", "share") else f"{x:.2f}"


def summary_lines(result: Mapping[str, Any]) -> list[str]:
    """The printed order check: figures and counts only."""
    if "skipped" in result:
        return [f"  order check skipped: {result['skipped']}"]
    out = [
        f"  order check: {result['blocks']} blocks of {result['block_sizes']} works; "
        f"{result['tests']} figures tested"
    ]

    def lines(figures: Sequence[Mapping[str, Any]], indent: str) -> list[str]:
        rows = []
        for f in figures:
            if f["kind"] == "count":
                counts = "  ".join(f"{b['count']:>3}" for b in f["blocks"])
                rows.append(f"{indent}{f['figure']:<40}{counts}")
                continue
            cells = "  ".join(
                f"{_v(b['value'], f['kind'])} [{_v(b['low'], f['kind'])}, "
                f"{_v(b['high'], f['kind'])}]"
                for b in f["blocks"]
            )
            p = f"p {f['p']:.3f}, Holm {f['p_holm']:.3f}" if f.get("p") is not None else ""
            rows.append(f"{indent}{f['figure']:<40}{cells}  {p}")
        return rows

    out += lines(result["agreement"], "    ")
    for name, figures in result["coders"].items():
        out.append(f"  {name}:")
        out += lines(figures, "    ")
    out.append(f"  {result['verdict']}")
    return out
