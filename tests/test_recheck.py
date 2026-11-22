"""The blind recheck (commatlas.recheck and `coding recheck`). Every code here is synthetic."""

import csv
import json
import re

import pytest

from commatlas.cli import main
from commatlas.codebook import DEFAULT_CODEBOOK, coding_columns, label, load
from commatlas.coding import CheckResult, CodingError, Problem, read_design, read_sheet
from commatlas.recheck import coder_order, design_rows, draw, eligible, score, sheet_name
from test_coding import kit, sheet


def _codes(variables, **codes):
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


def _write(path, rows):
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def test_the_draw_is_seeded_and_gives_each_coder_another_order():
    pool = [f"W{i}" for i in range(1, 41)]
    works, orders = draw(pool, 30, 20261122)
    assert (works, orders) == draw(pool, 30, 20261122)
    assert draw(pool, 30, 1)[0] != works
    assert len(works) == 30 and set(works) <= set(pool)
    assert works == [w for w in pool if w in set(works)]  # in the pool's order
    assert sorted(orders[0]) == sorted(orders[1]) == sorted(works)
    assert orders[0] != orders[1]
    with pytest.raises(CodingError, match="only 2 are eligible"):
        draw(pool[:2], 3, 1)


def test_eligible_leaves_out_marks_blanks_and_problems():
    variables = ["primary_topic", "method_survey"]
    coded = {"primary_topic": "health", "method_survey": "present", "cannot_code": ""}
    one = [{"id": f"W{i}", **coded} for i in range(1, 6)]
    two = [{"id": f"W{i}", **coded} for i in range(1, 6)]
    two[1] = {"id": "W2", "primary_topic": "", "method_survey": "absent", "cannot_code": "other"}
    one[2] = {"id": "W3", "primary_topic": "", "method_survey": "absent", "cannot_code": ""}
    checks = [CheckResult(rows=5, problems=[Problem("W4", "primary_topic", "x")]), CheckResult(5)]
    assert eligible(one, two, checks, variables) == ["W1", "W5"]


def test_the_design_rows_and_the_file_name():
    rows = design_rows(
        ["W2", "W1"],
        [["W1", "W2"], ["W2", "W1"]],
        source="gold_v2",
        seed=7,
        not_before="2026-11-28",
    )
    assert [r["id"] for r in rows] == ["W1", "W2"]
    assert rows[0]["coder_1_position"] == 1 and rows[0]["coder_2_position"] == 2
    as_text = [{k: str(v) for k, v in r.items()} for r in rows]
    assert coder_order(as_text, "coder_2") == ["W2", "W1"]
    name = sheet_name("2026-11-28", "gold_v2", "AB")
    assert name == "DO-NOT-OPEN-BEFORE-2026-11-28_gold_v2_recheck_AB.xlsx"
    with pytest.raises(CodingError):
        sheet_name("2026-11-28", "gold_v2", "Jane Doe")


def _returned(data, variables):
    """Two returned gold sheets of the kit's six works: coder_2 cannot code the second work,
    and coder_1's third breaks a rule."""
    master = sheet(data / "interim" / "coding" / "gold_v0.csv")
    one = [dict(r, **_codes(variables), coder="AB") for r in master]
    two = [dict(r, **_codes(variables), coder="CD") for r in master]
    blank = {v: ("absent" if v.startswith("method_") else "") for v in variables}
    two[1].update(blank, cannot_code="no_usable_abstract")
    one[2].update(primary_method="theoretical")  # theoretical on an empirical work
    return master, one, two


