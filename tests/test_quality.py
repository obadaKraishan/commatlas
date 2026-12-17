import csv
from collections import Counter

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
    share_bands,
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
        "journal_key": journal.key,
        "source_id": journal.openalex_source_id,
        "publication_year": year,
        "type": kind,
        "doi": doi,
        "landing_page_url": url,
        "primary_subfield_id": subfield[0] if subfield else None,
        "primary_subfield": subfield[1] if subfield else None,
        "primary_field": FIELD_OF.get(subfield[0]) if subfield else None,
        "language": "en",
        "has_abstract": True,
        "journal_tag_scope": journal.tag_scope,
    }


FIELD_OF = {
    "3315": "Social Sciences",
    "3312": "Social Sciences",
    "2202": "Engineering",
    "1213": "Arts and Humanities",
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
            "top_field": "Arts and Humanities",
            "gold_population": 0,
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


def test_below_lists_every_in_scope_journal_under_the_share_sorted_by_field():
    arts = COMM.updated(
        issn_l="1234-5679", name="Arts Journal", sjr_rank="5", sjr_edition="2025", origin="sjr"
    )
    rows = [work(f"Wa{i}", arts, subfield=("1213", "Visual Arts")) for i in range(30)]
    rows += [work("Wa99", arts)]  # one Communication work: a share of 1/31
    rows += [work(f"We{i}", ENG, subfield=("2202", "Aerospace Engineering")) for i in range(10)]
    rows += [work(f"Wc{i}", COMM) for i in range(5)]
    shares = communication_shares(rows, excluded=set())
    out_of_scope = ENG.updated(issn_l="2222-222X", tag_scope="no", tag_scope_reason="test")
    sjr = {"5": type("E", (), {"categories": "Visual Arts (Q1)", "areas": "Arts"})()}
    drawn = {"gold_v0": Counter({"1050-3293": 2}), "pilot_v0": Counter({"1234-5679": 1})}
    low, _ = low_share_rows(
        [COMM, ENG, arts, out_of_scope], shares, below=0.05, sjr=sjr, drawn=drawn
    )
    assert [r["name"] for r in low] == ["Arts Journal", "Engineering Journal"]  # by field
    a, e = low
    assert (a["top_field"], a["sjr_categories"], a["sjr_areas"]) == (
        "Arts and Humanities",
        "Visual Arts (Q1)",
        "Arts",
    )
    assert (e["top_field"], e["in_gold_v0"], a["in_pilot_v0"]) == ("Engineering", 2, 1)
    assert (a["gold_population"], a["publisher"]) == (31, "")
    assert all(r["tag_scope"] == "yes" for r in low)  # out-of-scope journals are not listed


def test_share_bands():
    rows = [work(f"Wc{i}", COMM) for i in range(4)]
    rows += [work(f"We{i}", ENG, subfield=("2202", "Aerospace Engineering")) for i in range(6)]
    bands = {
        b["band"]: b for b in share_bands([COMM, ENG, EMPTY], communication_shares(rows, set()))
    }
    assert bands["under 1%"] == {
        "band": "under 1%",
        "journals": 1,
        "works": 6,
        "gold_population": 6,
    }
    assert bands["25% and up"]["journals"] == 1 and bands["1 to 5%"]["journals"] == 0


# -- apply-review (synthetic journals and decisions only) -----------------------------------


def review_journals():
    from commatlas.quality import REVIEW_RULE  # noqa: F401

    def one(issn, **kw):
        return COMM.updated(issn_l=issn, issns=(issn,), **kw)

    a = one("1234-5679", name="Alpha", openalex_source_id="S11")
    b = one("2049-3630", name="Beta", openalex_source_id="S12")
    c = one("0028-0836", name="Gamma", openalex_source_id="S13")
    d = one(
        "1476-4687",
        name="Delta",
        openalex_source_id="S14",
        tag_scope="no",
        tag_scope_reason="satellite navigation (the maintainer's decision)",
    )
    return [a, b, c, d]


def decisions(**by_name):
    names = {"Alpha": "1234-5679", "Beta": "2049-3630", "Gamma": "0028-0836", "Delta": "1476-4687"}
    return [{"issn_l": names[n], "name": n, "decision": d, "note": ""} for n, d in by_name.items()]


def test_apply_review_sets_scope_and_exclusions_and_is_idempotent():
    from commatlas.quality import apply_review

    journals = review_journals()
    hand = Exclusion("W1", "", "by_hand", "invented")
    first, excl, counts, problems = apply_review(
        journals,
        [hand],
        decisions(Alpha="out_of_scope", Beta="exclude", Gamma="keep", Delta="keep"),
        on="2026-11-12",
    )
    assert problems == []
    a, b, c, d = first
    assert (a.tag_scope, a.tag_scope_reason) == ("no", "maintainer review 2026-11-12")
    assert b.tag_scope == "yes" and c == journals[2]
    assert d == journals[3]  # keep never undoes a decision made outside a review
    assert (
        Exclusion("", "S12", "maintainer_review", "excluded by maintainer review 2026-11-12")
        in excl
    )
    assert hand in excl and counts["out_of_scope"] == 1 and counts["exclusion rows"] == 1
    again, excl2, counts2, _ = apply_review(
        first,
        excl,
        decisions(Alpha="out_of_scope", Beta="exclude", Gamma="keep", Delta="keep"),
        on="2026-12-01",
    )
    assert again == first and excl2 == excl  # the same decisions change nothing, dates kept
    assert counts2["journal rows changed"] == 0


def test_apply_review_reverses_and_blank_keeps_state():
    from commatlas.quality import apply_review

    first, excl, _, _ = apply_review(
        review_journals(), [], decisions(Alpha="out_of_scope", Beta="exclude"), on="2026-11-12"
    )
    back, excl2, counts, _ = apply_review(
        first, excl, decisions(Alpha="keep", Beta=""), on="2026-11-13"
    )
    assert (back[0].tag_scope, back[0].tag_scope_reason) == ("yes", "")
    assert [e.source_id for e in excl2] == ["S12"]  # Beta undecided: its exclusion stays
    assert counts["undecided"] == 1
    _, excl3, _, _ = apply_review(back, excl2, decisions(Beta="keep"), on="2026-11-13")
    assert excl3 == []


def test_apply_review_refuses_unknown_values_and_journals():
    from commatlas.quality import apply_review

    journals = review_journals()
    ghost = {"issn_l": "0000-0000", "name": "Ghost", "decision": "keep"}
    rows = [*decisions(Alpha="drop"), ghost]
    out, excl, _, problems = apply_review(journals, [], rows, on="2026-11-12")
    assert "decision 'drop'; use keep, out_of_scope, exclude or leave it blank" in problems[0]
    assert "ISSN-L '0000-0000' is not in the journal list" in problems[1]
    assert out == journals and excl == []


def test_cli_apply_review_is_a_dry_run_without_write(tmp_path, capsys):
    data = tmp_path / "data"
    write_journals(data / "journals.csv", review_journals())
    review = tmp_path / "results" / "low_share_review.csv"
    review.parent.mkdir()
    with review.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["issn_l", "name", "decision", "note"])
        writer.writeheader()
        writer.writerows(decisions(Alpha="out_of_scope", Beta="exclude"))
    before = (data / "journals.csv").read_text()
    assert main(["--data-dir", str(data), "journals", "apply-review"]) == 0
    assert "dry run" in capsys.readouterr().out and (data / "journals.csv").read_text() == before
    assert main(["--data-dir", str(data), "journals", "apply-review", "--write"]) == 0
    assert len(load_exclusions(data / "exclusions.csv")) == 1
    with review.open("a", newline="") as handle:
        handle.write("2049-3630,Beta,bogus,\n")
    assert main(["--data-dir", str(data), "journals", "apply-review", "--write"]) == 2
    assert "nothing was changed" in capsys.readouterr().err


