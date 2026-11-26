"""The tags of the release (commatlas.release): the merged flag, the list of tags released and
the main variables by category. Every work and code here is invented; no network."""

import csv
import json
import re

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from commatlas import release
from commatlas.cli import main
from commatlas.codebook import DEFAULT_CODEBOOK, coding_columns, load
from test_agreement import _coded, _write
from test_codebook import ROOT
from test_coding import kit, sheet

COMP, ARCH = release.MERGED_FROM


@pytest.fixture
def codebook(monkeypatch):
    monkeypatch.chdir(ROOT)
    return load(DEFAULT_CODEBOOK)


def test_the_merged_flag_is_present_when_either_flag_is():
    v = release.merged_value
    assert v("present", "absent") == v("absent", "present") == v("present", "present") == "present"
    assert v("present", None) == v(None, "present") == "present"
    assert v("absent", "absent") == "absent"
    assert v("absent", None) is None and v(None, None) is None
    codes = {("A", COMP): "absent", ("A", ARCH): "present", ("B", COMP): "absent"}
    assert release.merged_codes(codes) == {
        ("A", release.MERGED): "present",
        ("B", release.MERGED): None,  # one flag absent, the other missing
    }


def test_the_merged_gold_cell_is_rebuilt_from_each_coders_own_codes(codebook):
    variables = coding_columns(codebook)
    ids = [f"W{i}" for i in range(1, 6)]
    one = [
        # W1: coder_1 marks computational, coder_2 archival: the merged values agree.
        {"id": ids[0], **_coded(variables, **{COMP: "present"})},
        # W2: only coder_1 marks either: the merged values differ, so no gold cell.
        {"id": ids[1], **_coded(variables, **{COMP: "present"})},
        # W3: neither coder marks either: absent.
        {"id": ids[2], **_coded(variables)},
        # W4: both mark both.
        {"id": ids[3], **_coded(variables, **{COMP: "present", ARCH: "present"})},
        # W5: coder_2 leaves the work blank: it is not a work both coded.
        {"id": ids[4], **_coded(variables)},
    ]
    blank = {v: ("absent" if v.startswith("method_") else "") for v in variables}
    two = [
        {"id": ids[0], **_coded(variables, **{ARCH: "present"})},
        {"id": ids[1], **_coded(variables)},
        {"id": ids[2], **_coded(variables)},
        {"id": ids[3], **_coded(variables, **{COMP: "present", ARCH: "present"})},
        {"id": ids[4], **blank},
    ]
    rows, counts = release.merged_gold(one, two, codebook)
    value = {r["unit"]: r["value"] for r in rows}
    assert value == {"W1": "present", "W2": "", "W3": "absent", "W4": "present"}
    assert {r["coder"] for r in rows} == {"gold"} and {r["variable"] for r in rows} == {
        release.MERGED
    }
    assert counts == {
        "works": 4,
        "agreed": 3,
        "differ": 1,
        "agreed_present": 2,
        "agreed_absent": 1,
        "each_coders_present": [3, 2],
    }


def _flag_run(n, merged_present, model_wrong=0):
    """Invented reference cells of the merged flag and a run of the two flags: the model marks
    the reference's positives (on one flag or the other), except the first ``model_wrong``
    works, where it says the opposite."""
    works = [f"W{i}" for i in range(n)]
    ref = {
        (w, release.MERGED): "present" if i < merged_present else "absent"
        for i, w in enumerate(works)
    }
    run = {}
    for i, w in enumerate(works):
        present = i < merged_present
        if i < model_wrong:
            present = not present
        flag = COMP if i % 2 else ARCH
        run[(w, COMP)] = "present" if present and flag == COMP else "absent"
        run[(w, ARCH)] = "present" if present and flag == ARCH else "absent"
    return ref, run


def test_the_merged_flag_is_released_only_if_its_alpha_meets_the_bar():
    ref, run = _flag_run(60, 15)
    result = release.score_merged(ref, run, seed=1, resamples=200)
    assert result["works"] == 60 and result["score"]["present_by_side"] == [15, 15]
    assert result["score"]["alpha"] == pytest.approx(1.0)
    assert result["released"] and result["decision"].startswith("released: method_existing_data")
    # Wrong on 10 of 60 works: alpha under 0.70, so both flags are dropped.
    ref, run = _flag_run(60, 15, model_wrong=10)
    result = release.score_merged(ref, run, seed=1, resamples=200)
    assert result["score"]["alpha"] < 0.70 and result["score"]["verdict"] == "fails"
    assert not result["released"]
    assert result["decision"] == (
        "dropped: both method_computational and method_secondary_archival (fails)"
    )


