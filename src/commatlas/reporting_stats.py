"""The reporting study's intervals for shares (``docs/reporting-study.md``, section 8 and section
10, item 28). Pure arithmetic: nothing is read or written."""

from __future__ import annotations

import math

#: The 97.5th percentile of the normal distribution.
Z = 1.959963984540054


def wilson(p: float, n: float) -> tuple[float, float]:
    """The 95% Wilson interval of a share ``p`` of ``n``, which may be an effective sample size.
    An infinite ``n`` (nothing was left to chance) gives the share itself."""
    if n <= 0:
        raise ValueError("a share needs a sample size above zero")
    if math.isinf(n):
        return p, p
    q = Z * Z / n
    middle = (p + q / 2) / (1 + q)
    half = Z * math.sqrt(p * (1 - p) / n + q / (4 * n)) / (1 + q)
    return max(0.0, middle - half), min(1.0, middle + half)


def newcombe(
    p: float, p_limits: tuple[float, float], q: float, q_limits: tuple[float, float]
) -> tuple[float, float]:
    """The 95% interval of ``p - q`` for two independent shares, from their Wilson intervals
    (Newcombe's hybrid score interval)."""
    (l, u), (m, v) = p_limits, q_limits  # noqa: E741
    low = p - q - math.sqrt((p - l) ** 2 + (v - q) ** 2)
    high = p - q + math.sqrt((u - p) ** 2 + (q - m) ** 2)
    return low, high
