import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from commatlas.sample import allocate, decade, language_sample, write_sample


def test_decade():
    assert decade(2000) == "2000s" and decade(2019) == "2010s" and decade(None) is None


def test_equal_allocation_with_the_remainder_to_the_largest():
    assert allocate({"a": 100, "b": 50, "c": 10}, 10) == {"a": 4, "b": 3, "c": 3}


def test_a_small_stratum_gives_what_it_has_and_the_rest_moves():
    assert allocate({"a": 100, "b": 50, "c": 1}, 10) == {"a": 5, "b": 4, "c": 1}
    assert allocate({"a": 2, "b": 1}, 10) == {"a": 2, "b": 1}
    assert allocate({}, 5) == {}
    assert allocate({"a": 3, "b": 3}, 1) == {"a": 1}  # ties broken by name


def table(tmp_path, n_en=40, n_es=6, n_pt=2):
    rows = []
    for i in range(n_en):
        rows.append(("en", 2000 + i % 25, "article"))
    rows += [("es", 2015, "article")] * n_es + [("pt", 2021, "review")] * n_pt
    rows += [(None, 2011, "article"), ("fr", 2003, "article"), ("en", 2010, "erratum")]
    data = {
        "id": [f"W{i}" for i in range(len(rows))],
        "doi": [f"10.1/{i}" for i in range(len(rows))],
        "title": [f"T{i}" for i in range(len(rows))],
        "language": [r[0] for r in rows],
        "publication_year": pa.array([r[1] for r in rows], pa.int16()),
        "type": [r[2] for r in rows],
        "source_name": ["J"] * len(rows),
    }
    path = tmp_path / "works.parquet"
    pq.write_table(pa.table(data), path)
    return path


def test_language_sample_is_stratified_and_seeded(tmp_path):
    path = table(tmp_path)
    rows, strata = language_sample(path, n=12, seed=7, top_languages=2)
    assert len(rows) == 12
    assert set(strata) == {
        "en/2000s",
        "en/2010s",
        "en/2020s",
        "es/2010s",
        "other/2000s",
        "other/2010s",
        "other/2020s",
    }
    assert sum(s["sampled"] for s in strata.values()) == 12
    assert strata["other/2000s"] == {"works": 1, "sampled": 1}  # fr 2003
    assert all(r["manual_language"] == "" for r in rows)
    assert {r["declared_language"] for r in rows if r["stratum"] == "other/2010s"} == {""}
    by_stratum = {r["stratum"]: r for r in rows}
    assert by_stratum["en/2000s"]["weight"] == pytest.approx(strata["en/2000s"]["works"] / 2)
    again, _ = language_sample(path, n=12, seed=7, top_languages=2)
    assert [r["id"] for r in again] == [r["id"] for r in rows]
    other, _ = language_sample(path, n=12, seed=8, top_languages=2)
    assert [r["id"] for r in other] != [r["id"] for r in rows]


def test_errata_and_other_types_are_left_out(tmp_path):
    rows, strata = language_sample(table(tmp_path), n=60)
    assert sum(s["works"] for s in strata.values()) == 50  # 51 works, less the erratum
    assert len(rows) == 50


def test_write_sample_keeps_an_existing_file(tmp_path):
    out = tmp_path / "check.csv"
    write_sample([], out)
    with pytest.raises(FileExistsError):
        write_sample([], out)
    write_sample([], out, overwrite=True)


# -- the gold set (P15 D10) and the language check (D7) ---------------------------------------

import csv as _csv  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

from commatlas.sample import (  # noqa: E402
    allocate_proportional,
    coding_sheet,
    gold_population,
    language_error_rate,
    sample_gold,
)

ROOT = _Path(__file__).resolve().parents[1]


def test_proportional_allocation_with_a_minimum():
    sizes = {"a": 1000, "b": 500, "c": 20, "d": 5}
    assert allocate_proportional(sizes, 100, 10) == {"a": 57, "b": 28, "c": 10, "d": 5}
    # fixing small cells can push another below the minimum, which is then fixed too
    sizes = {"a": 1000, "b": 60, "c": 40}
    assert allocate_proportional(sizes, 30, 10) == {"a": 10, "b": 10, "c": 10}
    with pytest.raises(ValueError, match="need more than"):
        allocate_proportional({"a": 50, "b": 50, "c": 50}, 20, 10)
    with pytest.raises(ValueError, match="smaller than"):
        allocate_proportional({"a": 5}, 10, 1)


def cells_fixture():
    return {
        "Q1/2000s": [f"W1{i:03d}" for i in range(200)],
        "Q2/2010s": [f"W2{i:03d}" for i in range(100)],
        "none/2020s": [f"W3{i:03d}" for i in range(6)],
    }


