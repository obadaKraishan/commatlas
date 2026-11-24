"""Agreement between two coders (commatlas.agreement). Every code here is synthetic."""

import csv
import json
import re

import pytest
import reliacode

from commatlas.agreement import (
    alpha_nominal,
    bootstrap,
    codes_rows,
    compare,
    indicator_codebook,
    quantile,
    reliability,
    resample_indices,
    topic_agreement,
    topic_codebook,
    variable_agreement,
    write_differences,
)
from commatlas.cli import main
from commatlas.codebook import DEFAULT_CODEBOOK, coding_columns, label, load
from test_codebook import ROOT
from test_coding import kit, sheet


def test_perfect_agreement_gives_one():
    assert alpha_nominal([("a", "a"), ("b", "b"), ("a", "a"), ("c", "c")]) == 1.0


def test_a_small_table_worked_out_by_hand():
    # Four works, two coders: (a, a), (a, a), (b, b), (a, b).
    # Pairable values: n = 8; a appears 5 times, b 3 times.
    # Coincidences within units (each ordered pair of values, weight 1 / (m - 1) = 1):
    #   o_aa = 2 + 2 = 4, o_bb = 2, o_ab = o_ba = 1, so sum(o_cc) = 6.
    # alpha = ((n - 1) * sum(o_cc) - sum(n_c * (n_c - 1))) / (n * (n - 1) - sum(n_c * (n_c - 1)))
    #       = (7 * 6 - (5 * 4 + 3 * 2)) / (8 * 7 - 26) = (42 - 26) / 30 = 8 / 15.
    units = [("a", "a"), ("a", "a"), ("b", "b"), ("a", "b")]
    assert alpha_nominal(units) == pytest.approx(8 / 15)


def test_krippendorffs_published_example_with_missing_values():
    # Krippendorff (2011), "Computing Krippendorff's alpha-reliability": four coders, twelve
    # units, missing values; nominal alpha 0.743. The last unit has one value and is left out.
    n = None
    data = [
        (1, 1, n, 1),
        (2, 2, 3, 2),
        (3, 3, 3, 3),
        (3, 3, 3, 3),
        (2, 2, 2, 2),
        (1, 2, 3, 4),
        (4, 4, 4, 4),
        (1, 1, 2, 1),
        (2, 2, 2, 2),
        (n, 5, 5, 5),
        (n, n, 1, 1),
        (n, 3, n, n),
    ]
    units = [tuple(None if v is None else str(v) for v in u) for u in data]
    assert round(alpha_nominal(units), 3) == 0.743


def test_a_constant_column_is_not_defined():
    assert alpha_nominal([("absent", "absent")] * 5) is None
    assert alpha_nominal([]) is None and alpha_nominal([("a", None)]) is None
    units = [("present", "present")] * 4
    figures = _figures("empirical", units, resamples=50, seed=1)
    r = variable_agreement("empirical", units, figures)
    assert r.alpha is None and r.kappa is None and r.percent == 1.0 and "not defined" in r.note


def test_a_missing_cell_leaves_its_work_out():
    units = [("a", "a"), ("a", "a"), ("b", "b"), ("a", "b")]
    assert alpha_nominal([*units, ("b", None), (None, "")]) == alpha_nominal(units)


def test_the_bootstrap_is_the_same_on_every_run_with_the_same_seed():
    units = [("a", "a"), ("a", "b"), ("b", "b"), ("c", "c"), ("a", "a"), ("c", "b")] * 3

    def run(seed):
        idx = resample_indices(len(units), 300, seed)
        return bootstrap(lambda i: alpha_nominal([units[k] for k in i]), idx)

    first = run(7)
    assert first == run(7) and first != run(8)
    low, high, defined = first
    assert low < alpha_nominal(units) < high and defined == 300
    assert quantile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.5


def _figures(name, units, *, resamples=20, seed=1):
    """reliacode's figures for one present/absent variable."""
    ids = [f"W{i}" for i in range(len(units))]
    return reliability(
        indicator_codebook("test", [name]), {name: units}, ids, resamples=resamples, seed=seed
    )[name]