def _t(tag, alpha, low=None, present=None):
    """An invented row of the gold scoring."""
    counts = {}
    if present is not None:
        counts = {
            "reference": {"present": present[0], "absent": 100 - present[0]},
            "model": {"present": present[1], "absent": 100 - present[1]},
        }
    return {
        "tag": tag,
        "works": 100,
        "percent": 90.0,
        "alpha": alpha,
        "alpha_low": low if low is not None else alpha,
        "alpha_high": alpha,
        "kappa": alpha,
        "counts": counts,
    }


def test_the_list_of_tags_released():
    scored = {
        "variables": [
            _t("primary_topic", 0.77, 0.72),
            _t("secondary_topic_1", 0.54),
            _t("primary_method", 0.79, 0.73),
            _t("method_survey", 0.95, 0.89, (43, 47)),
            _t(COMP, 0.69, 0.38, (12, 8)),
            _t(ARCH, 0.67, 0.50, (29, 31)),
            _t("method_case_study", 0.66, 0.50, (31, 32)),
            _t("method_meta_analysis_review", 0.83, 0.49, (7, 5)),
            _t("method_other", 0.29, -0.02, (2, 11)),
        ],
        "topics": [
            _t("topic_health", 0.95, 0.87, (29, 32)),
            _t("topic_global", 0.62, 0.45, (25, 30)),
            _t("topic_other", -0.01, -0.02, (0, 9)),
        ],
    }
    merged = {"released": True, "score": {**_t(release.MERGED, 0.78, 0.66), "verdict": "x"}}
    merged["score"]["present_by_side"] = [38, 36]
    rows = {r["tag"]: r for r in release.release_tags(scored, merged)}
    assert rows["primary_topic"]["released"] and "every category" in rows["primary_topic"]["reason"]
    assert not rows["secondary_topic_1"]["released"]
    assert rows["secondary_topic_1"]["kind"] == "diagnostic"
    assert rows["method_survey"]["released"]
    assert rows["method_meta_analysis_review"]["released"]
    assert rows["method_meta_analysis_review"]["verdict_by_the_plan"] == (
        "passes, interval below 0.70"
    )
    for tag in (COMP, ARCH):
        assert not rows[tag]["released"] and "merged into" in rows[tag]["reason"]
    assert not rows["method_case_study"]["released"]
    assert rows["method_case_study"]["reason"] == release.FAILS
    # The plan's rule of few positives, per side: not validated, whatever its alpha.
    for tag in ("method_other", "topic_other"):
        assert rows[tag]["verdict_by_the_plan"].startswith("not validated")
        assert not rows[tag]["released"] and rows[tag]["reason"] == release.NOT_VALIDATED
    assert rows["topic_health"]["released"] and not rows["topic_global"]["released"]
    assert rows[release.MERGED]["released"]
    assert rows[release.MERGED]["present_gold_model"] == [38, 36]
    # When the merge fails, both flags are dropped with the merged flag.
    rows = {r["tag"]: r for r in release.release_tags(scored, {**merged, "released": False})}
    assert not rows[release.MERGED]["released"]
    assert "both dropped" in rows[COMP]["reason"]


def test_the_main_variables_by_category():
    cats = ["health", "political", "journalism"]
    ref, run = {}, {}
    for i in range(30):
        w = f"W{i}"
        ref[(w, "primary_topic")] = cats[i % 3]
        run[(w, "primary_topic")] = cats[i % 3] if i not in (0, 1, 2) else "journalism"
    ref[("W29", "primary_topic")] = None  # the coders differed: left out
    run[("W28", "primary_topic")] = None  # the model gave no code: left out
    d = release.by_category(ref, run, "primary_topic", cats, seed=1, resamples=100)
    assert d["works"] == 28 and d["agree"] == 26
    by = {c["category"]: c for c in d["categories"]}
    assert (by["health"]["reference"], by["health"]["model"], by["health"]["both"]) == (10, 9, 9)
    assert by["journalism"]["model"] == 11 and by["journalism"]["both"] == 9
    assert by["health"]["one_vs_rest_alpha"] is not None
    assert d["confusions"] == {"health": {"journalism": 1}, "political": {"journalism": 1}}


