import csv

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from commatlas.cli import main
from commatlas.codebook import DEFAULT_CODEBOOK, coding_columns, label, load
from commatlas.coding import CodingError, coded_cells, design_seed, read_design, sheet_columns
from commatlas.journals import Journal, write_journals
from test_codebook import ROOT


def kit(tmp_path, monkeypatch):
    """A data directory with a journal, an invented works table, and sheets from sample-gold."""
    monkeypatch.chdir(ROOT)  # for the default codebook path
    data = tmp_path / "data"
    (data / "interim").mkdir(parents=True)
    rows = [
        {
            "id": f"W{i}",
            "type": "article",
            "language": "en",
            "has_abstract": True,
            "journal_tag_scope": "yes",
            "excluded": False,
            "journal_sjr_quartile": "Q1",
            "publication_year": 2005 + i,
            "journal_issn_l": "0021-9916",
            "journal_key": "0021-9916",
            "title": f"Invented title {i}",
            "abstract": f"Invented abstract {i}",
        }
        for i in range(10)
    ]
    table = data / "interim" / "works.parquet"
    pq.write_table(pa.Table.from_pylist(rows), table)
    journal = Journal(
        "A Journal",
        "0021-9916",
        ("0021-9916",),
        "S1",
        "",
        "ICA",
        "yes",
        "",
        origin="seed",
        tag_scope="yes",
    )
    write_journals(data / "journals.csv", [journal])
    args = ["--data-dir", str(data), "sample-gold", "--n", "6", "--pilot", "2"]
    assert main([*args, "--min-per-cell", "1"]) == 0
    return data


