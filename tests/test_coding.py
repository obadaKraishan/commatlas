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