# -- decided rows stay on the list -----------------------------------------------------------


def test_a_decided_journal_stays_listed_after_its_decision_is_applied():
    eng_out = ENG.updated(tag_scope="no", tag_scope_reason="maintainer review 2026-11-11")
    rows = [work(f"We{i}", ENG, subfield=("2202", "Aerospace Engineering")) for i in range(4)]
    rows += [work(f"Wc{i}", COMM) for i in range(5)]
    shares = communication_shares(rows, excluded=set())
    journals = [COMM, eng_out, EMPTY]
    low, _ = low_share_rows(journals, shares, below=0.01)
    assert low == []  # out of scope, so not listed without a decision
    decided = {ENG.issn_l, EMPTY.issn_l, "9999-9999"}  # an unknown key is ignored
    low, no_works = low_share_rows(journals, shares, below=0.01, decided=decided)
    assert [r["name"] for r in low] == ["Engineering Journal", "Empty Journal"]
    eng, empty = low
    assert (eng["tag_scope"], eng["works"], eng["communication_share"]) == ("no", 4, "0.000")
    assert (empty["works"], empty["communication_share"], empty["first_year"]) == (0, "", "")
    assert empty["subfield_1"] == "" and no_works == [EMPTY]


def test_low_share_columns_follow_the_samples():
    from commatlas.quality import low_share_columns

    columns = low_share_columns(["gold_v0", "gold_v1", "pilot_v0", "pilot_v1"])
    assert columns[-6:] == [
        "in_gold_v0",
        "in_gold_v1",
        "in_pilot_v0",
        "in_pilot_v1",
        "decision",
        "note",
    ]
    assert low_share_columns()[-3:] == ["gold_population", "decision", "note"]


def test_cli_quality_keeps_applied_decisions_and_a_new_sample(tmp_path, capsys):
    data = tmp_path / "data"
    eng_out = ENG.updated(tag_scope="no", tag_scope_reason="maintainer review 2026-11-11")
    write_journals(data / "journals.csv", [COMM, eng_out])
    (data / "interim").mkdir()
    table(data / "interim", [work("W1", COMM), work("W2", ENG, subfield=("2202", "Aero"))])
    review = tmp_path / "results" / "low_share_review.csv"
    review.parent.mkdir()
    review.write_text(
        "issn_l,name,decision,note\n1050-3293,Engineering Journal,out_of_scope,engineering\n",
        encoding="utf-8",
    )
    (data / "gold").mkdir()
    for version, wid in (("v0", "W2"), ("v1", "W1")):
        design = data / "gold" / f"samples_{version}.csv"
        design.write_text(f"id,sample,seed\n{wid},gold,1\n", encoding="utf-8")
    assert main(["--data-dir", str(data), "quality", "--write", "--below", "0.01"]) == 0
    out = capsys.readouterr().out
    assert "review list: 1 journals (0 in the tagging scope, 1 out of it)" in out
    assert "(1 rows, 1 decisions kept)" in out
    (row,) = list(csv.DictReader(review.open()))
    assert (row["tag_scope"], row["decision"], row["note"]) == ("no", "out_of_scope", "engineering")
    assert (row["in_gold_v0"], row["in_gold_v1"]) == ("1", "0")