def test_gold_and_pilot_do_not_overlap_and_carry_weights():
    rows, table = sample_gold(cells_fixture(), n=30, pilot=6, minimum=5, seed=1)
    gold = [r for r in rows if r["sample"] == "gold"]
    pilot = [r for r in rows if r["sample"] == "pilot"]
    assert len(gold) == 30 and len(pilot) == 6
    assert not {r["id"] for r in gold} & {r["id"] for r in pilot}
    assert table["none/2020s"] == {"population": 6, "gold": 5, "pilot": 1}
    assert table["Q1/2000s"]["gold"] == 17 and table["Q2/2010s"]["gold"] == 8
    q1 = next(r for r in gold if r["quartile_group"] == "Q1")
    assert q1["weight"] == round(200 / 17, 4) and q1["seed"] == 1
    p1 = next(r for r in pilot if r["quartile_group"] == "none")
    assert p1["cell_population"] == 1 and p1["weight"] == 1.0  # one work left after the gold
    for cell, a in table.items():
        weights = sum(r["weight"] for r in gold if f"{r['quartile_group']}/{r['decade']}" == cell)
        assert weights == pytest.approx(a["population"], rel=1e-3)
    again, _ = sample_gold(cells_fixture(), n=30, pilot=6, minimum=5, seed=1)
    other, _ = sample_gold(cells_fixture(), n=30, pilot=6, minimum=5, seed=2)
    assert again == rows and other != rows


def test_a_redraw_keeps_the_pilot_and_draws_the_gold_set_without_it():
    cells = cells_fixture()
    first, _ = sample_gold(cells, n=30, pilot=6, minimum=5, seed=1)
    pilot = [r for r in first if r["sample"] == "pilot"]
    gone = pilot[0]["id"]  # a pilot work that has left the population since
    smaller = {c: [i for i in ids if i != gone] for c, ids in cells.items()}
    rows, table = sample_gold(smaller, n=30, minimum=5, seed=1, pilot_rows=pilot)
    gold = [r for r in rows if r["sample"] == "gold"]
    assert [r for r in rows if r["sample"] == "pilot"] == pilot  # copied unchanged
    assert len(gold) == 30 and not {r["id"] for r in gold} & {r["id"] for r in pilot}
    assert sum(a["pilot"] for a in table.values()) == 6
    assert sum(a["pilot_in_population"] for a in table.values()) == 5
    for cell, a in table.items():
        frame = a["population"] - a["pilot_in_population"]
        cell_gold = [r for r in gold if f"{r['quartile_group']}/{r['decade']}" == cell]
        assert sum(r["weight"] for r in cell_gold) == pytest.approx(
            frame if cell_gold else 0, rel=1e-3
        )
        assert all(r["cell_population"] == frame for r in cell_gold)
    again, _ = sample_gold(smaller, n=30, minimum=5, seed=1, pilot_rows=pilot)
    assert again == rows


def test_the_gold_population_uses_tag_language_when_the_table_has_it(tmp_path):
    from commatlas.sample import language_column

    path = gold_table(tmp_path)
    assert language_column(path) == "language"
    t = pq.read_table(path).to_pylist()
    for r in t:
        r["tag_language"] = {"W1": "da", "W99": "en"}.get(r["id"], r["language"])
    pq.write_table(pa.Table.from_pylist(t), path)
    assert language_column(path) == "tag_language"
    cells = gold_population(path)
    assert "W1" not in cells["Q1/2000s"] and "W99" in cells["Q1/2000s"]


def test_sample_gold_refuses_a_table_that_predates_the_language_check(
    tmp_path, monkeypatch, capsys
):
    from commatlas.cli import main
    from commatlas.language import write_changes

    monkeypatch.chdir(ROOT)
    data = tmp_path / "data"
    (data / "interim").mkdir(parents=True)
    path = gold_table(data / "interim")
    write_changes(data / "language_changes.csv", [{"work_id": "W1", "detected_language": "da"}])
    assert main(["--data-dir", str(data), "sample-gold", "--table", str(path)]) == 2
    assert "predates the language check" in capsys.readouterr().err


def gold_table(tmp_path):
    rows = []
    for i in range(12):
        rows.append(
            {
                "id": f"W{i}",
                "type": "article" if i % 6 else "editorial",
                "language": "en",
                "has_abstract": i != 3,
                "journal_tag_scope": "no" if i == 4 else "yes",
                "excluded": i == 5,
                "journal_sjr_quartile": "Q1" if i < 8 else None,
                "publication_year": 2005 if i % 2 else 2015,
                "journal_issn_l": "0021-9916",
                "journal_key": "0021-9916",
                "title": f"Invented title {i}",
                "abstract": f"Invented abstract {i}",
            }
        )
    rows.append(dict(rows[1], id="W99", language="es"))
    path = tmp_path / "works.parquet"
    pq.write_table(pa.Table.from_pylist(rows), path)
    return path


