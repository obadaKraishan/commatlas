import hashlib
import json

import pyarrow.parquet as pq
import pytest
import responses

from commatlas.cli import main
from commatlas.exclusions import Exclusion, write_exclusions
from commatlas.harvest import harvest_issns
from commatlas.journals import Journal, write_journals
from commatlas.normalize import (
    SCHEMA,
    NormalizeError,
    bare_doi,
    license_group,
    normalize,
    rebuild_abstract,
    short_id,
)
from conftest import FAKE_KEY, HEADERS_OK, page

BASE = "https://api.openalex.org/works"
DATES = {"from_date": "2000-01-01", "to_date": "2026-11-11"}
A = Journal(
    "A", "0021-9916", ("0021-9916",), "S1", "", "ICA", "yes", "", origin="seed", tag_scope="yes"
)
B = Journal(
    "B",
    "1050-3293",
    ("1050-3293",),
    "S2",
    "",
    "",
    "yes",
    "",
    origin="sjr",
    sjr_edition="2025",
    sjr_quartile="Q2",
    sjr_rank="40",
    tag_scope="yes",
)
C = Journal(
    "C",
    "1077-6990",
    ("1077-6990",),
    "S3",
    "",
    "",
    "no",
    "not wanted",
    origin="sjr",
    sjr_edition="2025",
    sjr_rank="99",
)


def work(wid, *, year=2024, kind="article", language="en", abstract=None, best=None, primary=None):
    return {
        "id": f"https://openalex.org/{wid}",
        "doi": f"https://doi.org/10.1/{wid.lower()}",
        "title": f"Title {wid}",
        "publication_date": f"{year}-03-15",
        "publication_year": year,
        "type": kind,
        "language": language,
        "primary_location": {
            "license": primary,
            "landing_page_url": f"https://journal.example/{wid.lower()}",
            "source": {
                "id": "https://openalex.org/S1",
                "display_name": "Journal A",
                "issn_l": "0021-9916",
            },
        },
        "best_oa_location": {"license": best} if best else None,
        "open_access": {"is_oa": bool(best), "oa_status": "gold" if best else "closed"},
        "primary_topic": {
            "id": "https://openalex.org/T10001",
            "display_name": "Media effects",
            "subfield": {
                "id": "https://openalex.org/subfields/3315",
                "display_name": "Communication",
            },
            "field": {"id": "https://openalex.org/fields/33", "display_name": "Social Sciences"},
        },
        "authorships": [
            {
                "author": {"id": "https://openalex.org/A1", "display_name": "Ada A"},
                "countries": ["US"],
            },
            {
                "author": {"id": "https://openalex.org/A2", "display_name": "Bo B"},
                "countries": ["US", "DE"],
            },
        ],
        "abstract_inverted_index": abstract,
        "cited_by_count": 3,
        "updated_date": "2026-11-01T00:00:00",
    }


ABSTRACT = {"Communication": [0], "research": [1, 3], "matters": [2]}


@pytest.fixture
def harvested(mocked, make_client, tmp_path):
    """Journal A has W1 and W2; journal B has W2 again and W3."""
    raw = tmp_path / "raw"
    client = make_client()
    w1 = work("W1", abstract=ABSTRACT, best="cc-by", primary="cc-by")
    w2 = work("W2", kind="review", best="cc-by-nc")
    w3 = work("W3", year=2005, kind="book-review", language="de")
    for body in (page([w1, w2], None, 2), page([w2, w3], None, 2)):
        mocked.add(responses.GET, BASE, json=body, headers=HEADERS_OK)
    for j in (A, B):
        harvest_issns(
            client,
            issn_l=j.issn_l,
            name=j.name,
            issns=j.harvest_issns,
            raw_dir=raw,
            run_id="run1",
            **DATES,
        )
    return raw


def test_helpers():
    assert short_id("https://openalex.org/W123") == "W123"
    assert short_id("https://openalex.org/subfields/3315") == "3315"
    assert short_id(None) is None
    assert bare_doi("https://doi.org/10.1/ABC") == "10.1/ABC"
    assert bare_doi("10.1/x") == "10.1/x" and bare_doi("") is None
    assert license_group("cc-by") == "open" and license_group("CC-BY-SA") == "open"
    assert license_group("public-domain") == "open" and license_group("cc0") == "open"
    assert license_group("cc-by-nc") == "not_open" and license_group(None) == "not_open"
    assert license_group("other-oa") == "not_open"


def test_rebuild_abstract():
    assert rebuild_abstract(ABSTRACT) == "Communication research matters research"
    assert rebuild_abstract({"a": [0], "c": [2]}) == "a c"  # a missing position is skipped
    assert rebuild_abstract({}) is None and rebuild_abstract(None) is None
    assert rebuild_abstract({"x": []}) is None