def test_a_rare_flag_gets_its_counts_and_no_alpha():
    units = [("present", "present"), ("present", "absent")] + [("absent", "absent")] * 4
    figures = _figures("method_survey", units)
    assert figures.alpha.value is not None  # reliacode gives one; the rule withholds it
    r = variable_agreement("method_survey", units, figures, flag=True)
    assert (r.coder_1_present, r.coder_2_present, r.both_present, r.either_present) == (2, 1, 1, 2)
    assert r.alpha is None and r.kappa is None and r.low is None
    assert "fewer than 5" in r.note and r.rows == 6 and r.agree == 5


def _coded(variables, **codes):
    row = {v: "absent" for v in variables if v.startswith("method_")}
    row.update(
        primary_topic="health",
        secondary_topic_1="none",
        secondary_topic_2="none",
        empirical="empirical",
        primary_method="survey",
        method_survey="present",
    )
    row.update(codes)
    return row


def _sheets(variables, ids):
    blank = {v: ("absent" if v.startswith("method_") else "") for v in variables}
    one = [
        {"id": ids[0], **_coded(variables)},
        {"id": ids[1], **_coded(variables, primary_topic="political", secondary_topic_1="health")},
        {"id": ids[2], **_coded(variables)},
        {"id": ids[3], **blank, "notes": "Invented: the abstract is in Danish."},
        {"id": ids[4], **_coded(variables)},
        {"id": ids[5], **_coded(variables)},
    ]
    two = [
        {"id": ids[0], **_coded(variables)},
        {"id": ids[1], **_coded(variables, primary_topic="health", secondary_topic_1="political")},
        {
            "id": ids[2],
            **_coded(
                variables,
                primary_method="interviews_focus_groups",
                method_interviews_focus_groups="present",
                method_survey="absent",
            ),
        },
        {"id": ids[3], **blank, "notes": "Invented: not English."},
        {"id": ids[4], **_coded(variables)},
        {"id": ids[5], **blank},
    ]
    return one, two


def test_the_workbook_has_a_dropdown_on_every_agreed_code_cell(tmp_path, monkeypatch):
    from openpyxl import load_workbook

    monkeypatch.chdir(ROOT)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    ids = [f"W{i}" for i in range(1, 4)]
    one = [{"id": w, **_coded(variables)} for w in ids]
    two = [{"id": w, **_coded(variables, empirical="not_empirical")} for w in ids]
    c = compare(one, two, cb, sample="pilot", codebook_label=label(cb), resamples=10)
    path = tmp_path / "d.xlsx"
    assert write_differences(path, c, {}, cb) == 3
    (dv,) = load_workbook(path)["differences"].data_validations.dataValidation
    assert str(dv.sqref) == "G2 G3 G4" and dv.errorStyle == "warning"


def test_compare_two_sheets(monkeypatch):
    monkeypatch.chdir(ROOT)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    ids = [f"W{i}" for i in range(1, 7)]
    one, two = _sheets(variables, ids)
    c = compare(one, two, cb, sample="pilot", codebook_label=label(cb), resamples=100, seed=3)
    assert c.works == 4
    assert c.left_out == [
        {"id": "W4", "reason": "coder_1: not_english; coder_2: not_english"},
        {"id": "W6", "reason": "coder_1: coded; coder_2: blank"},
    ]
    by = {r.variable: r for r in c.variables}
    assert by["primary_topic"].rows == 4 and by["primary_topic"].agree == 3
    assert by["empirical"].alpha is None  # every work empirical: not defined
    assert by["method_survey"].both_present == 3 and by["method_survey"].either_present == 4
    assert by["method_survey"].alpha is None and "fewer than 5" in by["method_survey"].note
    assert c.pairs["primary_topic"] == [{"coder_1": "political", "coder_2": "health", "works": 1}]
    assert c.pairs["primary_method"] == [
        {"coder_1": "survey", "coder_2": "interviews_focus_groups", "works": 1}
    ]
    # W2 has the same topics in another order: the sets match.
    assert c.topics["exact_match"] == 4 and c.topics["mean_jaccard"] == 1.0
    assert c.agreed_ids == ["W1", "W5"]
    assert {(d["id"], d["variable"]) for d in c.differences} == {
        ("W2", "primary_topic"),
        ("W2", "secondary_topic_1"),
        ("W3", "primary_method"),
        ("W3", "method_survey"),
        ("W3", "method_interviews_focus_groups"),
    }
    record = c.to_dict()
    assert record["differences"]["rows"] == 5 and "reliacode" in record["note"]
    assert record["settings"]["reliacode_version"] == reliacode.__version__
    assert record["sheets"][1]["not_coded"] == {"blank": 1, "not_english": 1}
    assert "Danish" not in json.dumps(record) and "Invented" not in json.dumps(record)


