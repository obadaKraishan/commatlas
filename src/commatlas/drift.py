"""The drift measurement: how often OpenAlex changes the text a work was tagged on, and how.

The re-tagging rule (``docs/validation-plan.md``, section 4b) tags a work again when its tagged
input changes: the hash of its title or of its abstract. Before the rule is switched on, a
seeded sample of works tagged in version 1.0.0 is read again, one free single-record lookup
each, and every change is sorted into one kind, without printing any text:

- **(a) formatting:** equal once both texts are normalized (``normalized``: Unicode NFKC, lower
  case, punctuation removed, spacing collapsed);
- **(b) word order:** the same normalized words, in another order;
- **(c) different words:** anything else;
- **(d) added or removed:** one side has the text and the other has none.

**The draw** (``draw``): the works of the tagging population, proportionally by publication year
(largest remainder), so the sample weighs every work the same; within a year, a seeded draw.

**The rule** (``rule``), fixed before the lookups (the maintainer, 2026-11-26): over every change
(title and abstract changes pooled), if (a) is more than half, the rule hashes the normalized
form; if (b) is more than half, the measurement stops and reports, since a word-order hash is
the maintainer's decision; otherwise the plain hash stays.

Everything returned is counts. The per-work records (ids and kinds, never text) stay in
``data/interim/`` (gitignored).
"""

from __future__ import annotations

import math
import random
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

FORMATTING, WORD_ORDER, DIFFERENT, ADDED_REMOVED = (
    "formatting",
    "word_order",
    "different_words",
    "added_or_removed",
)
KINDS = (FORMATTING, WORD_ORDER, DIFFERENT, ADDED_REMOVED)
LETTER = {FORMATTING: "a", WORD_ORDER: "b", DIFFERENT: "c", ADDED_REMOVED: "d"}
FIELDS = ("title", "abstract")
#: What a lookup found.
SAME, CHANGED, MERGED, NOT_FOUND = "same", "changed", "merged", "not_found"
#: The decisions of the rule.
PLAIN, NORMALIZED, STOP = "plain", "normalized", "stop_word_order"
Z95 = 1.959963984540054


def normalized(text: str | None) -> str | None:
    """Unicode NFKC, lower case, every punctuation character (Unicode category P) removed, and
    runs of white space collapsed to one space; None stays None."""
    if text is None:
        return None
    folded = unicodedata.normalize("NFKC", text).lower()
    kept = "".join(" " if unicodedata.category(ch).startswith("P") else ch for ch in folded)
    return " ".join(kept.split())


def kind(old: str | None, new: str | None) -> str | None:
    """The kind of a change between two versions of a text, or None when they are equal."""
    if old == new:
        return None
    if old is None or new is None:
        return ADDED_REMOVED
    a, b = normalized(old), normalized(new)
    if a == b:
        return FORMATTING
    if sorted((a or "").split()) == sorted((b or "").split()):
        return WORD_ORDER
    return DIFFERENT