def test_the_gold_population_filters(tmp_path):
    cells = gold_population(gold_table(tmp_path))
    # left out: W0 and W6 (editorials), W3 (no abstract), W4 (out of scope), W5 (excluded), W99 (es)
    assert cells == {
        "Q1/2000s": ["W1", "W7"],
        "Q1/2010s": ["W2"],
        "none/2000s": ["W11", "W9"],
        "none/2010s": ["W10", "W8"],
    }


def test_coding_sheet_has_a_column_per_variable_in_a_seeded_order(tmp_path):
    table = gold_table(tmp_path)
    design = [{"id": w, "sample": "gold"} for w in ("W1", "W2", "W7", "W8")]
    sheet = coding_sheet(
        table,
        design,
        sample="gold",
        variables=["primary_topic", "empirical"],
        codebook_label="commatlas v0 sha256:x",
        journal_names={"0021-9916": "A Journal"},
    )
    assert sorted(r["id"] for r in sheet) == ["W1", "W2", "W7", "W8"]
    first = sheet[0]
    assert list(first)[:5] == ["id", "journal", "year", "title", "abstract"]
    assert (first["primary_topic"], first["empirical"], first["coder"]) == ("", "", "")
    assert (first["provenance"], first["codebook"], first["journal"]) == (
        "human_written",
        "commatlas v0 sha256:x",
        "A Journal",
    )
    again = coding_sheet(
        table,
        design,
        sample="gold",
        variables=["primary_topic", "empirical"],
        codebook_label="x",
        journal_names={},
    )
    assert [r["id"] for r in again] == [r["id"] for r in sheet]
    with pytest.raises(ValueError, match="not in"):
        coding_sheet(
            table,
            [{"id": "W404", "sample": "gold"}],
            sample="gold",
            variables=[],
            codebook_label="x",
            journal_names={},
        )


def test_cli_sample_gold_writes_and_refuses_to_overwrite(tmp_path, monkeypatch, capsys):
    from commatlas.cli import main
    from commatlas.journals import Journal, write_journals

    monkeypatch.chdir(ROOT)  # for the default codebook path
    data = tmp_path / "data"
    (data / "interim").mkdir(parents=True)
    table = gold_table(data / "interim")
    write_journals(
        data / "journals.csv",
        [
            Journal(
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
        ],
    )
    args = [
        "--data-dir",
        str(data),
        "sample-gold",
        "--table",
        str(table),
        "--n",
        "4",
        "--pilot",
        "2",
        "--min-per-cell",
        "1",
    ]
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "population: 7 works in 4 cells (seed 20261111)" in out
    gold = list(_csv.DictReader((data / "interim" / "coding" / "gold_v0.csv").open()))
    assert len(gold) == 4 and "secondary_topic_2" in gold[0] and "method_other" in gold[0]
    assert gold[0]["codebook"].startswith("commatlas v1.0 sha256:")
    design = list(_csv.DictReader((data / "gold" / "samples_v0.csv").open()))
    assert {r["sample"] for r in design} == {"gold", "pilot"} and "title" not in design[0]
    assert main(args) == 2  # the sheets may hold coding now
    assert "may hold coding" in capsys.readouterr().err
    assert main([*args, "--force"]) == 0


def test_language_error_rate_weights_strata(tmp_path):
    path = tmp_path / "check.csv"
    cols = ["id", "declared_language", "stratum", "stratum_size", "manual_language"]
    rows = [
        ["W1", "en", "en/2000s", "900", "en"],
        ["W2", "en", "en/2000s", "900", "en"],
        ["W3", "fr", "fr/2020s", "100", "es"],
        ["W4", "fr", "fr/2020s", "100", "fr"],
        ["W5", "pt", "pt/2010s", "100", ""],  # not checked yet
    ]
    with path.open("w", newline="") as handle:
        writer = _csv.writer(handle)
        writer.writerow(cols)
        writer.writerows(rows)
    r = language_error_rate(path)
    assert (r["checked"], r["errors"]) == (4, 1)
    assert r["weighted_error_rate"] == pytest.approx(100 * 0.5 / 1000)
    assert r["weighted_error_rate_english"] == 0.0
    assert r["weighted_error_rate_other_languages"] == pytest.approx(0.5)
    assert "pt/2010s" not in r["strata"]


def test_cli_language_check(tmp_path, capsys):
    from commatlas.cli import main

    path = tmp_path / "check.csv"
    path.write_text(
        "id,declared_language,stratum,stratum_size,manual_language\nW1,lt,other/2000s,10,en\n"
    )
    out_json = tmp_path / "r.json"
    assert main(["language-check", "--sample", str(path), "--json", str(out_json)]) == 0
    assert "1 checked, 1 declared wrongly" in capsys.readouterr().out
    assert out_json.is_file()
    path.write_text(
        "id,declared_language,stratum,stratum_size,manual_language\nW1,lt,other/2000s,10,\n"
    )
    assert main(["language-check", "--sample", str(path)]) == 0
    assert "no manual checks yet" in capsys.readouterr().out