def test_write_differences(tmp_path, monkeypatch):
    from openpyxl import load_workbook

    monkeypatch.chdir(ROOT)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    ids = [f"W{i}" for i in range(1, 7)]
    one, two = _sheets(variables, ids)
    c = compare(one, two, cb, sample="pilot", codebook_label=label(cb), resamples=10)
    texts = {w: (f"Invented title {w}", f"Invented abstract {w}") for w in ids}
    path = tmp_path / "pilot_v1_differences.xlsx"
    assert write_differences(path, c, texts, cb) == 5
    wb = load_workbook(path)
    assert wb.sheetnames == ["read me", "differences", "agreed on everything", "codes"]
    ws = wb["differences"]
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0] == (
        "id",
        "title",
        "abstract",
        "variable",
        "coder_1",
        "coder_2",
        "agreed code",
        "why we differed",
        "what the codebook should say",
    )
    assert [r[0] for r in rows[1:]] == ["W2", "W2", "W3", "W3", "W3"]
    assert rows[1][1] == "Invented title W2" and rows[2][1] is None  # once per work
    assert all(r[6] is None and r[7] is None and r[8] is None for r in rows[1:])
    assert [r[0] for r in wb["agreed on everything"].iter_rows(values_only=True)] == [
        "id",
        "W1",
        "W5",
    ]
    readme = " ".join(r[0] or "" for r in wb["read me"].iter_rows(values_only=True))
    assert "not for scoring" in readme and "Left out: W4" in readme
    assert wb["codes"].sheet_state == "hidden"


def _write(path, rows):
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def test_cli_coding_agree(tmp_path, monkeypatch, capsys):
    data = kit(tmp_path, monkeypatch)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    master = sheet(data / "interim" / "coding" / "gold_v0.csv")
    one = [dict(r, **_coded(variables), coder="AB") for r in master]
    two = [dict(r, **_coded(variables), coder="CD") for r in master]
    two[0].update(primary_topic="political")
    a, b = tmp_path / "gold_v0_AB.csv", tmp_path / "gold_v0_CD.csv"
    _write(a, one)
    _write(b, two)
    out = tmp_path / "results" / "agree.json"
    args = ["--data-dir", str(data), "coding", "agree", str(a), str(b), "--json", str(out)]
    assert main([*args, "--resamples", "50"]) == 0
    printed = capsys.readouterr().out
    assert "sample gold: 6 works coded by both coders; 0 left out" in printed
    assert "health -> political: 1" in printed
    assert "Invented" not in printed and "AB" not in printed and "CD" not in printed
    record = json.loads(out.read_text(encoding="utf-8"))
    assert record["design"] == "samples_v0.csv" and record["works"] == 6
    text = out.read_text(encoding="utf-8")
    assert "Invented" not in text and "AB" not in text.replace("ABSENT", "")
    workbook = data / "interim" / "coding" / "gold_v0_differences.xlsx"
    assert workbook.is_file()
    assert main([*args, "--resamples", "50"]) == 2
    assert "may hold the coders' notes" in capsys.readouterr().err
    assert main([*args, "--resamples", "50", "--force"]) == 0