def _fake_run(folder, codes):
    """A run folder holding only what scoring reads: a manifest and one part of codes."""
    (folder / "parts").mkdir(parents=True)
    (folder / "manifest.json").write_text(
        json.dumps({"run_id": folder.name, "model": "invented-model"}), encoding="utf-8"
    )
    rows = [{"id": w, "variable": v, "code": c} for (w, v), c in codes.items()]
    pq.write_table(pa.Table.from_pylist(rows), folder / "parts" / "part-00001.parquet")
    return folder


def test_cli_release_merged_tags_and_by_category(tmp_path, monkeypatch, capsys):
    data = kit(tmp_path, monkeypatch)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    master = sheet(data / "interim" / "coding" / "gold_v0.csv")
    one = [dict(r, **_coded(variables), coder="AB") for r in master]
    two = [dict(r, **_coded(variables), coder="CD") for r in master]
    one[0].update({COMP: "present"})
    two[0].update({ARCH: "present"})
    one[1].update({COMP: "present"})  # coder_2 marks neither: no gold cell
    a, b = tmp_path / "gold_v0_AB.csv", tmp_path / "gold_v0_CD.csv"
    _write(a, one)
    _write(b, two)
    ids = [r["id"] for r in master]
    codes = {}
    for i, w in enumerate(ids):
        codes[(w, COMP)] = "present" if i == 0 else "absent"
        codes[(w, ARCH)] = "absent"
        codes[(w, "primary_topic")] = "health"
        codes[(w, "primary_method")] = "survey"
    run = _fake_run(tmp_path / "gold-run", codes)
    out = tmp_path / "merged.json"
    args = ["--data-dir", str(data), "release", "merged", "--coder-1", str(a), "--coder-2"]
    args += [str(b), "--run", str(run), "--resamples", "50", "--json", str(out)]
    assert main(args) == 0
    printed = capsys.readouterr().out
    assert "agreed cells 5 (1 present), differ 1" in printed
    assert "the decision by the rule: dropped" in printed  # 1 positive a side: not validated
    target = data / "interim" / "gold" / "gold_v0_agreed_method_existing_data.csv"
    with target.open(newline="", encoding="utf-8") as handle:
        cells = list(csv.DictReader(handle))
    assert len(cells) == 6 and sum(1 for c in cells if c["value"] == "present") == 1
    record = json.loads(out.read_text(encoding="utf-8"))
    assert record["gold"]["agreed"] == 5 and record["released"] is False
    assert record["rule"] == release.RULE
    assert not re.search(r"\bW\d+\b", json.dumps(record))
    assert "AB" not in json.dumps(record).replace("ABSENT", "")
    # The gold cells are never written again without --force.
    assert main(args) == 2 and "pass --force" in capsys.readouterr().err

    scores = tmp_path / "scores.json"
    scored = {
        "variables": [_t("primary_topic", 0.77, 0.72), _t(COMP, 0.69, 0.38, (12, 8))],
        "topics": [_t("topic_health", 0.95, 0.87, (29, 32))],
    }
    scores.write_text(json.dumps({"runs": {"gold-run": {"score": scored}}}), encoding="utf-8")
    listed = tmp_path / "tags.json"
    assert (
        main(
            [
                "release",
                "tags",
                "--scores",
                str(scores),
                "--merged",
                str(out),
                "--json",
                str(listed),
            ]
        )
        == 0
    )
    record = json.loads(listed.read_text(encoding="utf-8"))
    assert record["released"] == ["primary_topic", "topic_health"]
    assert record["dropped"] == [COMP, release.MERGED]
    capsys.readouterr()

    reference = tmp_path / "gold.csv"
    with reference.open("w", newline="", encoding="utf-8") as handle:
        w = csv.DictWriter(handle, ["unit", "coder", "variable", "value"])
        w.writeheader()
        for unit in ids:
            for v in ("primary_topic", "primary_method"):
                w.writerow({"unit": unit, "coder": "gold", "variable": v, "value": codes[unit, v]})
    diag = tmp_path / "by_category.json"
    assert (
        main(
            [
                "release",
                "by-category",
                "--reference",
                str(reference),
                "--run",
                str(run),
                "--resamples",
                "50",
                "--json",
                str(diag),
            ]
        )
        == 0
    )
    record = json.loads(diag.read_text(encoding="utf-8"))
    assert record["variables"]["primary_topic"]["agree"] == len(ids)
    assert "primary_topic: 6 of 6 works agree" in capsys.readouterr().out