def test_one_row_per_work_with_the_fields(harvested, tmp_path):
    out = tmp_path / "interim" / "works.parquet"
    summary = normalize([A, B, C], harvested, out, dates=DATES)
    table = pq.read_table(out)
    assert table.schema.equals(SCHEMA)
    rows = {r["id"]: r for r in table.to_pylist()}
    assert sorted(rows) == ["W1", "W2", "W3"]
    assert summary.rows == 3 and summary.duplicates == 1 and summary.journals_read == 2
    w1, w2, w3 = rows["W1"], rows["W2"], rows["W3"]
    assert w1["doi"] == "10.1/w1" and w1["title"] == "Title W1"
    assert str(w1["publication_date"]) == "2024-03-15" and w1["publication_year"] == 2024
    assert (w1["source_id"], w1["source_name"], w1["source_issn_l"]) == (
        "S1",
        "Journal A",
        "0021-9916",
    )
    assert w1["author_count"] == 2
    assert w1["author_ids"] == ["A1", "A2"] and w1["author_names"] == ["Ada A", "Bo B"]
    assert w1["institution_countries"] == ["US", "DE"]
    assert (w1["primary_topic_id"], w1["primary_subfield_id"]) == ("T10001", "3315")
    assert w1["primary_subfield"] == "Communication"
    assert (w1["primary_field_id"], w1["primary_field"]) == ("33", "Social Sciences")
    assert w1["abstract"] == "Communication research matters research" and w1["has_abstract"]
    assert w1["abstract_sha256"] == hashlib.sha256(w1["abstract"].encode()).hexdigest()
    assert (w1["best_oa_license"], w1["primary_license"], w1["license_group"]) == (
        "cc-by",
        "cc-by",
        "open",
    )
    assert w2["license_group"] == "not_open" and not w2["has_abstract"] and w2["abstract"] is None
    assert w2["journal_issn_l"] == "0021-9916"  # the first journal in list order wins
    assert w2["journal_key"] == "0021-9916"
    assert (w3["journal_origin"], w3["journal_sjr_quartile"], w3["language"]) == ("sjr", "Q2", "de")
    assert w1["journal_sjr_quartile"] is None and w1["harvest_run_id"] == "run1"
    assert (w1["journal_tag_scope"], w1["landing_page_url"]) == (
        "yes",
        "https://journal.example/w1",
    )
    assert not (tmp_path / "interim" / "works.parquet.tmp").exists()


def test_the_summary_counts(harvested, tmp_path):
    d = normalize([A, B], harvested, tmp_path / "w.parquet", dates=DATES).to_dict()
    assert d["by_type"] == {"article": 1, "review": 1, "book-review": 1}
    assert d["by_year"] == {"2005": 1, "2024": 2}
    assert d["by_origin"] == {"seed": 2, "sjr": 1}
    assert d["by_sjr_quartile"] == {"Q2": 1, "none": 2}
    assert d["abstract_coverage_by_year"]["2024"] == {"works": 2, "with_abstract": 1, "share": 0.5}
    assert d["license_group"] == {"open": 1, "not_open": 2}
    assert d["best_oa_license"] == {"cc-by": 1, "cc-by-nc": 1, "none": 1}
    assert d["license_group_by_best_oa_location"] == {"open": 1, "not_open": 2}
    scope = d["tagging_scope_article_review"]
    assert scope["works"] == 2 and scope["with_abstract"] == 1
    assert scope["license_open"] == 1 and scope["with_abstract_open"] == 1


def test_a_journal_without_a_complete_harvest_stops_normalization(harvested, tmp_path):
    D = Journal(
        "D", "1522-6379", ("1522-6379",), "S4", "", "", "yes", "", origin="seed", tag_scope="yes"
    )
    with pytest.raises(NormalizeError, match=r"1 include=yes journals .* D \[1522-6379\]"):
        normalize([A, D], harvested, tmp_path / "w.parquet", dates=DATES)
    assert not (tmp_path / "w.parquet").exists()
    summary = normalize([A, D], harvested, tmp_path / "w.parquet", dates=DATES, allow_missing=True)
    assert summary.rows == 2 and summary.journals_missing == ["1522-6379"]


def test_other_dates_do_not_match_the_harvest(harvested, tmp_path):
    with pytest.raises(NormalizeError):
        normalize([A], harvested, tmp_path / "w.parquet", dates={"year": 2024})


def test_batches_are_written_in_order(harvested, tmp_path):
    out = tmp_path / "w.parquet"
    normalize([A, B], harvested, out, dates=DATES, batch_rows=1)
    assert pq.read_table(out).column("id").to_pylist() == ["W1", "W2", "W3"]