def test_the_version_defaults_to_the_newest_design(tmp_path, monkeypatch, capsys):
    from commatlas.cli import newest_design
    from commatlas.config import Paths

    data = kit(tmp_path, monkeypatch)
    paths = Paths(data)
    assert newest_design(paths) == "v0"
    lines = (data / "gold" / "samples_v0.csv").read_text(encoding="utf-8").splitlines()
    pilot_only = [lines[0], *(x for x in lines[1:] if ",pilot," in x)]
    (data / "gold" / "samples_v2.csv").write_text("\n".join(pilot_only) + "\n", encoding="utf-8")
    (data / "gold" / "samples_v10x.csv").write_text(lines[0] + "\n", encoding="utf-8")
    assert newest_design(paths) == "v2"
    path = data / "interim" / "coding" / "gold_v0.csv"
    assert main(["--data-dir", str(data), "coding", "check", str(path)]) == 1
    assert "is not in the design file" in capsys.readouterr().out  # checked against v2
    assert main(["--data-dir", str(data), "coding", "check", str(path), "--version", "v0"]) == 1
    assert "is not in the design file" not in capsys.readouterr().out
    assert newest_design(Paths(tmp_path / "nothing")) == "v0"


def test_the_consensus_codes_of_a_filled_workbook(tmp_path, monkeypatch, capsys):
    from openpyxl import load_workbook

    from commatlas.agreement import consensus_rows, read_consensus

    monkeypatch.chdir(ROOT)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    ids = [f"W{i}" for i in range(1, 7)]
    one, two = _sheets(variables, ids)
    c = compare(one, two, cb, sample="pilot", codebook_label=label(cb), resamples=10)
    path = tmp_path / "pilot_v1_differences.xlsx"
    write_differences(path, c, {w: ("Invented title", "Invented abstract") for w in ids}, cb)
    wb = load_workbook(path)
    ws = wb["differences"]
    agreed = ["political", "health", "survey", "present", "absent"]  # W2 x2, then W3 x3
    for row, code in zip(range(2, 7), agreed, strict=True):
        ws.cell(row=row, column=7, value=code)
        ws.cell(row=row, column=8, value="Invented: why")
        ws.cell(row=row, column=9, value="Invented: a rule")
    wb.save(path)
    rows, problems = read_consensus(path, cb)
    assert problems == [] and [r["agreed_code"] for r in rows] == agreed
    assert set(rows[0]) == {"id", "variable", "coder_1", "coder_2", "agreed_code"}
    full, missing = consensus_rows(rows, one, two, variables)
    assert missing == [] and sorted(full) == ["W2", "W3"]
    assert full["W3"]["primary_method"] == "survey" and full["W3"]["method_survey"] == "present"
    assert full["W2"]["empirical"] == "empirical"  # both coders gave it

    ws.cell(row=2, column=7).value = None  # cell(value=None) would leave it as it is
    ws.cell(row=3, column=7, value="Invented free text")
    wb.save(path)
    rows, problems = read_consensus(path, cb)
    assert problems == [
        "W2 primary_topic: no agreed code",
        "W2 secondary_topic_1: the agreed code is not one of its codes",
    ]
    _, missing = consensus_rows(rows[2:], one, two, variables)  # W2's rows left out
    assert missing == []
    full, missing = consensus_rows([{**rows[2], "id": "W2"}], one, two, variables)
    assert "W2 primary_topic: the coders differ and no code was agreed" in missing

    # The command: ids and codes only, and the rules checked on the full rows.
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    _write(a, one)
    _write(b, two)
    ws.cell(row=2, column=7, value="political")
    ws.cell(row=3, column=7, value="health")
    ws.cell(row=4, column=7, value="interviews_focus_groups")  # but method_survey stays present
    ws.cell(row=6, column=7, value="absent")  # and method_interviews_focus_groups is absent
    wb.save(path)
    out = tmp_path / "results" / "consensus.csv"
    args = ["coding", "consensus", str(path), "--sheets", str(a), str(b), "--out", str(out)]
    assert main(args) == 1
    printed = capsys.readouterr().out
    assert "W3 primary_method: is interviews_focus_groups, but method_interviews_focus_groups" in (
        printed
    )
    assert "Invented" not in printed and "Invented" not in out.read_text(encoding="utf-8")
    assert (
        out.read_text(encoding="utf-8").splitlines()[0] == "id,variable,coder_1,coder_2,agreed_code"
    )


# -- the gold-set additions: parts, weights, distributions, spread, beside, blind ---------------


