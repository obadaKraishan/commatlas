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
