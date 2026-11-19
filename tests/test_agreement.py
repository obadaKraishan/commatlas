"""Agreement between two coders (commatlas.agreement). Every code here is synthetic."""

import csv
import json

import pytest

from commatlas.agreement import (
    alpha_nominal,
    bootstrap,
    compare,
    percent_agreement,
    quantile,
    resample_indices,
    variable_agreement,
    write_differences,
)
from commatlas.cli import main
from commatlas.codebook import DEFAULT_CODEBOOK, coding_columns, label, load
from test_codebook import ROOT
from test_coding import kit, sheet


def test_perfect_agreement_gives_one():
    assert alpha_nominal([("a", "a"), ("b", "b"), ("a", "a"), ("c", "c")]) == 1.0
    assert percent_agreement([("a", "a"), ("b", "b")]) == (2, 2)


def test_a_small_table_worked_out_by_hand():
    # Four works, two coders: (a, a), (a, a), (b, b), (a, b).
    # Pairable values: n = 8; a appears 5 times, b 3 times.
    # Coincidences within units (each ordered pair of values, weight 1 / (m - 1) = 1):
    #   o_aa = 2 + 2 = 4, o_bb = 2, o_ab = o_ba = 1, so sum(o_cc) = 6.
    # alpha = ((n - 1) * sum(o_cc) - sum(n_c * (n_c - 1))) / (n * (n - 1) - sum(n_c * (n_c - 1)))
    #       = (7 * 6 - (5 * 4 + 3 * 2)) / (8 * 7 - 26) = (42 - 26) / 30 = 8 / 15.
    units = [("a", "a"), ("a", "a"), ("b", "b"), ("a", "b")]
    assert alpha_nominal(units) == pytest.approx(8 / 15)
    assert percent_agreement(units) == (4, 3)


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
    r = variable_agreement("empirical", [("x", "x")] * 4, resample_indices(4, 50, 1))
    assert r.alpha is None and r.percent == 1.0 and "not defined" in r.note


def test_a_missing_cell_leaves_its_work_out():
    units = [("a", "a"), ("a", "a"), ("b", "b"), ("a", "b")]
    assert alpha_nominal([*units, ("b", None), (None, "")]) == alpha_nominal(units)
    assert percent_agreement([*units, ("b", None)]) == (4, 3)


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


def test_a_rare_flag_gets_its_counts_and_no_alpha():
    idx = resample_indices(6, 20, 1)
    units = [("present", "present"), ("present", "absent")] + [("absent", "absent")] * 4
    r = variable_agreement("method_survey", units, idx, flag=True)
    assert (r.coder_1_present, r.coder_2_present, r.both_present, r.either_present) == (2, 1, 1, 2)
    assert r.alpha is None and "fewer than 5" in r.note and r.rows == 6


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
    assert record["differences"]["rows"] == 5 and "Provisional" in record["note"]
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