def test_the_parts_of_alpha_add_up_to_alpha_nominal():
    from commatlas.agreement import alpha_from_stats, combine_stats, unit_stats

    units = [("a", "a"), ("a", "b"), ("b", "b"), ("c", "c"), ("a", None), ("c", "b")] * 4
    assert alpha_from_stats(unit_stats(u) for u in units) == alpha_nominal(units)
    three = [("a", "a", "b"), ("b", "b", "b"), ("a", "c", None), ("c", "c", "c")]
    assert alpha_from_stats(unit_stats(u) for u in three) == pytest.approx(alpha_nominal(three))
    # Combining a work's parts (for example its topic indicators) changes nothing.
    pooled = [combine_stats(unit_stats(u) for u in units[i : i + 3]) for i in (0, 3)]
    assert alpha_from_stats(pooled) == alpha_nominal(units[:6])
    assert unit_stats(("a", None)) == (0.0, {})


def test_the_weighted_share_worked_out_by_hand():
    from commatlas.agreement import weighted_share

    # Works 0, 1 and 2 count (work 3 has no pair): (1 + 2) / (1 + 3 + 2) = 0.5.
    assert weighted_share([True, False, True, None], [1, 3, 2, 5], range(4)) == 0.5
    assert weighted_share([None], [1], [0]) is None


def test_stratified_resamples_keep_every_cell_and_its_size():
    from commatlas.agreement import stratified_indices

    cells = ["a", "b", "a", "b", "b"]
    draws = stratified_indices(cells, 40, 7)
    assert draws == stratified_indices(cells, 40, 7) and draws != stratified_indices(cells, 40, 8)
    for idx in draws:
        assert sorted(cells[i] for i in idx) == ["a", "a", "b", "b", "b"]


def _gold_like(variables):
    """Synthetic sheets: W1 to W6 as in _sheets, plus W7, which differs only in the order of
    its secondary topics."""
    ids = [f"W{i}" for i in range(1, 7)]
    one, two = _sheets(variables, ids)
    order = dict(primary_topic="journalism", secondary_topic_2="political")
    one.append({"id": "W7", **_coded(variables, secondary_topic_1="health", **order)})
    two.append({"id": "W7", **_coded(variables, secondary_topic_1="political")})
    two[-1]["secondary_topic_2"] = "health"
    two[-1]["primary_topic"] = "journalism"
    return one, two


def test_weights_distributions_and_the_spread(monkeypatch):
    from commatlas.agreement import code_distributions, difference_spread, weighted_agreement

    monkeypatch.chdir(ROOT)
    cb = load(DEFAULT_CODEBOOK)
    one, two = _gold_like(coding_columns(cb))
    c = compare(one, two, cb, sample="gold", codebook_label=label(cb), resamples=20, seed=1)
    assert c.compared_ids == ["W1", "W2", "W3", "W5", "W7"]
    weight = {"W1": 1, "W2": 3, "W3": 1, "W4": 9, "W5": 5, "W6": 9, "W7": 2}
    design = [
        {"id": w, "quartile_group": "Q1" if w < "W4" else "Q2", "decade": "2010s", "weight": str(x)}
        for w, x in weight.items()
    ]
    w = weighted_agreement(one, two, c, cb, design, resamples=50, seed=2)
    by = {r["variable"]: r for r in w["variables"]}
    # primary_topic differs only on W2 (weight 3 of 12): unweighted 4 of 5, weighted 9 / 12.
    assert by["primary_topic"]["percent"] == 0.8
    assert by["primary_topic"]["weighted"] == pytest.approx(9 / 12)
    assert by["primary_topic"]["low"] <= by["primary_topic"]["weighted"] <= 1.0
    assert w["works"] == 5 and w["cells"] == 2 and w["weight_total"] == 12
    assert w["topic_sets_exact"]["weighted"] == 1.0  # W2 and W7 swap the same topics
    assert "no design weight" in weighted_agreement(one, two, c, cb, design[:2])["note"]

    dist = code_distributions(one, two, c, cb)
    topics = {r["code"]: (r["coder_1"], r["coder_2"]) for r in dist["primary_topic"]}
    assert topics["health"] == (3, 4) and topics["political"] == (1, 0)
    assert topics["journalism"] == (1, 1) and topics["methods"] == (0, 0)
    assert len(dist["primary_topic"]) == len(cb.variables[0].codes)

    s = difference_spread(one, two, c)
    # W1 and W5 agree; W7 differs on 2 cells (the order only); W2 on 2; W3 on 3.
    assert s["works_by_differing_cells"] == {"0": 2, "1": 0, "2": 2, "3_or_more": 1}
    assert s["agreed_on_everything"] == 2 and s["agreed_on_everything_topics_as_a_set"] == 3
    assert s["differing_cells"] == 7


