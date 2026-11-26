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


def _make_unit_run(tmp_path, codebook, name, change=None, breaking=()):
    """A one-call-per-work run whose answers are the reference codes, except ``change``; for
    the works in ``breaking``, every answer repeats the primary topic as the first secondary
    topic (rule 1), so both asks break it."""
    change = change or {}
    units = [(w, f"Abstract: invented text {w}") for w in WORKS]

    def answer(messages):
        work = re.search(r"invented text (W\d+)", messages[1]["content"]).group(1)
        codes = {**_base(work), **{v: c for (w, v), c in change.items() if w == work}}
        if work in breaking:
            codes["secondary_topic_1"] = codes["primary_topic"]
        return json.dumps(codes)

    settings = tagging.Settings(
        run_id=name,
        model="fake",
        model_license="apache-2.0",
        base_url="http://x/v1",
        recipe="per_unit",
        temperature=None,
        seed=3,
        max_tokens=4000,
    )
    manifest = tagging.manifest_for(
        codebook, settings, tagging.selection_record("ids:test", WORKS), label(codebook)
    )
    run_dir = tmp_path / name
    manifest = tagging.open_run(run_dir, manifest)
    ledger = tagging.LockedLedger(run_dir / tagging.LEDGER, budget=reliacode.Budget(call_limit=99))
    backend = reliacode.FakeBackend(answer, model="fake", tokens=(900, 30))
    tagging.tag(codebook, units, run_dir, manifest, backend=backend, ledger=ledger)
    return run_dir


def test_missing_codes_by_reason_and_the_works_breaking_a_rule(tmp_path, codebook):
    run_dir = _make_unit_run(tmp_path, codebook, "u1", breaking=("W2", "W5"))
    missing, works = score.run_missing(run_dir)
    assert missing["missing_codes_by_kind"] == {"rule 1": 4}  # primary and secondary, 2 works
    assert missing["works_missing_by_rule"] == {"rule 1": 2} and works == {"W2", "W5"}
    assert "W2" not in json.dumps(missing)
    codes = score.run_codes(run_dir)
    assert score.breaking_works(codes, works) == 2
    # The final codes of a run without the rules can break one too; both are counted.
    codes[("W7", "primary_method")] = "theoretical"
    assert score.breaking_works(codes, works) == 3
    assert score.reason_kinds("refused: the prompt needs 9 tokens") == ["refused for the context"]
    assert score.reason_kinds("The answer is not a JSON object.") == ["not a JSON object"]
    assert score.reason_kinds("something new") == ["other"]
    record = score.run_record(run_dir)
    assert record["recipe"] == "per_unit" and record["works"] == 8 and record["calls"] == 10
    assert record["second_asks"] == 2 and record["cut_off_by_the_limit"] == 0
    assert record["input_tokens_per_work"] == round(10 * 900 / 8, 1)
    assert record["reasoning_tokens"] is None and record["unit_prompt"]["version"] == 1
    # The settings as the answers record them: the fake backend sends no seed and no limit.
    applied = record["applied_settings"]
    assert applied == [
        {
            "temperature": None,
            "seed": None,
            "max_tokens": None,
            "structured_output": True,
            "extra_body": {},
            "calls": 10,
        }
    ]


def test_the_rule_for_the_choice(codebook):
    reference = {(w, v): _base(w)[v] for w in WORKS for v in score.MAIN}
    good = dict(reference)
    two_off = {**good, ("W1", "primary_topic"): "other", ("W2", "primary_topic"): "other"}
    three_off = {**two_off, ("W3", "primary_topic"): "other"}
    # Two works fewer on a main variable, no more breaks, and runs that agree: the challenger.
    result = score.choice_rule(reference, (good, good), (two_off, two_off), (1, 1), (1, 1))
    assert result["verdict"] == "challenger"
    first = result["1_agreement_with_the_reference"]["primary_topic"]
    assert first["champion_mean"] == 8 and first["challenger_mean"] == 6 and first["holds"]
    # Three works fewer: the champion.
    result = score.choice_rule(reference, (good, good), (three_off, two_off), (1, 1), (1, 1))
    assert result["verdict"] == "champion"  # a mean of (5 + 6) / 2 = 5.5, under 8 - 2
    result = score.choice_rule(reference, (good, good), (three_off, three_off), (1, 1), (1, 1))
    assert result["verdict"] == "champion"
    # More works breaking a rule: the champion.
    result = score.choice_rule(reference, (good, good), (good, good), (1, 2), (2, 2))
    assert not result["2_works_breaking_a_rule"]["holds"] and result["verdict"] == "champion"
    # Runs that agree on fewer than 90% of the works (a missing code is a disagreement).
    one_missing = {**good, ("W4", "primary_method"): None}
    result = score.choice_rule(reference, (good, good), (good, one_missing), (0, 0), (0, 0))
    third = result["3_runs_agree_with_each_other"]["primary_method"]
    assert third["challenger_same"] == 7 and third["share"] == 0.875 and not third["holds"]
    assert result["verdict"] == "champion"