def test_cli_normalize_then_sample(harvested, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("OPENALEX_API_KEY", FAKE_KEY)
    data = tmp_path / "data"
    (data / "raw").symlink_to(harvested)
    write_journals(data / "journals.csv", [A, B, C])
    span = ["--from-date", DATES["from_date"], "--to-date", DATES["to_date"]]
    assert main(["--data-dir", str(data), "normalize", *span]) == 0
    out = capsys.readouterr().out
    assert "3 works from 2 journals (1 repeated ids dropped; 0 journals missing)" in out
    summary = json.loads((data / "interim" / "works_summary.json").read_text())
    assert summary["rows"] == 3 and summary["dates"] == DATES

    strata = tmp_path / "strata.json"
    args = ["--data-dir", str(data), "sample-language", "--n", "2", "--strata", str(strata)]
    assert main(args) == 0
    lines = (data / "interim" / "language_check.csv").read_text().splitlines()
    assert (
        lines[0].endswith(",manual_language") and len(lines) == 3
    )  # W1 and W2; W3 is a book review
    assert json.loads(strata.read_text()) == {"en/2020s": {"works": 2, "sampled": 2}}
    assert main(args) == 2  # an existing sample, perhaps with checks in it, is kept
    assert "may hold manual checks" in capsys.readouterr().err
    assert main([*args, "--force"]) == 0


def test_cli_normalize_reports_missing_journals(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data"
    write_journals(data / "journals.csv", [A])
    assert main(["--data-dir", str(data), "normalize", "--year", "2024"]) == 2
    assert "no complete harvest" in capsys.readouterr().err


def test_exclusions_flag_rows_and_leave_them_out_of_the_counts(harvested, tmp_path):
    exclusions = [
        Exclusion("W3", "", "test_rule", "an invented reason"),
        Exclusion("", "S1", "source_rule", "every work of source S1"),
    ]
    out = tmp_path / "w.parquet"
    summary = normalize([A, B], harvested, out, dates=DATES, exclusions=exclusions)
    rows = {r["id"]: r for r in pq.read_table(out).to_pylist()}
    assert len(rows) == 3  # flagged, never dropped
    assert [rows[w]["excluded"] for w in ("W1", "W2", "W3")] == [True, True, True]
    assert rows["W3"]["exclusion_rule"] == "source_rule;test_rule"
    d = summary.to_dict()
    assert (d["rows"], d["rows_excluded"], d["rows_in_dataset"]) == (3, 3, 0)
    assert d["excluded_by_rule"] == {"source_rule": 3, "test_rule": 1}
    assert d["by_type"] == {}


def test_a_work_exclusion_leaves_the_rest_counted(harvested, tmp_path):
    exclusions = [Exclusion("W1", "", "test_rule", "an invented reason")]
    d = normalize([A, B], harvested, tmp_path / "w.parquet", dates=DATES, exclusions=exclusions)
    d = d.to_dict()
    assert (d["rows_in_dataset"], d["excluded_by_rule"]) == (2, {"test_rule": 1})
    assert d["by_type"] == {"review": 1, "book-review": 1}
    assert d["gold_population"] == 0  # W1 was the only English article with an abstract


def test_the_gold_population_needs_scope_language_and_abstract(harvested, tmp_path):
    d = normalize([A, B], harvested, tmp_path / "w.parquet", dates=DATES).to_dict()
    assert d["gold_population_by_cell"] == {"none/2020s": 1}
    out_of_scope = A.updated(tag_scope="no", tag_scope_reason="test")
    d = normalize([out_of_scope, B], harvested, tmp_path / "w2.parquet", dates=DATES).to_dict()
    assert d["gold_population"] == 0


def test_the_language_check_sets_tag_language_and_the_population(harvested, tmp_path):
    out = tmp_path / "w.parquet"
    d = normalize([A, B], harvested, out, dates=DATES).to_dict()
    rows = {r["id"]: r for r in pq.read_table(out).to_pylist()}
    assert {(r["tag_language"], r["language_source"]) for r in rows.values()} == {
        ("en", "declared"),
        ("de", "declared"),
    }
    assert d["gold_population"] == 1 and d["language_check_changes"] == {}
    # W1, declared English, is found not English: it leaves the population, not the table.
    d = normalize([A, B], harvested, out, dates=DATES, language_changes={"W1": "da"}).to_dict()
    rows = {r["id"]: r for r in pq.read_table(out).to_pylist()}
    assert (rows["W1"]["language"], rows["W1"]["tag_language"]) == ("en", "da")
    assert rows["W1"]["language_source"] == "detected" and len(rows) == 3
    assert d["gold_population"] == 0 and d["rows_in_dataset"] == 3
    assert d["language_check_changes"] == {"declared_en_detected_not_en": 1}


def test_the_declared_language_stays_beside_tag_language():
    names = SCHEMA.names
    at = names.index("language")
    assert names[at : at + 3] == ["language", "tag_language", "language_source"]


def test_cli_normalize_reads_the_language_changes(harvested, tmp_path, capsys):
    from commatlas.language import write_changes

    data = tmp_path / "data"
    (data / "raw").symlink_to(harvested)
    write_journals(data / "journals.csv", [A, B, C])
    write_changes(
        data / "language_changes.csv",
        [{"work_id": "W1", "declared_language": "en", "detected_language": "da"}],
    )
    span = ["--from-date", DATES["from_date"], "--to-date", DATES["to_date"]]
    assert main(["--data-dir", str(data), "normalize", *span]) == 0
    out = capsys.readouterr().out
    assert "language check: 1 rows of language_changes.csv" in out
    assert "gold-set population: 0" in out


def test_cli_normalize_reads_the_exclusions_file(harvested, tmp_path, monkeypatch, capsys):
    data = tmp_path / "data"
    (data / "raw").symlink_to(harvested)
    write_journals(data / "journals.csv", [A, B, C])
    write_exclusions(data / "exclusions.csv", [Exclusion("W2", "", "test_rule", "invented")])
    span = ["--from-date", DATES["from_date"], "--to-date", DATES["to_date"]]
    assert main(["--data-dir", str(data), "normalize", *span]) == 0
    out = capsys.readouterr().out
    assert "excluded: 1 works ({'test_rule': 1}) by 1 rows of exclusions.csv" in out
    (data / "exclusions.csv").write_text("bad,header\n")
    assert main(["--data-dir", str(data), "normalize", *span]) == 2


def test_the_license_group_follows_the_primary_location(mocked, make_client, tmp_path):
    raw = tmp_path / "raw"
    w = work("W9", abstract=ABSTRACT, best="cc-by", primary="cc-by-nc")
    v = work("W8", best=None, primary="cc-by-sa")
    mocked.add(responses.GET, BASE, json=page([w, v], None, 2), headers=HEADERS_OK)
    harvest_issns(
        make_client(),
        issn_l=A.issn_l,
        name=A.name,
        issns=A.harvest_issns,
        raw_dir=raw,
        run_id="run1",
        **DATES,
    )
    out = tmp_path / "w.parquet"
    d = normalize([A], raw, out, dates=DATES).to_dict()
    rows = {r["id"]: r for r in pq.read_table(out).to_pylist()}
    assert (rows["W9"]["license_group"], rows["W8"]["license_group"]) == ("not_open", "open")
    assert d["license_group"] == {"not_open": 1, "open": 1}
    assert d["license_group_by_best_oa_location"] == {"open": 1, "not_open": 1}


def test_a_journal_harvested_by_source_id_end_to_end(mocked, make_client, tmp_path, monkeypatch):
    from commatlas.estimate import estimate_backfill
    from commatlas.harvest import (
        check_manifest,
        harvest_journal,
        journal_dir,
        journal_query,
        latest_manifest,
    )

    src = Journal(
        "Source Journal",
        "",
        ("1972-5094",),
        "S4306506775",
        "Il Mulino",
        "",
        "yes",
        "found",
        origin="sjr",
        sjr_edition="2025",
        sjr_rank="401",
        tag_scope="yes",
        harvest_by="source_id",
    )
    raw = tmp_path / "raw"
    mocked.add(responses.GET, BASE, json=page([work("W7")], None, 1), headers=HEADERS_OK)
    result = harvest_journal(make_client(), src, raw_dir=raw, run_id="run1", **DATES)
    assert "primary_location.source.id:S4306506775" in mocked.calls[0].request.url
    out_dir = journal_dir(raw, "S4306506775")
    manifest = latest_manifest(out_dir, journal_query(src, **DATES).url)
    assert result.complete and check_manifest(manifest, out_dir, deep=True) == []
    out = tmp_path / "w.parquet"
    normalize([src], raw, out, dates=DATES)
    (row,) = pq.read_table(out).to_pylist()
    assert (row["journal_key"], row["journal_issn_l"]) == ("S4306506775", None)
    groups = {
        "meta": {"count": 5, "next_cursor": None},
        "group_by": [
            {"key": "https://openalex.org/S4306506775", "key_display_name": "x", "count": 5}
        ],
    }
    mocked.add(responses.GET, BASE, json=groups, headers=HEADERS_OK)
    est = estimate_backfill(
        make_client(), [src], from_date="2000-01-01", to_date="2026-11-11", seconds_per_page=1.0
    )
    assert est.journals[0].works == 5 and est.journals[0].issn_l == "S4306506775"