def test_the_pilot_beside_and_the_blind_record(monkeypatch):
    from commatlas.agreement import beside, blind_record

    monkeypatch.chdir(ROOT)
    cb = load(DEFAULT_CODEBOOK)
    one, two = _gold_like(coding_columns(cb))
    c = compare(one, two, cb, sample="gold", codebook_label=label(cb), resamples=20, seed=1)
    now = {"design": "samples_v9.csv", **c.to_dict()}
    earlier = {
        "design": "samples_v8.csv",
        "sample": "pilot",
        "works": 29,
        "variables": [{"variable": "primary_topic", "rows": 29, "percent": 0.9, "alpha": 0.8}],
        "topics": {"works": 29, "exact_match": 29, "pooled_alpha": 1.0},
    }
    b = beside(earlier, now)
    first, last = b["rows"][0], b["rows"][-1]
    assert first["earlier"] == {
        "works": 29,
        "percent": 0.9,
        "alpha": 0.8,
        "low": None,
        "high": None,
    }
    assert first["now"]["works"] == 5 and first["now"]["percent"] == 0.8
    assert b["rows"][1]["earlier"] is None  # not in the earlier record
    assert last["earlier"]["percent"] == 1.0 and last["now"]["percent"] == 1.0
    assert b["earlier"]["sample"] == "pilot" and b["now"]["design"] == "samples_v9.csv"

    record = blind_record(now)
    assert record["left_out"] == {
        "works": 2,
        "by_reason": {
            "coder_1: coded; coder_2: blank": 1,
            "coder_1: not_english; coder_2: not_english": 1,
        },
    }
    assert "Blind" in record["blind"]
    assert not re.search(r"\bW\d+\b", json.dumps(record))


def test_cli_coding_agree_blind_writes_no_id_and_no_workbook(tmp_path, monkeypatch, capsys):
    data = kit(tmp_path, monkeypatch)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    master = sheet(data / "interim" / "coding" / "gold_v0.csv")
    one = [dict(r, **_coded(variables), coder="AB") for r in master]
    two = [dict(r, **_coded(variables), coder="CD") for r in master]
    two[0].update(primary_topic="political")
    blank = {v: ("absent" if v.startswith("method_") else "") for v in variables}
    two[1].update(blank, cannot_code="no_usable_abstract")
    a, b = tmp_path / "gold_v0_AB.csv", tmp_path / "gold_v0_CD.csv"
    _write(a, one)
    _write(b, two)
    pilot = tmp_path / "pilot.json"
    pilot.write_text(
        json.dumps({"sample": "pilot", "variables": [], "topics": None}), encoding="utf-8"
    )
    out = tmp_path / "results" / "agree.json"
    args = ["--data-dir", str(data), "coding", "agree", str(a), str(b), "--json", str(out)]
    extra = ["--blind", "--blocks", "2", "--beside", str(pilot), "--resamples", "30"]
    assert main([*args, *extra, "--permutations", "30", "--seed", "5"]) == 0
    printed = capsys.readouterr().out
    text = out.read_text(encoding="utf-8")
    ids = {r["id"] for r in master}
    for where in (printed, text):
        assert not ids & set(re.findall(r"\bW\d+\b", where))
        assert "Invented" not in where and "AB" not in where.replace("ABSENT", "")
    assert "left out: 1 (coder_1: coded; coder_2: no_usable_abstract)" in printed
    assert "order check: 2 blocks" in printed and "no discussion workbook is made" in printed
    record = json.loads(text)
    assert record["left_out"] == {
        "works": 1,
        "by_reason": {"coder_1: coded; coder_2: no_usable_abstract": 1},
    }
    assert record["sheets_same_ids"] and record["sheets_same_order"]
    assert {"weighted", "distributions", "spread", "beside", "order", "blind"} <= set(record)
    assert record["order"]["works_coded_by_both"] == 5
    assert not (data / "interim" / "coding" / "gold_v0_differences.xlsx").exists()


