import json
import re
from urllib.parse import parse_qs, urlsplit

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from commatlas import fulltext
from commatlas.cli import main
from commatlas.journals import Journal
from conftest import HEADERS_OK

WORKS = re.compile(r"https://api\.openalex\.org/works\?.*")


def journal(issn, sid, scope="yes", by="", include="yes"):
    return Journal(
        f"J {issn or sid}",
        issn,
        (issn,) if issn else (),
        sid,
        "",
        "",
        include,
        "",
        origin="sjr",
        tag_scope=scope if include == "yes" else "",
        harvest_by=by,
    )


def works_table(path):
    rows = [
        # (type, scope, year, license)
        ("article", "yes", 2001, "cc-by"),
        ("article", "yes", 2003, None),
        ("review", "yes", 2012, "cc-by-sa"),
        ("article", "yes", 2021, "public-domain"),
        ("article", "yes", 2026, "cc-by-nc"),
        ("editorial", "yes", 2021, "cc-by"),  # not an article or review
        ("article", "no", 2021, "cc-by"),  # out of the tagging scope
        ("article", None, 2021, "cc-by"),  # no scope (an excluded journal)
    ]
    t = pa.table(
        {
            "type": [r[0] for r in rows],
            "journal_tag_scope": [r[1] for r in rows],
            "publication_year": pa.array([r[2] for r in rows], type=pa.int16()),
            "primary_license": [r[3] for r in rows],
        }
    )
    pq.write_table(t, path)
    return path


def test_year_groups_cover_2000_to_2026():
    assert fulltext.year_group(2000) == "2000-2004"
    assert fulltext.year_group(2026) == "2025-2026"
    assert fulltext.year_group(1999) is None and fulltext.year_group(None) is None


def test_table_counts_take_articles_and_reviews_in_scope_only(tmp_path):
    t = fulltext.table_counts(str(works_table(tmp_path / "w.parquet")))
    assert t["population"] == 5
    assert t["open_license"] == 3
    assert t["by_license"] == {"cc-by": 1, "cc-by-sa": 1, "public-domain": 1}
    assert t["by_year_group"]["2000-2004"] == {
        "works": 2,
        "open_license": 1,
        "cc-by": 1,
        "cc-by-sa": 0,
        "public-domain": 0,
    }
    assert t["by_year_group"]["2025-2026"]["open_license"] == 0  # cc-by-nc is not open here
    assert t["pmcid"] == "the works table holds no PMCID column"


def test_queries_batch_the_scope_by_issn_and_by_source_id():
    js = [
        journal("0021-9916", "S1"),
        journal("", "S2", by="source_id"),
        journal("1460-2466", "S3", scope="no"),  # out of scope
        journal("0360-3989", "S4", include="no"),  # not included
    ]
    qs = fulltext.queries(js, from_date="2000-01-01", to_date="2026-12-12")
    assert [(q["batch"], q["by"], q["kind"]) for q in qs] == [
        (1, "issn", "open_license"),
        (1, "issn", "pdf"),
        (1, "issn", "grobid_xml"),
        (2, "source_id", "open_license"),
        (2, "source_id", "pdf"),
        (2, "source_id", "grobid_xml"),
    ]
    f = parse_qs(urlsplit(qs[1]["url"]).query)["filter"][0]
    assert "primary_location.source.issn:0021-9916" in f
    assert "primary_location.license:cc-by|cc-by-sa|public-domain" in f
    assert "type:article|review" in f and "has_content.pdf:true" in f
    assert "from_publication_date:2000-01-01" in f and "to_publication_date:2026-12-12" in f
    assert "1460-2466" not in f and "0360-3989" not in f
    assert "primary_location.source.id:S2" in parse_qs(urlsplit(qs[5]["url"]).query)["filter"][0]
    assert "has_content.grobid_xml:true" in qs[5]["url"]
    assert fulltext.plan(qs) == {"batches": 2, "calls": 6, "cost_usd": 0.0006}


