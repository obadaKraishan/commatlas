"""Scoring model tags (commatlas.score). Every work and code here is invented, and the runs are
made with reliacode's FakeBackend: no network."""

import csv
import json
import re

import pytest
import reliacode

from commatlas import score, tagging
from commatlas.cli import main
from commatlas.codebook import DEFAULT_CODEBOOK, label, load
from test_codebook import ROOT

WORKS = [f"W{i}" for i in range(1, 9)]


@pytest.fixture
def codebook(monkeypatch):
    monkeypatch.chdir(ROOT)
    return load(DEFAULT_CODEBOOK)


def _base(w):
    """An invented reference coding of one work."""
    flags = {
        v.name: "absent"
        for v in load(ROOT / DEFAULT_CODEBOOK).variables
        if v.name.startswith("method_")
    }
    n = int(w[1:])
    topic = "health" if n % 2 else "political"
    method = "survey" if n % 3 else "experiment"
    flags[f"method_{method}"] = "present"
    return {
        "primary_topic": topic,
        "secondary_topic_1": "journalism" if n < 5 else "none",
        "secondary_topic_2": "none",
        "empirical": "empirical",
        "primary_method": method,
        **flags,
    }


def _make_run(tmp_path, codebook, name, change=None):
    """A tagging run over the invented works whose answers are the reference codes, except
    where ``change`` gives another code for (work, variable)."""
    change = change or {}
    units = [(w, f"Abstract: invented text {w} " + " ".join([w] * int(w[1:]))) for w in WORKS]

    def answer(messages):
        variable = re.search(r"^Variable: (\w+)", messages[0]["content"], re.M).group(1)
        work = re.search(r"invented text (W\d+)", messages[1]["content"]).group(1)
        return json.dumps({"code": change.get((work, variable), _base(work)[variable])})

    settings = tagging.Settings(
        run_id=name, model="fake", model_license="apache-2.0", base_url="http://x/v1"
    )
    manifest = tagging.manifest_for(
        codebook, settings, tagging.selection_record("ids:test", WORKS), label(codebook)
    )
    run_dir = tmp_path / name
    manifest = tagging.open_run(run_dir, manifest)
    ledger = tagging.LockedLedger(run_dir / tagging.LEDGER, budget=reliacode.Budget(call_limit=999))
    backend = reliacode.FakeBackend(answer, model="fake", tokens=(80, 6))
    tagging.tag(codebook, units, run_dir, manifest, backend=backend, ledger=ledger)
    return run_dir


def _reference(codebook):
    from commatlas.agreement import topic_set

    ref = {(w, v): c for w in WORKS for v, c in _base(w).items()}
    ref[("W8", "primary_method")] = None  # the coders differed here: left out
    topics = {}
    for w in WORKS:
        found = topic_set(_base(w))
        for t in codebook.variables[0].codes:
            topics[(w, f"topic_{t}")] = "present" if t in found else "absent"
    return ref, topics


def test_a_run_is_scored_tag_by_tag_with_reliacodes_figures(tmp_path, codebook):
    changed = {("W1", "primary_topic"): "education", ("W2", "empirical"): "not_empirical"}
    run = score.run_codes(_make_run(tmp_path, codebook, "r1", changed))
    reference, topics = _reference(codebook)
    result = score.score(codebook, reference, topics, run, resamples=200, seed=5)
    by = {r["tag"]: r for r in result["variables"]}
    assert result["works"] == 8
    assert by["primary_topic"]["works"] == 8 and by["primary_topic"]["percent"] == 87.5
    assert by["primary_method"]["works"] == 7  # W8's reference cell is left out
    # The same figure as reliacode's, computed directly.
    rows = [
        {
            "unit": w,
            "coder": c,
            "variable": "primary_topic",
            "value": codes.get((w, "primary_topic")),
        }
        for w in WORKS
        for c, codes in (("reference", reference), ("model", run))
    ]
    direct = reliacode.variable_reliability(
        codebook, reliacode.read_codes(codebook, rows), "primary_topic", resamples=200, seed=5
    )
    assert by["primary_topic"]["alpha"] == direct.alpha.value
    assert by["primary_topic"]["alpha_low"] == direct.alpha.interval.low
    # A flag present on fewer than 5 works is not validated; secondary topics are diagnostic.
    assert by["method_case_study"]["verdict"].startswith("not validated")
    assert by["method_case_study"]["alpha"] is None
    assert by["secondary_topic_1"]["verdict"] == "diagnostic"
    assert by["method_survey"]["verdict"] in ("passes", "passes, interval below 0.70")
    tops = {r["tag"]: r for r in result["topics"]}
    assert tops["topic_health"]["percent"] < 100 and tops["topic_political"]["works"] == 8
    assert sum(result["verdicts"].values()) == len(result["variables"]) + 24