# -- reliacode's figures ---------------------------------------------------------------------------


def _random_table(rng, works, codes, missing=0.1):
    def value():
        return None if rng.random() < missing else rng.choice(codes)

    return [(value(), value()) for _ in range(works)]


def test_commatlas_alpha_equals_reliacodes_on_random_tables():
    """The pooled topic-set alpha and the order check keep commatlas's own alpha; it must stay
    equal to reliacode's."""
    import random

    rng = random.Random(20261124)
    codebook = reliacode.Codebook(
        name="t",
        variables=(
            reliacode.Variable(
                name="v",
                definition="A test variable.",
                categories=tuple(
                    reliacode.Category(code=c, definition=f"Code {c}.") for c in "abcde"
                ),
            ),
        ),
    )
    for trial in range(40):
        units = _random_table(rng, rng.randint(2, 60), list("abcde"[: rng.randint(1, 5)]))
        ids = [f"W{i:03d}" for i in range(len(units))]
        ours = alpha_nominal(units)
        theirs = reliability(codebook, {"v": units}, ids, resamples=0)["v"].alpha.value
        if ours is None or theirs is None:
            assert ours is None and theirs is None, trial
        else:
            assert abs(ours - theirs) < 1e-12, trial


def test_codes_rows_are_reliacodes_long_form():
    rows = codes_rows({"empirical": [("empirical", None)]}, ["W1"])
    assert rows == [
        {"unit": "W1", "coder": "coder_1", "variable": "empirical", "value": "empirical"},
        {"unit": "W1", "coder": "coder_2", "variable": "empirical", "value": None},
    ]


def test_compare_takes_every_figure_from_reliacode(monkeypatch):
    monkeypatch.chdir(ROOT)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    ids = [f"W{i}" for i in range(1, 7)]
    one, two = _sheets(variables, ids)
    c = compare(one, two, cb, sample="pilot", codebook_label=label(cb), resamples=200, seed=9)
    works = c.compared_ids
    rows = [{r["id"]: r for r in s} for s in (one, two)]
    long = [
        {"unit": w, "coder": f"coder_{k + 1}", "variable": v, "value": rows[k][w][v] or None}
        for w in works
        for v in variables
        for k in (0, 1)
    ]
    direct = reliacode.codebook_reliability(
        cb, reliacode.read_codes(cb, long), resamples=200, seed=9
    )
    for r in c.variables:
        d = direct.variable(r.variable)
        assert r.rows == d.alpha.units
        assert r.percent == pytest.approx(d.alpha.percent_agreement / 100, abs=1e-15)
        if r.alpha is not None:
            assert r.alpha == d.alpha.value and r.kappa == d.kappa.value
            assert (r.low, r.high) == (d.alpha.interval.low, d.alpha.interval.high)
            assert (r.kappa_low, r.kappa_high) == (d.kappa.interval.low, d.kappa.interval.high)
    primary = {r.variable: r for r in c.variables}["primary_topic"]
    assert primary.alpha is not None and primary.kappa is not None and primary.low <= primary.high


def test_the_topics_as_a_set_go_through_reliacode():
    import random

    rng = random.Random(3)
    topics = ["health", "political", "journalism"]
    sets_1 = [frozenset(rng.sample(topics, rng.randint(1, 2))) for _ in range(40)]
    sets_2 = [s if rng.random() < 0.8 else frozenset(rng.sample(topics, 1)) for s in sets_1]
    ids = [f"W{i:02d}" for i in range(40)]
    t = topic_agreement(sets_1, sets_2, topics, resample_indices(40, 100, 4), ids=ids, seed=4)
    cb = topic_codebook(topics)
    long = [
        {
            "unit": w,
            "coder": c,
            "variable": f"topic_{x}",
            "value": "present" if x in s else "absent",
        }
        for w, a, b in zip(ids, sets_1, sets_2, strict=True)
        for c, s in (("coder_1", a), ("coder_2", b))
        for x in topics
    ]
    direct = reliacode.codebook_reliability(cb, reliacode.read_codes(cb, long), seed=4)
    by = {p["variable"]: p for p in t["per_topic"]}
    for x in topics:
        d = direct.variable(f"topic_{x}")
        assert by[x]["alpha"] == d.alpha.value and by[x]["kappa"] == d.kappa.value
        assert by[x]["low"] == d.alpha.interval.low
    pooled = [
        ("present" if x in a else "absent", "present" if x in b else "absent")
        for a, b in zip(sets_1, sets_2, strict=True)
        for x in topics
    ]
    assert t["pooled_alpha"] == pytest.approx(alpha_nominal(pooled), abs=1e-12)


