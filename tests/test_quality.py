import csv

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from commatlas.cli import main
from commatlas.exclusions import Exclusion, load_exclusions, write_exclusions
from commatlas.journals import Journal, write_journals
from commatlas.quality import (
    JMLE_SOURCE,
    QualityError,
    communication_shares,
    coverage_start,
    doi_prefix,
    is_jmle_site,
    jmle_exclusions,
    journal_diagnostics,
    low_share_rows,
    read_rows,
    write_review,
)

# Invented journals and works; no real titles or abstracts appear anywhere.
JMLE = Journal(
    "Media Literacy Journal",
    "2167-8715",
    ("2167-8715",),
    JMLE_SOURCE,
    "",
    "",
    "yes",
    "",
    origin="sjr",
    sjr_edition="2025",
    sjr_quartile="Q2",
    sjr_rank="2",
    tag_scope="yes",
)
COMM = Journal(
    "Comm Journal",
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
ENG = Journal(
    "Engineering Journal",
    "1050-3293",
    ("1050-3293",),
    "S2",
    "",
    "",
    "yes",
    "",
    origin="sjr",
    sjr_edition="2025",
    sjr_quartile="Q4",
    sjr_rank="3",
    tag_scope="yes",
)
EMPTY = Journal(
    "Empty Journal",
    "1077-6990",
    ("1077-6990",),
    "S3",
    "",
    "",
    "yes",
    "",
    origin="sjr",
    sjr_edition="2025",
    sjr_quartile="Q4",
    sjr_rank="4",
    tag_scope="yes",
)


def work(
    wid,
    journal,
    year=2015,
    *,
    kind="article",
    doi=None,
    url="https://pub.example/x",
    subfield=("3315", "Communication"),
):
    return {
        "id": wid,
        "journal_issn_l": journal.issn_l,
        "source_id": journal.openalex_source_id,
        "publication_year": year,
        "type": kind,
        "doi": doi,
        "landing_page_url": url,
        "primary_subfield_id": subfield[0] if subfield else None,
        "primary_subfield": subfield[1] if subfield else None,
    }


def table(tmp_path, rows):
    path = tmp_path / "works.parquet"
    pq.write_table(pa.Table.from_pylist(rows), path)
    return path


def test_helpers():
    assert coverage_start("1997-2004, 2006-2022") == 1997
    assert coverage_start("") is None
    assert doi_prefix("10.23860/jmle-1") == "10.23860" and doi_prefix(None) is None
    assert is_jmle_site("https://digitalcommons.uri.edu/jmle/vol3/iss1/2")
    assert is_jmle_site("https://www.jmle.org/article/1")
    assert not is_jmle_site("https://digitalcommons.uri.edu/srhonorsprog/12")
    assert not is_jmle_site(None)


def test_the_jmle_rule():
    rows = [
        work("W1", JMLE, 2005, doi="10.23860/a"),
        work("W2", JMLE, 2012, doi="10.23860/b"),
        work("W3", JMLE, 2012, url="https://digitalcommons.uri.edu/jmle/vol4/iss1/1"),
        work("W4", JMLE, 2012, url="https://digitalcommons.uri.edu/dissertations/7"),
        work("W5", COMM, 2001),
    ]
    out = {e.work_id: e.rule for e in jmle_exclusions(rows)}
    assert out == {"W1": "jmle_before_2009", "W4": "jmle_not_journal_item"}
    assert all("title" not in e.reason for e in jmle_exclusions(rows))


def test_shares_and_the_low_share_list_leave_out_excluded_works():
    rows = [
        work("W1", COMM),
        work("W2", COMM, subfield=("3312", "Sociology")),
        work("W3", ENG, subfield=("2202", "Aerospace Engineering")),
        work("W4", ENG, subfield=("2202", "Aerospace Engineering")),
        work("W5", ENG),
        work("W6", ENG, subfield=None),
    ]
    shares = communication_shares(rows, excluded={"W5"})
    assert shares["0021-9916"]["share"] == 0.5
    assert shares["1050-3293"]["share"] == 0.0 and shares["1050-3293"]["works"] == 3
    low, no_works = low_share_rows([COMM, ENG, EMPTY], shares, top=1)
    assert [r["issn_l"] for r in low] == ["1050-3293"] and no_works == [EMPTY]

    def entry(works):
        return {
            "share": 0.0,
            "works": works,
            "articles_reviews": works,
            "years": [2010],
            "works_with_topic": works,
            "top": [("Philosophy", 1.0)],
        }

    small, big = COMM.updated(issn_l="1234-5679", name="A"), COMM.updated(name="Z")
    ties, _ = low_share_rows([small, big], {small.issn_l: entry(5), big.issn_l: entry(50)})
    assert [r["name"] for r in ties] == ["Z", "A"]  # equal shares: the larger journal first
    assert (low[0]["subfield_1"], low[0]["share_1"], low[0]["works_with_topic"]) == (
        "Aerospace Engineering",
        "1.000",
        2,
    )


def test_diagnostics_flag_signals_without_excluding():
    rows = [work(f"Wa{i}", ENG, 2005) for i in range(60)]  # 60 works before coverage, no DOI
    rows += [work(f"Wb{i}", ENG, 2015, doi=f"10.1000/{i}") for i in range(60)]
    rows += [work(f"Wc{i}", ENG, 2016, doi=f"10.2000/{i}") for i in range(30)]
    rows += [work(f"Wd{i}", ENG, 2017, url="https://digitalcommons.x.edu/a/1") for i in range(10)]
    rows += [work(f"We{i}", ENG, 2018, doi=f"10.1000/e{i}") for i in range(200)]  # outlier year
    rows += [work("Wf", COMM, 2010)]
    diag = {
        d["issn_l"]: d
        for d in journal_diagnostics(rows, [COMM, ENG], coverage={"3": "2012-2026"}, excluded=set())
    }
    eng = diag["1050-3293"]
    assert (eng["sjr_coverage_start"], eng["works_before_coverage"]) == (2012, 60)
    assert eng["before_coverage_without_main_prefix"] == 60
    assert eng["main_doi_prefix"] == "10.1000" and eng["doi_prefixes"] == 2
    assert eng["outlier_years"] == "2018:200"
    assert eng["repository_copies"] == 10
    assert eng["flags"] == "before_coverage_unprefixed;volume_outlier;repository_copies"
    assert diag["0021-9916"]["flags"] == "" and diag["0021-9916"]["sjr_coverage_start"] == ""


def test_write_review_keeps_typed_decisions(tmp_path):
    path = tmp_path / "review.csv"
    columns = ["issn_l", "name", "decision", "note"]
    write_review(path, [{"issn_l": "A", "name": "x"}, {"issn_l": "B", "name": "y"}], columns)
    rows = list(csv.DictReader(path.open()))
    rows[0]["decision"], rows[0]["note"] = "exclude", "not communication"
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    kept = write_review(
        path, [{"issn_l": "A", "name": "x2"}, {"issn_l": "C", "name": "z"}], columns
    )
    rows = list(csv.DictReader(path.open()))
    assert kept == 1
    assert rows[0] == {
        "issn_l": "A",
        "name": "x2",
        "decision": "exclude",
        "note": "not communication",
    }
    assert rows[1]["decision"] == ""


def test_an_old_table_without_landing_pages_is_refused(tmp_path):
    path = tmp_path / "old.parquet"
    pq.write_table(pa.table({"id": ["W1"]}), path)
    with pytest.raises(QualityError, match="run `commatlas normalize` again"):
        read_rows(path)


def test_cli_quality_writes_the_files_and_keeps_hand_rows(tmp_path, capsys):
    data = tmp_path / "data"
    write_journals(data / "journals.csv", [JMLE, COMM, ENG])
    rows = [work("W1", JMLE, 2004), work("W2", JMLE, 2012, doi="10.23860/b"), work("W3", COMM)]
    rows += [work("W4", ENG, subfield=("2202", "Aerospace Engineering"))]
    (data / "interim").mkdir()
    table(data / "interim", rows)
    write_exclusions(data / "exclusions.csv", [Exclusion("W3", "", "by_hand", "invented")])
    args = ["--data-dir", str(data), "quality"]
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "exclusions {'by_hand': 1, 'jmle_before_2009': 1} flag 2" in out
    assert "no SJR export found" in out
    assert not (tmp_path / "results").exists()  # nothing is written without --write
    assert main([*args, "--write"]) == 0
    assert {e.rule for e in load_exclusions(data / "exclusions.csv")} == {
        "by_hand",
        "jmle_before_2009",
    }
    low = list(csv.DictReader((tmp_path / "results" / "low_share_review.csv").open()))
    assert low[0]["issn_l"] == "1050-3293"  # ENG has no Communication works
    assert (tmp_path / "results" / "quality_review.csv").is_file()
    assert main([*args, "--write"]) == 0  # a second run gives the same exclusions
    assert len(load_exclusions(data / "exclusions.csv")) == 2


def test_cli_quality_needs_a_normalized_table(tmp_path, capsys):
    data = tmp_path / "data"
    write_journals(data / "journals.csv", [COMM])
    assert main(["--data-dir", str(data), "quality"]) == 2
    assert "error" in capsys.readouterr().err
