"""The order check (commatlas.order_effects). Every code here is synthetic."""

import json
import re

import pytest

from commatlas.codebook import DEFAULT_CODEBOOK, coding_columns, load
from commatlas.order_effects import (
    block_labels,
    holm,
    order_check,
    permutation_p,
    summary_lines,
    wilson,
)
from test_codebook import ROOT

TOPICS = ("health", "political", "journalism")


def test_wilson_matches_the_published_formula():
    low, high = wilson(5, 10)
    assert low == pytest.approx(0.2366, abs=1e-4) and high == pytest.approx(0.7634, abs=1e-4)
    low, high = wilson(0, 10)
    assert low == 0.0 and high == pytest.approx(0.2775, abs=1e-4)
    assert wilson(0, 0) == (None, None)


def test_holm_steps_down_and_keeps_the_order():
    # Sorted: 0.01 x 3 = 0.03; 0.03 x 2 = 0.06; 0.04 x 1 = 0.04, raised to 0.06.
    assert holm([0.01, 0.04, 0.03, None]) == pytest.approx([0.03, 0.06, 0.06, None])
    assert holm([0.6, 0.9]) == [1.0, 1.0]


def test_block_labels_are_equal_runs_of_the_order():
    assert block_labels(10, 3) == [0, 0, 0, 0, 1, 1, 1, 2, 2, 2]
    assert [block_labels(300, 3).count(b) for b in range(3)] == [100, 100, 100]


def test_a_drift_is_more_than_the_noise_and_a_flat_order_is_not():
    labels = block_labels(60, 3)
    drift = [True] * 40 + [False] * 20

    def share(hits):
        return lambda idx: sum(hits[i] for i in idx) / len(idx)

    observed, p = permutation_p(labels, share(drift), 3, 500, 1)
    assert observed == 1.0 and p < 0.01
    observed, p = permutation_p(labels, share([True, False] * 30), 3, 500, 1)
    assert observed == 0.0 and p == 1.0
    assert permutation_p(labels, lambda idx: None, 3, 10, 1) == (None, None)
    assert permutation_p(labels, share(drift), 3, 200, 9) == permutation_p(
        labels, share(drift), 3, 200, 9
    )


def _row(variables, i, **codes):
    row = {"id": f"W{i}", "cannot_code": "", "coder": "XX"}
    row.update({v: "absent" for v in variables if v.startswith("method_")})
    row.update(
        primary_topic=TOPICS[i % 3],
        secondary_topic_1="none",
        secondary_topic_2="none",
        empirical="empirical" if i % 2 else "not_empirical",
        primary_method="survey" if i % 2 else "theoretical",
    )
    if i % 2:
        row["method_survey"] = "present"
    row.update(codes)
    return row


def _sheets(variables, n=30):
    one = [_row(variables, i) for i in range(n)]
    two = [_row(variables, i) for i in range(n)]
    return one, two


def test_the_order_check_finds_a_late_drift(monkeypatch):
    monkeypatch.chdir(ROOT)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    one, two = _sheets(variables)
    for row in two[20:]:  # coder_2 reads the last block's topics differently
        row["primary_topic"] = "other"
    blank = {v: ("absent" if v.startswith("method_") else "") for v in variables}
    one[3].update(blank, cannot_code="no_usable_abstract")
    two[3].update(blank, cannot_code="no_usable_abstract")
    r = order_check(one, two, cb, blocks=3, resamples=100, permutations=1000, seed=4)
    assert r["block_sizes"] == [10, 10, 10] and r["works_coded_by_both"] == 29
    by = {f["figure"]: f for f in r["agreement"]}
    topic = by["primary_topic: percent agreement"]
    assert [b["value"] for b in topic["blocks"]] == [1.0, 1.0, 0.0]
    assert [b["works"] for b in topic["blocks"]] == [9, 10, 10]
    assert topic["range"] == 1.0 and topic["p_holm"] < 0.05
    assert by["empirical: percent agreement"]["p"] == 1.0
    habits = {f["figure"]: f for f in r["coders"]["coder_2"]}
    other = habits["share of primary_topic = other"]
    assert [b["count"] for b in other["blocks"]] == [0, 0, 10] and other["p_holm"] < 0.05
    assert [b["count"] for b in habits["cannot_code"]["blocks"]] == [1, 0, 0]
    flags = {f["figure"]: f for f in r["coders"]["coder_1"]}["mean method flags present"]
    assert flags["blocks"][0]["low"] is not None
    assert "move across the blocks by more than the noise" in r["verdict"]
    assert "primary_topic: percent agreement" in r["verdict"]
    assert not re.search(r"\bW\d+\b", json.dumps(r))
    printed = "\n".join(summary_lines(r))
    assert "order check: 3 blocks" in printed and "W1" not in printed


def test_the_order_check_on_identical_sheets_finds_nothing(monkeypatch):
    monkeypatch.chdir(ROOT)
    cb = load(DEFAULT_CODEBOOK)
    one, two = _sheets(coding_columns(cb))
    r = order_check(one, two, cb, blocks=3, resamples=50, permutations=100, seed=4)
    assert r["verdict"].startswith("No figure moves across the blocks")
    assert all(f["p"] == 1.0 for f in r["agreement"] if f.get("p") is not None)


def test_the_order_check_needs_the_same_order(monkeypatch):
    monkeypatch.chdir(ROOT)
    cb = load(DEFAULT_CODEBOOK)
    one, two = _sheets(coding_columns(cb))
    r = order_check(one, list(reversed(two)), cb)
    assert "same order" in r["skipped"]
    assert summary_lines(r) == [f"  order check skipped: {r['skipped']}"]
    assert "fewer works" in order_check(one[:2], two[:2], cb)["skipped"]