# -- the gold standard: the agreed cells ----------------------------------------------------------


def test_the_gold_standard_keeps_only_the_cells_both_coders_agree_on(monkeypatch):
    from commatlas.agreement import agreed_cells, agreed_counts

    monkeypatch.chdir(ROOT)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    ids = [f"W{i}" for i in range(1, 7)]
    one, two = _sheets(variables, ids)
    cells, topics, pairing = agreed_cells(one, two, cb)
    assert pairing.works == ["W1", "W2", "W3", "W5"]  # W4 cannot_code, W6 blank in one sheet
    assert len(cells) == 4 * len(variables) and {r["coder"] for r in cells} == {"gold"}
    value = {(r["unit"], r["variable"]): r["value"] for r in cells}
    assert value["W1", "primary_topic"] == "health"
    assert value["W2", "primary_topic"] == "" and value["W2", "secondary_topic_1"] == ""
    assert value["W3", "primary_method"] == "" and value["W3", "method_survey"] == ""
    assert value["W3", "empirical"] == "empirical"
    # W2's topics are the same set in another order, so every topic indicator agrees.
    marks = {(r["unit"], r["variable"]): r["value"] for r in topics}
    assert marks["W2", "topic_health"] == marks["W2", "topic_political"] == "present"
    assert marks["W2", "topic_journalism"] == "absent"
    assert all(v for v in marks.values())
    counts = {c["variable"]: c for c in agreed_counts(cells)}
    assert counts["primary_topic"] == {
        "variable": "primary_topic",
        "works": 4,
        "agreed": 3,
        "codes": {"health": 3},
        "differ": 1,
    }
    assert counts["method_survey"]["agreed"] == 3 and counts["empirical"]["differ"] == 0


def test_cli_coding_gold_standard(tmp_path, monkeypatch, capsys):
    data = kit(tmp_path, monkeypatch)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    master = sheet(data / "interim" / "coding" / "gold_v0.csv")
    one = [dict(r, **_coded(variables), coder="AB") for r in master]
    two = [dict(r, **_coded(variables), coder="CD") for r in master]
    two[0].update(primary_topic="political")
    a, b = tmp_path / "gold_v0_AB.csv", tmp_path / "gold_v0_CD.csv"
    _write(a, one)
    _write(b, two)
    args = ["--data-dir", str(data), "coding", "gold-standard", str(a), str(b)]
    assert main(args) == 0
    printed = capsys.readouterr().out
    folder = data / "interim" / "gold"
    target = folder / "gold_v0_agreed.csv"
    assert f"wrote {target}" in printed
    assert re.search(r"primary_topic\s+5\s+1", printed)
    assert "Invented" not in printed and "AB" not in printed.replace("ABSENT", "")
    codes = reliacode.read_codes(cb, target)
    assert codes.coders == ("gold",) and len(codes.units) == 6
    topics = reliacode.read_codes(
        topic_codebook(cb.variables[0].codes), folder / "gold_v0_agreed_topics.csv"
    )
    assert len(topics.values) == 6 * len(cb.variables[0].codes)
    record = json.loads((folder / "gold_v0_agreed.json").read_text(encoding="utf-8"))
    assert record["works"] == 6 and record["left_out"]["works"] == 0
    assert not re.search(r"\bW\d+\b", json.dumps(record)) and "AB" not in json.dumps(record)
    # Never written again without --force.
    assert main(args) == 2
    assert "pass --force" in capsys.readouterr().err
    assert main([*args, "--force"]) == 0
    # A sheet with a problem is refused.
    two[1].update(primary_topic="not-a-code")
    _write(b, two)
    assert main([*args, "--force"]) == 2
    assert "problems" in capsys.readouterr().err