def groups(by_year):
    return {
        "meta": {"count": sum(by_year.values())},
        "group_by": [
            {"key": str(y), "key_display_name": str(y), "count": n} for y, n in by_year.items()
        ],
    }


def test_run_sums_each_kind_by_year_group(mocked, make_client):
    answers = {
        "open_license": {2001: 10, 2021: 5},
        "pdf": {2001: 4, 2021: 3},
        "grobid_xml": {2021: 2},
    }

    def reply(request):
        f = parse_qs(urlsplit(request.url).query)
        assert f["group_by"] == ["publication_year"] and f["per_page"] == ["100"]
        kind = next(
            (k for k in ("pdf", "grobid_xml") if f"has_content.{k}" in f["filter"][0]),
            "open_license",
        )
        return 200, HEADERS_OK, json.dumps(groups(answers[kind]))

    mocked.add_callback("GET", WORKS, callback=reply)
    qs = fulltext.queries(
        [journal("0021-9916", "S1")], from_date="2000-01-01", to_date="2026-12-12"
    )
    out = fulltext.run(make_client(), qs)
    assert out["open_license"]["works"] == 15
    assert out["pdf"]["by_year_group"]["2000-2004"] == 4
    assert out["grobid_xml"] == {
        "works": 2,
        "by_year_group": {
            "2000-2004": 0,
            "2005-2009": 0,
            "2010-2014": 0,
            "2015-2019": 0,
            "2020-2024": 2,
            "2025-2026": 0,
        },
    }
    assert len(mocked.calls) == 3


def test_a_count_with_100_groups_refuses(mocked, make_client):
    mocked.add("GET", WORKS, json=groups({1900 + i: 1 for i in range(100)}), headers=HEADERS_OK)
    with pytest.raises(ValueError, match="cursor"):
        fulltext.year_counts(
            make_client(), "https://api.openalex.org/works?filter=x:y", purpose="t"
        )


def test_reading_cost_at_a_cent_a_file():
    o = {"pdf": {"works": 250}, "grobid_xml": {"works": 120}}
    c = fulltext.reading_cost(o)
    assert c["pdf"] == {"files": 250, "usd": 2.5, "days_at_the_free_daily_budget": 3}
    assert c["grobid_xml"]["usd"] == 1.2 and c["both"] == {"files": 370, "usd": 3.7}


def test_cli_dry_run_calls_nothing(tmp_path, capsys, mocked):
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    (data / "journals.csv").write_text(
        "name,issn_l,issns,openalex_source_id,publisher,association,origin,sjr_edition,"
        "sjr_quartile,sjr_rank,include,tag_scope,tag_scope_reason,harvest_by,reason\n"
        "J,0021-9916,0021-9916,S1,,ICA,seed,,,,yes,yes,,,x\n",
        encoding="utf-8",
    )
    w = works_table(tmp_path / "w.parquet")
    code = main(["fulltext", "count", "--works", str(w), "--version", "9.9.9", "--dry-run"])
    out = capsys.readouterr().out
    assert code == 0 and "dry run: no call made" in out and "3 group-by calls" in out
    assert len(mocked.calls) == 0


def test_markdown_holds_counts_only():
    t = {
        "population": 5,
        "open_license": 3,
        "by_license": {"cc-by": 1, "cc-by-sa": 1, "public-domain": 1},
        "by_year_group": {g: {"works": 1, "open_license": 1} for g in fulltext._groups()},
        "pmcid": "the works table holds no PMCID column",
    }
    o = {
        k: {"works": 1, "by_year_group": {g: 0 for g in fulltext._groups()}} for k in fulltext.KINDS
    }
    r = {
        "version": "9.9.9",
        "table": t,
        "openalex": o,
        "cost": fulltext.reading_cost(o),
        "plan": {"calls": 3, "batches": 1, "cost_usd": 0.0003},
    }
    md = fulltext.markdown(r)
    assert "| **All** | **5** | **3** |" in md
    assert not re.search(r"\bW\d{4,}", md)