def sheet(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_design_helpers(tmp_path):
    path = tmp_path / "d.csv"
    path.write_text("id,sample,seed\nW1,gold,7\nW2,pilot,7\n", encoding="utf-8")
    design = read_design(path)
    assert design_seed(design) == 7 and [r["id"] for r in design] == ["W1", "W2"]
    path.write_text("id,sample\nW1,gold\n", encoding="utf-8")
    with pytest.raises(CodingError, match="not a design file"):
        read_design(path)
    with pytest.raises(CodingError, match="2 seeds"):
        design_seed([{"seed": "1"}, {"seed": "2"}])


def test_coding_csv_rewrites_blank_sheets_with_the_same_works(tmp_path, monkeypatch, capsys):
    data = kit(tmp_path, monkeypatch)
    coding = data / "interim" / "coding"
    before = {n: sheet(coding / f"{n}_v0.csv") for n in ("pilot", "gold")}
    cb = load(DEFAULT_CODEBOOK)
    args = ["--data-dir", str(data), "coding", "csv"]
    assert main(args) == 2 and "pass --force" in capsys.readouterr().err
    old_label = "commatlas v0 sha256:" + "0" * 64
    for n, rows in before.items():  # as if written under an older codebook
        for r in rows:
            r["codebook"] = old_label
        with (coding / f"{n}_v0.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    assert main([*args, "--force"]) == 0
    out = capsys.readouterr().out
    assert "pilot_v0.csv: 2 works" in out and "gold_v0.csv: 6 works" in out
    for n, rows in before.items():
        after = sheet(coding / f"{n}_v0.csv")
        assert [r["id"] for r in after] == [r["id"] for r in rows]  # same works, same order
        assert {r["codebook"] for r in after} == {label(cb)}
        assert list(after[0]) == sheet_columns(coding_columns(cb))


def test_coding_csv_never_replaces_a_coded_sheet(tmp_path, monkeypatch, capsys):
    data = kit(tmp_path, monkeypatch)
    path = data / "interim" / "coding" / "pilot_v0.csv"
    rows = sheet(path)
    rows[0]["primary_topic"] = "health"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    assert coded_cells(path, coding_columns(load(DEFAULT_CODEBOOK))) == 1
    args = ["--data-dir", str(data), "coding", "csv", "--sample", "pilot", "--force"]
    assert main(args) == 2
    assert "holds 1 codes; move it away first" in capsys.readouterr().err
    assert sheet(path)[0]["primary_topic"] == "health"


def test_coding_csv_needs_the_design_file(tmp_path, monkeypatch, capsys):
    data = kit(tmp_path, monkeypatch)
    (data / "gold" / "samples_v0.csv").unlink()
    assert main(["--data-dir", str(data), "coding", "csv", "--force"]) == 2
    assert "samples_v0.csv" in capsys.readouterr().err


def xlsx_rows(path):
    from openpyxl import load_workbook

    wb = load_workbook(path)
    ws = wb["coding"]
    header = [c.value for c in ws[1]]
    rows = [dict(zip(header, (c.value for c in r), strict=True)) for r in ws.iter_rows(min_row=2)]
    return wb, ws, header, rows


def test_coding_sheet_writes_an_xlsx_with_range_dropdowns(tmp_path, monkeypatch, capsys):
    from openpyxl.utils import get_column_letter

    from commatlas.coding import CANNOT_CODE_VALUES, HIDDEN_COLUMNS

    data = kit(tmp_path, monkeypatch)
    coding = data / "interim" / "coding"
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    args = ["--data-dir", str(data), "coding", "sheet", "--sample", "gold", "--coder", "ok"]
    assert main(args) == 0
    path = coding / "gold_v0_OK.xlsx"
    assert "gold_v0_OK.xlsx: 6 works, in the order of gold_v0.csv" in capsys.readouterr().out
    wb, ws, header, rows = xlsx_rows(path)
    assert header == sheet_columns(variables) and wb.sheetnames == ["coding", "about", "codes"]
    assert [r["id"] for r in rows] == [r["id"] for r in sheet(coding / "gold_v0.csv")]
    assert {r["coder"] for r in rows} == {"OK"} and {r["codebook"] for r in rows} == {label(cb)}
    for r in rows:
        assert all(r[v] == "absent" for v in variables if v.startswith("method_"))
        assert all(r[v] is None for v in variables if not v.startswith("method_"))
        assert r["title"].startswith("Invented title") and isinstance(r["year"], int)
    for j, name in enumerate(header, start=1):
        assert ws.column_dimensions[get_column_letter(j)].hidden == (name in HIDDEN_COLUMNS)
    assert ws.freeze_panes == "B2" and ws["E2"].alignment.wrap_text  # E: abstract
    assert wb["codes"].sheet_state == "hidden"
    validations = ws.data_validations.dataValidation
    assert len(variables) == 16 and len(validations) == 17  # and the cannot_code column
    lists = [*(v.codes for v in cb.variables), CANNOT_CODE_VALUES]
    for dv, name, codes in zip(validations, [*variables, "cannot_code"], lists, strict=True):
        col = get_column_letter(header.index(name) + 1)
        assert dv.type == "list" and str(dv.sqref) == f"{col}2:{col}7"
        assert dv.formula1.startswith("codes!$") and '"' not in dv.formula1  # a range
        first, last = dv.formula1.split("!")[1].split(":")
        cells = wb["codes"][first.replace("$", "") : last.replace("$", "")]
        assert [row[0].value for row in cells] == list(codes)
    assert header[-2:] == ["cannot_code", "notes"] and all(r["cannot_code"] is None for r in rows)
    assert label(cb) in [c.value for c in wb["about"]["B"]]
    assert {"main method", "cannot code"} <= {c.value for c in wb["about"]["A"]}
    assert main(args) == 2 and "pass --force" in capsys.readouterr().err
    assert main([*args, "--force"]) == 0
    ws["F2"] = "health"  # F: primary_topic
    wb.save(path)
    capsys.readouterr()
    assert main([*args, "--force"]) == 2 and "holds 1 codes" in capsys.readouterr().err
    bad = ["--data-dir", str(data), "coding", "sheet", "--sample", "gold", "--coder", "O1"]
    assert main(bad) == 2 and "initials" in capsys.readouterr().err


def test_coding_sheet_refuses_a_csv_of_another_codebook(tmp_path, monkeypatch, capsys):
    data = kit(tmp_path, monkeypatch)
    path = data / "interim" / "coding" / "pilot_v0.csv"
    rows = sheet(path)
    for r in rows:
        r["codebook"] = "commatlas v0 sha256:" + "0" * 64
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    args = ["--data-dir", str(data), "coding", "sheet", "--sample", "pilot", "--coder", "OK"]
    assert main(args) == 2
    assert "rewrite it first with `commatlas coding csv --force`" in capsys.readouterr().err


def test_rule_problems():
    from commatlas.coding import rule_problems

    ok = {
        "primary_topic": "political",
        "secondary_topic_1": "journalism",
        "secondary_topic_2": "none",
        "empirical": "empirical",
        "primary_method": "survey",
        "method_survey": "present",
    }
    assert rule_problems(ok) == [] and rule_problems({}) == []
    assert rule_problems({**ok, "secondary_topic_1": "none"}) == []
    assert rule_problems({"primary_topic": "other", "secondary_topic_1": "other"}) == [
        ("secondary_topic_1", "repeats primary_topic (other)")
    ]
    assert rule_problems({**ok, "secondary_topic_2": "journalism"}) == [
        ("secondary_topic_2", "repeats secondary_topic_1 (journalism)")
    ]
    assert rule_problems({**ok, "secondary_topic_1": "none", "secondary_topic_2": "health"}) == [
        ("secondary_topic_2", "is a topic while secondary_topic_1 is none")
    ]
    assert rule_problems({**ok, "method_survey": "absent"}) == [
        ("primary_method", "is survey, but method_survey is absent")
    ]
    assert rule_problems({**ok, "empirical": "not_empirical"}) == [
        ("primary_method", "is survey, but a not_empirical work is theoretical")
    ]
    theory = {"empirical": "not_empirical", "primary_method": "theoretical"}
    assert rule_problems(theory) == []
    assert rule_problems({**theory, "empirical": "empirical"}) == [
        ("primary_method", "is theoretical, which is only for a not_empirical work")
    ]
    mixed = {**ok, "primary_method": "mixed_methods", "method_interviews_focus_groups": "present"}
    assert rule_problems(mixed) == []
    assert rule_problems({**mixed, "method_survey": "absent"}) == [
        ("primary_method", "is mixed_methods, which needs two or more flags present; present: 1")
    ]
    assert rule_problems({**mixed, "empirical": "not_empirical"}) == [
        ("primary_method", "is mixed_methods, but a not_empirical work is theoretical")
    ]
    off = {"primary_topic": "not_communication", "secondary_topic_1": "health"}
    assert rule_problems({**off, "secondary_topic_2": "none"}) == [
        ("secondary_topic_1", "is health, but a not_communication work has no secondary topic")
    ]
    assert rule_problems({**off, "secondary_topic_1": "none", "secondary_topic_2": "none"}) == []


def test_coding_check_passes_a_blank_sheet_and_counts_what_is_not_coded(
    tmp_path, monkeypatch, capsys
):
    data = kit(tmp_path, monkeypatch)
    sheet_args = ["--data-dir", str(data), "coding", "sheet", "--sample", "pilot", "--coder", "OK"]
    assert main(sheet_args) == 0
    capsys.readouterr()
    path = data / "interim" / "coding" / "pilot_v0_OK.xlsx"
    args = ["--data-dir", str(data), "coding", "check", str(path)]
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "pilot_v0_OK.xlsx: 2 rows, sample pilot (2 works in the design), coder OK" in out
    assert "not coded: 10 of 32 cells" in out and "no problems" in out  # 5 per row; 11 flags set
    assert main([*args, "--complete"]) == 1
    out = capsys.readouterr().out
    assert "primary_topic: is not coded" in out and "Invented" not in out


def test_coding_check_reports_codes_rules_and_ids_without_text(tmp_path, monkeypatch, capsys):
    data = kit(tmp_path, monkeypatch)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    rows = sheet(data / "interim" / "coding" / "gold_v0.csv")
    flags = [v for v in variables if v.startswith("method_")]
    for r in rows:
        r.update({v: "absent" for v in flags}, coder="OK")
        r.update(
            primary_topic="health",
            secondary_topic_1="journalism",
            secondary_topic_2="none",
            empirical="empirical",
            primary_method="survey",
            method_survey="present",
        )
    a, b, c, d, e, f = rows
    a["secondary_topic_1"] = "health"
    b.update(secondary_topic_1="none", secondary_topic_2="political")
    c["method_survey"] = "absent"
    d["empirical"] = "not_empirical"
    e.update(primary_topic="politics", notes="A note that must never be printed")
    e["secondary_topic_2"] = "Invented free text that is not a code"
    f["coder"] = ""
    missing = rows.pop()  # f is left out: a missing work
    rows += [dict(a), dict(a, id="W999"), dict(a, id="no id here", codebook="other")]
    path = tmp_path / "returned.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    assert main(["--data-dir", str(data), "coding", "check", str(path)]) == 1
    out = capsys.readouterr().out
    for expected in (
        f"{a['id']} secondary_topic_1: repeats primary_topic (health)",
        f"{b['id']} secondary_topic_2: is a topic while secondary_topic_1 is none",
        f"{c['id']} primary_method: is survey, but method_survey is absent",
        f"{d['id']} primary_method: is survey, but a not_empirical work is theoretical",
        f"{e['id']} primary_topic: 'politics' is not one of its codes",
        f"{e['id']} secondary_topic_2: a free-text value is not one of its codes",
        f"{a['id']} id: appears more than once",
        "W999 id: is not in the design file",
        "row 9 id: is not an OpenAlex work id",
        f"{missing['id']} id: is missing (gold sample)",
    ):
        assert expected in out, expected
    assert "Invented" not in out and "never be printed" not in out
    assert "secondary_topic_1: repeats" not in out.split(b["id"])[1].split("\n")[0]


def _coded(row, variables):
    row.update({v: "absent" for v in variables if v.startswith("method_")}, coder="OK")
    row.update(
        primary_topic="health",
        secondary_topic_1="none",
        secondary_topic_2="none",
        empirical="empirical",
        primary_method="survey",
        method_survey="present",
    )
    return row


def test_coding_check_accepts_a_cannot_code_row_and_rejects_codes_with_a_mark(
    tmp_path, monkeypatch
):
    from commatlas.coding import check_rows

    data = kit(tmp_path, monkeypatch)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    design = read_design(data / "gold" / "samples_v0.csv")
    rows = [
        dict(r, coder="OK", cannot_code="")
        for r in sheet(data / "interim" / "coding" / "gold_v0.csv")
    ]
    a, b, c, d, e, f = rows
    for r in (a, b, c, d):
        _coded(r, variables)
    a["cannot_code"] = "not_english"  # codes and a mark
    e["cannot_code"] = "no_usable_abstract"  # blank (a CSV sheet starts empty), accepted
    f.update({v: "absent" for v in variables if v.startswith("method_")}, cannot_code="other")
    d["cannot_code"] = "Some free text"
    result = check_rows(rows, design, cb, codebook_label=label(cb), complete=True)
    found = [str(p) for p in result.problems]
    assert found == [
        f"{a['id']} cannot_code: is not_english, but the row holds codes",
        f"{d['id']} cannot_code: a free-text value is not one of its reasons",
        f"{f['id']} cannot_code: is other, which needs a note",
    ]
    assert result.cannot_code == {"no_usable_abstract": 1, "other": 1}
    assert not result.not_coded and result.cannot_code_from_notes == 0
    f["notes"] = "an invented reason"
    result = check_rows(rows, design, cb, codebook_label=label(cb), complete=True)
    assert len(result.problems) == 2


def test_a_sheet_without_the_column_reads_a_not_english_note_on_a_blank_row(tmp_path, monkeypatch):
    from commatlas.coding import NOT_ENGLISH_NOTE_RE, cannot_code_of, check_rows

    data = kit(tmp_path, monkeypatch)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    design = read_design(data / "gold" / "samples_v0.csv")
    rows = [dict(r, coder="OK") for r in sheet(data / "interim" / "coding" / "gold_v0.csv")]
    for r in rows:
        del r["cannot_code"]  # a sheet made before the column existed
    for r in rows[2:]:
        _coded(r, variables)
    rows[0]["notes"] = "Invented: the title and the abstract are in Danish."
    rows[1]["notes"] = "an invented doubt"
    rows[2]["notes"] = "Invented: not English, but coded anyway"
    assert cannot_code_of(rows[0], variables, has_column=False) == "not_english"
    assert cannot_code_of(rows[0], variables, has_column=True) == ""
    assert cannot_code_of(rows[1], variables, has_column=False) == ""
    assert cannot_code_of(rows[2], variables, has_column=False) == ""  # it holds codes
    result = check_rows(rows, design, cb, codebook_label=label(cb), complete=True)
    assert result.cannot_code == {"not_english": 1} and result.cannot_code_from_notes == 1
    assert {p.where for p in result.problems} == {rows[1]["id"]}  # the blank row, not coded
    for note in ("non-English", "Not in English", "isn't English", "Spanish abstract"):
        assert NOT_ENGLISH_NOTE_RE.search(note), note
    for note in ("English abstract", "thin abstract", "Englishness"):
        assert not NOT_ENGLISH_NOTE_RE.search(note), note


def test_coding_check_wants_a_note_when_the_main_method_is_other(tmp_path, monkeypatch):
    from commatlas.coding import check_rows

    data = kit(tmp_path, monkeypatch)
    cb = load(DEFAULT_CODEBOOK)
    variables = coding_columns(cb)
    design = read_design(data / "gold" / "samples_v0.csv")
    rows = [_coded(dict(r), variables) for r in sheet(data / "interim" / "coding" / "gold_v0.csv")]
    rows[0].update(primary_method="other", method_survey="absent", method_other="present")
    result = check_rows(rows, design, cb, codebook_label=label(cb))
    assert [str(p) for p in result.problems] == [
        f"{rows[0]['id']} notes: are empty, but primary_method is other"
    ]
    rows[0]["notes"] = "an invented method name"
    assert check_rows(rows, design, cb, codebook_label=label(cb)).problems == []


def test_coding_check_flags_another_codebook_and_a_blank_coder(tmp_path, monkeypatch, capsys):
    data = kit(tmp_path, monkeypatch)
    rows = sheet(data / "interim" / "coding" / "pilot_v0.csv")
    rows[0]["codebook"] = "commatlas v0 sha256:" + "0" * 64
    path = tmp_path / "returned.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    assert main(["--data-dir", str(data), "coding", "check", str(path)]) == 1
    out = capsys.readouterr().out
    assert "sheet coder: is blank on 2 rows" in out
    assert "sheet codebook: 1 rows say commatlas v0 sha256:000" in out
    path.write_text("id,primary_topic\nW1,health\n", encoding="utf-8")
    assert main(["--data-dir", str(data), "coding", "check", str(path)]) == 1
    assert "sheet columns: missing: secondary_topic_1" in capsys.readouterr().out
    other = tmp_path / "returned.txt"
    other.write_text("x", encoding="utf-8")
    assert main(["--data-dir", str(data), "coding", "check", str(other)]) == 2
    assert "an .xlsx or a .csv file" in capsys.readouterr().err


def test_coding_guide_writes_the_html_and_prints_a_pdf(tmp_path, monkeypatch, capsys):
    import commatlas.coding as coding

    monkeypatch.chdir(ROOT)
    cb = load(DEFAULT_CODEBOOK)
    out = tmp_path / "share" / "coder-guide.html"
    monkeypatch.setattr(coding, "find_chrome", lambda: None)
    assert main(["coding", "guide", "--out", str(out)]) == 0
    assert "no Chrome or Chromium found" in capsys.readouterr().out
    page = out.read_text(encoding="utf-8")
    assert page.startswith("<!doctype html>") and cb.content_hash() in page
    assert "Do not discuss codes with the other coder" in page and "one row at a time" in page
    assert all(f"<code>{v.name}</code>" in page for v in cb.variables)
    assert "Example (invented)" in page and "verify against" not in page
    assert "Codes: <code>none</code>" in page  # the secondary topics refer to the main topic
    assert "the codes of <code>primary_topic</code>, except <code>not_communication</code>" in page
    assert "size: letter" in page and "if and only if the work is" in page
    assert "not communication research</i>" not in page  # a code now, not a note
    shared = cb.variable("method_survey").decision_rules[0]
    assert page.count(shared) == 1  # the rule every flag has, shown once
    own = cb.variable("method_other").decision_rules[1]
    assert page.count(own) == 1 and "a <code>primary_method</code> of <code>other</code>" in page
    archival = cb.variable("method_secondary_archival").decision_rules[1]
    assert page.count(archival) == 1  # under its flag only
    assert "with an English abstract" in page
    for line in ("one row at a time", "notes</b> column", "Do not discuss codes", "email it"):
        assert line in page, line
    assert "An English abstract is enough" in page and "cannot_code" in page
    assert "https://" not in page.split("<h2>References</h2>")[0]  # no external resources

    def fake_run(cmd, **kwargs):
        pdf = next(a for a in cmd if a.startswith("--print-to-pdf="))
        Path(pdf.split("=", 1)[1]).write_bytes(b"%PDF-1.4 fake")

    from pathlib import Path

    monkeypatch.setattr(coding, "find_chrome", lambda: "/fake/chrome")
    monkeypatch.setattr(coding.subprocess, "run", fake_run)
    assert main(["coding", "guide", "--out", str(out)]) == 0
    assert "coder-guide.pdf (13 bytes) with headless Chrome" in capsys.readouterr().out
    monkeypatch.setattr(coding.subprocess, "run", lambda cmd, **kw: None)
    out.with_suffix(".pdf").unlink()
    assert main(["coding", "guide", "--out", str(out)]) == 2
    assert "Chrome wrote no PDF" in capsys.readouterr().err