def test_cli_coding_recheck_makes_the_design_and_two_blank_copies(tmp_path, monkeypatch, capsys):
    from openpyxl import load_workbook

    data = kit(tmp_path, monkeypatch)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    master, one, two = _returned(data, variables)
    a, b = tmp_path / "gold_v0_AB.csv", tmp_path / "gold_v0_CD.csv"
    _write(a, one)
    _write(b, two)
    args = ["--data-dir", str(data), "coding", "recheck", str(a), str(b), "--version", "v0"]
    assert main([*args, "--n", "3", "--seed", "11"]) == 0
    printed = capsys.readouterr().out
    assert "eligible: 4 works" in printed and "drew 3 with seed 11" in printed
    assert "AB" not in printed and "CD" not in printed and "Invented" not in printed

    design_path = data / "gold" / "recheck_gold_v0.csv"
    design = read_design(design_path)
    text = design_path.read_text(encoding="utf-8")
    assert "AB" not in text and "CD" not in text and "Invented" not in text
    assert text.splitlines()[0] == (
        "id,sample,source,seed,coder_1_position,coder_2_position,not_before"
    )
    ids = {r["id"] for r in design}
    assert len(ids) == 3 and not ids & {master[1]["id"], master[2]["id"]}
    assert {r["seed"] for r in design} == {"11"} and {r["not_before"] for r in design} == {
        "2026-11-28"
    }
    folder = data / "interim" / "coding" / "recheck"
    copies = {}
    for coder, initials in (("coder_1", "AB"), ("coder_2", "CD")):
        path = folder / f"DO-NOT-OPEN-BEFORE-2026-11-28_gold_v0_recheck_{initials}.xlsx"
        rows = read_sheet(path)
        assert [r["id"] for r in rows] == coder_order(design, coder)
        assert all(r["coder"] == initials and r["codebook"] == label(cb) for r in rows)
        assert all(r["primary_topic"] == "" and r["method_survey"] == "absent" for r in rows)
        assert all(r["title"].startswith("Invented title") for r in rows)
        about = [tuple(r) for r in load_workbook(path)["about"].iter_rows(values_only=True)]
        assert about[1][0] == "read me" and "nobody is graded" in about[1][1]
        assert about[2] == ("not before", "Open and code this sheet on or after 2026-11-28.")
        copies[coder] = path
        check = [
            "--data-dir",
            str(data),
            "coding",
            "check",
            str(path),
            "--design",
            str(design_path),
        ]
        assert main(check) == 0
        assert "sample recheck (3 works in the design)" in capsys.readouterr().out
    assert coder_order(design, "coder_1") != coder_order(design, "coder_2")

    # Never again without --force, and never over a coded copy.
    assert main([*args, "--n", "3", "--seed", "11"]) == 2
    assert "pass --force" in capsys.readouterr().err
    assert main([*args, "--n", "3", "--seed", "11", "--force"]) == 0
    capsys.readouterr()
    from openpyxl import load_workbook as reopen

    wb = reopen(copies["coder_2"])
    ws = wb["coding"]
    header = [c.value for c in ws[1]]
    ws.cell(row=2, column=header.index("primary_topic") + 1, value="health")
    wb.save(copies["coder_2"])
    assert main([*args, "--n", "3", "--seed", "11", "--force"]) == 2
    assert "holds 1 codes" in capsys.readouterr().err
    assert main([*args, "--n", "9"]) == 2  # the design exists; and too few works


def test_cli_recheck_score_sets_a_coders_passes_side_by_side(tmp_path, monkeypatch, capsys):
    data = kit(tmp_path, monkeypatch)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    _, one, two = _returned(data, variables)
    a, b = tmp_path / "gold_v0_AB.csv", tmp_path / "gold_v0_CD.csv"
    _write(a, one)
    _write(b, two)
    base = ["--data-dir", str(data), "coding"]
    assert main([*base, "recheck", str(a), str(b), "--version", "v0", "--n", "3"]) == 0
    capsys.readouterr()
    design_path = data / "gold" / "recheck_gold_v0.csv"
    design = read_design(design_path)
    folder = data / "interim" / "coding" / "recheck"
    copy = read_sheet(folder / "DO-NOT-OPEN-BEFORE-2026-11-28_gold_v0_recheck_AB.xlsx")
    gold = {r["id"]: r for r in one}
    second = [dict(r, **{v: gold[r["id"]][v] for v in variables}) for r in copy]
    second[0]["primary_topic"] = "political"  # one change on the second pass
    filled = tmp_path / "recheck_AB.csv"
    _write(filled, second)

    out = tmp_path / "results" / "recheck.json"
    args = [*base, "recheck-score", str(a), str(filled), "--coder", "coder_1", "--json", str(out)]
    assert main([*args, "--resamples", "40"]) == 0
    printed = capsys.readouterr().out
    assert "recheck, coder_1: 3 of 3 works coded in both passes; 2 agreed on everything" in printed
    text = out.read_text(encoding="utf-8")
    for where in (printed, text):
        assert not re.search(r"\bW\d+\b", where) and "Invented" not in where
        assert "AB" not in where.replace("ABSENT", "")
    record = json.loads(text)
    by = {r["variable"]: r for r in record["variables"]}
    assert by["primary_topic"]["works"] == 3 and by["primary_topic"]["percent"] == 2 / 3
    assert by["method_survey"]["first_present"] == 3
    assert record["topics"]["exact_match"] == 2 and "Provisional" in record["note"]
    # The default output path, from the design file's name.
    assert main([*base, "recheck-score", str(a), str(filled), "--coder", "coder_1"]) == 0
    assert (tmp_path / "results" / "recheck_gold_v0_coder_1.json").is_file()
    capsys.readouterr()

    # Refusals: another coder's gold sheet, another coder's order.
    assert main([*base, "recheck-score", str(b), str(filled), "--coder", "coder_1"]) == 2
    assert "different coders" in capsys.readouterr().err
    assert main([*base, "recheck-score", str(a), str(filled), "--coder", "coder_2"]) == 2
    assert "not coder_2's order" in capsys.readouterr().err

    # score() on its own: the gold sheet's other works are ignored.
    result = score(one, second, design, cb, coder="coder_1", codebook_label=label(cb), resamples=20)
    assert result["design_works"] == 3 and result["works_agreed_on_everything"] == 2