def test_cli_score_applies_the_rule_with_two_runs_each(tmp_path, capsys, codebook):
    runs = [
        _make_unit_run(tmp_path, codebook, "champ-a"),
        _make_unit_run(tmp_path, codebook, "champ-b"),
        _make_unit_run(tmp_path, codebook, "chall-a", breaking=("W3",)),
        _make_unit_run(tmp_path, codebook, "chall-b"),
    ]
    reference, topics = _reference(codebook)
    for name, codes in (("ref.csv", reference), ("ref_topics.csv", topics)):
        with (tmp_path / name).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=["unit", "coder", "variable", "value"])
            writer.writeheader()
            for (w, v), c in codes.items():
                writer.writerow({"unit": w, "coder": "gold", "variable": v, "value": c or ""})
    out = tmp_path / "scores.json"
    args = ["--data-dir", str(tmp_path / "data"), "score", *map(str, runs)]
    args += ["--reference", str(tmp_path / "ref.csv"), "--resamples", "50"]
    args += ["--reference-topics", str(tmp_path / "ref_topics.csv"), "--json", str(out)]
    rule = ["--champion", str(runs[0]), str(runs[1]), "--challenger", str(runs[2]), str(runs[3])]
    assert main([*args, *rule]) == 0
    printed = capsys.readouterr().out
    record = json.loads(out.read_text(encoding="utf-8"))
    # chall-a breaks rule 1 on W3 twice, so its primary topic is missing there.
    assert record["runs"]["chall-a"]["works_breaking_a_rule"] == 1
    assert record["choice"]["verdict"] == "champion" and "the rule for the choice" in printed
    second = record["choice"]["2_works_breaking_a_rule"]
    assert second["challenger_works_breaking"] == [1, 0] and not second["holds"]
    for text in (printed, out.read_text(encoding="utf-8")):
        assert not re.search(r"\bW\d\b", text) and "invented" not in text
    assert main([*args, "--champion", str(runs[0]), str(runs[1])]) == 2
    assert main([*args, *rule[:3], "--challenger", "nowhere", str(runs[3])]) == 2


def _flag_codes(n_works, reference_present, model_present):
    """Invented codes of one flag: the reference marks the first works present, the model the
    last ones, so the two sides' counts are set apart."""
    works = [f"W{i}" for i in range(1, n_works + 1)]
    ref = {
        (w, "method_other"): "present" if i < reference_present else "absent"
        for i, w in enumerate(works)
    }
    run = {
        (w, "method_other"): "present" if i >= n_works - model_present else "absent"
        for i, w in enumerate(works)
    }
    return set(works), ref, run


def test_the_rule_of_few_positives_counts_each_side_apart():
    """The plan's text: a flag marked present on fewer than 5 works by either side, the
    reference or the model, is not validated, even when the other side marks it often."""
    from commatlas.agreement import indicator_codebook

    cb = indicator_codebook("t", ["method_other"])
    works, ref, run = _flag_codes(40, 2, 11)
    (row,) = score._figures(
        cb, ref, run, ["method_other"], works, ("reference", "model"),
        seed=1, resamples=50, flags={"method_other"},
    )  # fmt: skip
    assert row["present_by_side"] == [2, 11]
    assert row["either_present"] == 13  # 13 works marked by one side or the other
    assert row["alpha"] is None and row["alpha_low"] is None and row["kappa"] is None
    assert row["verdict"].startswith("not validated")
    # 5 a side is enough for an alpha (and here a failing one: the sides never agree).
    works, ref, run = _flag_codes(40, 5, 5)
    (row,) = score._figures(
        cb, ref, run, ["method_other"], works, ("reference", "model"),
        seed=1, resamples=50, flags={"method_other"},
    )  # fmt: skip
    assert row["present_by_side"] == [5, 5] and row["alpha"] is not None
    assert row["verdict"] == "fails"
    # A missing cell is left out of both sides' counts.
    ref[("W1", "method_other")] = None
    (row,) = score._figures(
        cb, ref, run, ["method_other"], works, ("reference", "model"),
        seed=1, resamples=50, flags={"method_other"},
    )  # fmt: skip
    assert row["present_by_side"] == [4, 5] and row["verdict"].startswith("not validated")
    assert score.verdict("method_other", 0.9, 0.8, 4).startswith("not validated")
    assert score.verdict("method_other", 0.9, 0.8, 5) == "passes"
    assert score.verdict("primary_topic", 0.75, 0.65, None) == "passes, interval below 0.70"