def wilson(k: int, n: int, z: float = Z95) -> tuple[float | None, float | None]:
    """The Wilson score interval of k successes in n trials (95% by default)."""
    if n <= 0:
        return None, None
    p = k / n
    centre = p + z * z / (2 * n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    denominator = 1 + z * z / n
    low = 0.0 if k == 0 else max(0.0, (centre - half) / denominator)
    high = 1.0 if k == n else min(1.0, (centre + half) / denominator)
    return low, high


def share(k: int, n: int) -> dict[str, Any]:
    low, high = wilson(k, n)
    return {
        "count": k,
        "of": n,
        "share": k / n if n else None,
        "wilson_low": low,
        "wilson_high": high,
    }


def allocate(sizes: Mapping[Any, int], n: int) -> dict[Any, int]:
    """n split across the groups in proportion to their sizes, by the largest remainder (ties
    to the smaller key)."""
    total = sum(sizes.values())
    if n > total:
        raise ValueError(f"a sample of {n} from {total} works")
    exact = {g: n * s / total for g, s in sizes.items()}
    out = {g: math.floor(x) for g, x in exact.items()}
    left = n - sum(out.values())
    for g in sorted(sizes, key=lambda g: (-(exact[g] - out[g]), g))[:left]:
        out[g] += 1
    return out


def draw(works: Iterable[tuple[str, int]], n: int, seed: int) -> list[str]:
    """A seeded sample of n work ids, proportional by year: ``works`` is (id, year) pairs."""
    by_year: dict[int, list[str]] = {}
    for wid, year in works:
        by_year.setdefault(int(year), []).append(wid)
    counts = allocate({y: len(ids) for y, ids in by_year.items()}, n)
    chosen = []
    for year in sorted(by_year):
        if counts[year]:
            rng = random.Random(f"{seed}-{year}")
            chosen += rng.sample(sorted(by_year[year]), counts[year])
    return sorted(chosen)


def title_of(work: Mapping[str, Any]) -> str | None:
    """A work's title as ``normalize.work_row`` takes it."""
    return work.get("title") or work.get("display_name")


def compare(
    asked: str,
    old: Mapping[str, Any],
    new: Mapping[str, Any] | None,
    rebuilt: str | None,
) -> dict[str, Any]:
    """One work's record: what the lookup found and the kind of each change. ``old`` holds the
    1.0.0 title, abstract and updated_date; ``new`` the lookup's answer (None for a 404);
    ``rebuilt`` the abstract rebuilt from the answer. No text in the record."""
    day = old.get("publication_date")
    record: dict[str, Any] = {
        "id": asked,
        "year": old.get("publication_year"),
        "date": str(day) if day is not None else None,
    }
    if new is None:
        return {**record, "status": NOT_FOUND}
    got = str(new.get("id") or "").rstrip("/").rsplit("/", 1)[-1]
    if got != asked:
        return {**record, "status": MERGED}
    kinds = {
        "title": kind(old.get("title"), title_of(new)),
        "abstract": kind(old.get("abstract"), rebuilt),
    }
    status = CHANGED if any(kinds.values()) else SAME
    return {
        **record,
        "status": status,
        "title_kind": kinds["title"],
        "abstract_kind": kinds["abstract"],
        "updated_date_changed": new.get("updated_date") != old.get("updated_date"),
    }


def rule(pooled: Mapping[str, int]) -> dict[str, Any]:
    """The decision over every change, title and abstract pooled."""
    total = sum(pooled.get(k, 0) for k in KINDS)
    a, b = pooled.get(FORMATTING, 0), pooled.get(WORD_ORDER, 0)
    if total and a > total / 2:
        decision, why = NORMALIZED, "(a) formatting is more than half of the changes"
    elif total and b > total / 2:
        decision, why = STOP, "(b) word order is more than half: the maintainer decides"
    else:
        decision, why = PLAIN, "neither (a) nor (b) is more than half of the changes"
    return {"changes": total, "formatting": a, "word_order": b, "decision": decision, "why": why}


def _group(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    read = [r for r in records if r["status"] in (SAME, CHANGED)]
    changed = [r for r in read if r["status"] == CHANGED]
    out: dict[str, Any] = {
        "works": len(records),
        "read": len(read),
        "changed": share(len(changed), len(read)),
    }
    for field in FIELDS:
        kinds = Counter(r[f"{field}_kind"] for r in read if r.get(f"{field}_kind"))
        n = sum(kinds.values())
        out[field] = {
            "changed": share(n, len(read)),
            "by_kind": {k: share(kinds.get(k, 0), n) for k in KINDS},
        }
    return out


def summarize(records: Sequence[Mapping[str, Any]], window_from: str) -> dict[str, Any]:
    """The counts of the measurement: by status, by field and kind with Wilson intervals, the
    pooled kinds and the rule; also by group of years and for the works of the window."""
    status = Counter(r["status"] for r in records)
    read = [r for r in records if r["status"] in (SAME, CHANGED)]
    pooled: Counter[str] = Counter()
    for r in read:
        for field in FIELDS:
            if r.get(f"{field}_kind"):
                pooled[r[f"{field}_kind"]] += 1
    total = sum(pooled.values())
    both = sum(1 for r in read if r.get("title_kind") and r.get("abstract_kind"))
    groups = {
        "2000_to_2009": [r for r in records if (r["year"] or 0) < 2010],
        "2010_to_2019": [r for r in records if 2010 <= (r["year"] or 0) < 2020],
        "2020_on": [r for r in records if (r["year"] or 0) >= 2020],
        f"dated_from_{window_from}": [r for r in records if (r["date"] or "") >= window_from],
    }
    return {
        "lookups": len(records),
        "by_status": {s: status.get(s, 0) for s in (SAME, CHANGED, MERGED, NOT_FOUND)},
        "updated_date_changed": share(
            sum(1 for r in read if r.get("updated_date_changed")), len(read)
        ),
        **_group(records),
        "works_with_both_changed": both,
        "pooled_changes": {
            "changes": total,
            "by_kind": {f"({LETTER[k]}) {k}": share(pooled.get(k, 0), total) for k in KINDS},
        },
        "by_group_of_years": {name: _group(rs) for name, rs in groups.items()},
        "rule": rule(pooled),
    }