def test_a_missing_code_is_counted_and_its_topics_are_missing(tmp_path, codebook):
    run_dir = _make_run(tmp_path, codebook, "r2")
    run = score.run_codes(run_dir)
    run[("W3", "secondary_topic_1")] = None
    reference, topics = _reference(codebook)
    result = score.score(codebook, reference, topics, run, resamples=50)
    by = {r["tag"]: r for r in result["variables"]}
    assert by["secondary_topic_1"]["missing"] == 1 and by["secondary_topic_1"]["works"] == 7
    marks = score.topic_marks(run, ["health"])
    assert marks[("W3", "topic_health")] is None and marks[("W1", "topic_health")] == "present"


def test_pairs_runs_and_rules(tmp_path, codebook):
    a = score.run_codes(_make_run(tmp_path, codebook, "a", {("W1", "primary_topic"): "education"}))
    b = score.run_codes(_make_run(tmp_path, codebook, "b", {("W2", "primary_topic"): "education"}))
    reference, _ = _reference(codebook)
    paired = score.paired(reference, a, b, ["primary_topic", "empirical"])
    assert paired["primary_topic"] == {"first_only": 1, "second_only": 1}
    assert paired["empirical"] == {"first_only": 0, "second_only": 0}
    between = {r["tag"]: r for r in score.between_runs(codebook, a, b, resamples=50)}
    assert between["primary_topic"]["percent"] == 75.0 and between["empirical"]["percent"] == 100
    broken = score.run_codes(
        _make_run(tmp_path, codebook, "c", {("W1", "primary_method"): "theoretical"})
    )
    breaks = score.rule_breaks(broken)
    assert breaks["works_with_a_break"] == 1
    assert breaks["by_rule"] == {"theoretical, but empirical": 1}


def test_cli_score_writes_codes_and_counts_only(tmp_path, monkeypatch, capsys, codebook):
    a = _make_run(tmp_path, codebook, "pilot-a", {("W1", "primary_topic"): "education"})
    b = _make_run(tmp_path, codebook, "pilot-b")
    reference, topics = _reference(codebook)
    for name, codes in (("ref.csv", reference), ("ref_topics.csv", topics)):
        with (tmp_path / name).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=["unit", "coder", "variable", "value"])
            writer.writeheader()
            for (w, v), c in codes.items():
                writer.writerow({"unit": w, "coder": "gold", "variable": v, "value": c or ""})
    out = tmp_path / "scores.json"
    args = ["--data-dir", str(tmp_path / "data"), "score", str(a), str(b)]
    args += ["--reference", str(tmp_path / "ref.csv")]
    args += ["--reference-topics", str(tmp_path / "ref_topics.csv"), "--json", str(out)]
    assert main([*args, "--resamples", "50"]) == 0
    printed = capsys.readouterr().out
    assert "pilot-a | pilot-b: cells only the first matches 0, only the second 1" in printed
    text = out.read_text(encoding="utf-8")
    assert not re.search(r"\bW\d\b", text) and not re.search(r"\bW\d\b", printed)
    record = json.loads(text)
    assert record["runs"]["pilot-b"]["record"]["calls"] == 8 * 16
    assert record["runs"]["pilot-b"]["record"]["input_tokens"] == 80 * 8 * 16
    assert main(["--data-dir", str(tmp_path), "score", str(a)]) == 2
