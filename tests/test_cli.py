import gzip
import json
import re
from urllib.parse import parse_qs, urlsplit

import pytest
import responses

from commatlas.cli import main
from commatlas.journals import Journal, load_journals, write_journals
from commatlas.usage import UsageLog, build_record, utc_now
from conftest import FAKE_KEY, HEADERS_OK, page

WORKS = re.compile(r"https://api\.openalex\.org/works\?.*")
FREE = dict(HEADERS_OK, **{"X-RateLimit-Credits-Used": "0"})


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", FAKE_KEY)
    monkeypatch.setattr("time.sleep", lambda s: None)
    d = tmp_path / "data"
    write_journals(
        d / "journals.csv",
        [
            Journal(
                "Journal of Communication",
                "0021-9916",
                ("0021-9916", "1460-2466"),
                "S1",
                "Oxford University Press",
                "ICA",
                "yes",
                "ICA journal",
                origin="seed",
            ),
            Journal(
                "Pending Journal",
                "1050-3293",
                ("1050-3293",),
                "S2",
                "Pub",
                "AEJMC division (Law)",
                "pending",
                "division journal",
                origin="aejmc_division",
            ),
            Journal(
                "Unresolved",
                "",
                ("1077-6990",),
                "",
                "",
                "NCA",
                "pending",
                "not looked up yet",
                origin="seed",
            ),
        ],
    )
    return d


def cli(data, *args):
    return main(["--data-dir", str(data), *args])


def test_usage_reports_the_day(data, capsys):
    UsageLog(data / "usage_log.csv").append(
        build_record(
            url="u",
            status=200,
            headers=dict(HEADERS_OK, **{"X-RateLimit-Credits-Used": "3"}),
            payload=None,
            run_id="r",
            purpose="p",
            attempt=1,
            elapsed_s=0,
            now=utc_now(),
        )
    )
    assert cli(data, "usage") == 0
    out = capsys.readouterr().out
    assert "3 credits = $0.0003" in out and "remaining 9999" in out


def test_validate(data, capsys):
    assert cli(data, "journals", "validate") == 0
    assert "3 journals OK ({'yes': 1, 'pending': 2, 'no': 0})" in capsys.readouterr().out


def test_validate_fails_on_a_bad_list(data, capsys):
    text = (data / "journals.csv").read_text().replace(",yes,", ",maybe,")
    (data / "journals.csv").write_text(text)
    assert cli(data, "journals", "validate") == 2
    assert "include is 'maybe'" in capsys.readouterr().err


def test_harvest_one_journal(data, mocked, capsys):
    mocked.add(
        responses.GET, WORKS, json=page([{"id": "W1"}, {"id": "W2"}], "c2", 3), headers=HEADERS_OK
    )
    mocked.add(responses.GET, WORKS, json=page([{"id": "W3"}], None, 3), headers=HEADERS_OK)
    assert cli(data, "harvest", "--issn", "1460-2466", "--year", "2024") == 0
    out = capsys.readouterr().out
    assert (
        "3 works (3 unique; meta.count 3) in 2 pages, 2 credits = $0.0002" in out
        and "complete" in out
    )
    files = list((data / "raw" / "works" / "0021-9916").glob("*.jsonl.gz"))
    assert len(files) == 1 and len(gzip.decompress(files[0].read_bytes()).splitlines()) == 3
    assert FAKE_KEY not in (data / "usage_log.csv").read_text()


def test_harvest_all_takes_only_include_yes(data, mocked, capsys):
    mocked.add(responses.GET, WORKS, json=page([], None, 0), headers=HEADERS_OK)
    assert (
        cli(data, "harvest", "--all", "--from-date", "2000-01-01", "--to-date", "2000-12-31") == 0
    )
    assert len(mocked.calls) == 1
    q = parse_qs(urlsplit(mocked.calls[0].request.url).query)
    assert q["filter"] == [
        "primary_location.source.issn:0021-9916|1460-2466,"
        "from_publication_date:2000-01-01,to_publication_date:2000-12-31"
    ]


def test_harvest_refuses_unknown_and_pending_journals(data, capsys):
    assert cli(data, "harvest", "--issn", "0000-0019", "--year", "2024") == 2
    assert cli(data, "harvest", "--issn", "1050-3293", "--year", "2024") == 2
    assert "only include=yes" in capsys.readouterr().err


def test_harvest_budget_stop_exits_3(data, mocked, capsys):
    spent = dict(HEADERS_OK, **{"X-RateLimit-Remaining": "1500"})
    mocked.add(responses.GET, WORKS, json=page([{"id": "W1"}], "c2", 5), headers=spent)
    assert cli(data, "harvest", "--issn", "0021-9916", "--year", "2024") == 3
    assert "STOPPED" in capsys.readouterr().out
    assert len(mocked.calls) == 1


def test_harvest_budget_429_exits_3(data, mocked, capsys):
    mocked.add(responses.GET, WORKS, status=429, json={"error": "not_enough_credits"})
    assert cli(data, "harvest", "--issn", "0021-9916", "--year", "2024") == 3


def test_harvest_without_a_key(data, monkeypatch, capsys):
    monkeypatch.delenv("OPENALEX_API_KEY")
    assert cli(data, "harvest", "--issn", "0021-9916", "--year", "2024") == 2
    assert "OPENALEX_API_KEY is not set" in capsys.readouterr().err


def test_harvest_bad_page_size(data, capsys):
    assert cli(data, "harvest", "--issn", "0021-9916", "--year", "2024", "--per-page", "500") == 2


def test_harvest_http_error_exits_1(data, mocked, capsys):
    mocked.add(responses.GET, WORKS, status=403, json={"error": "key_not_activated"})
    assert cli(data, "harvest", "--issn", "0021-9916", "--year", "2024") == 1
    assert "key_not_activated" in capsys.readouterr().err


def test_count_with_the_full_corpus(data, mocked, capsys):
    mocked.add(
        responses.GET, WORKS, json={"meta": {"count": 7}, "results": [{}]}, headers=HEADERS_OK
    )
    assert cli(data, "count", "--issn", "0021-9916", "--year", "2024", "--corpus", "all") == 0
    assert parse_qs(urlsplit(mocked.calls[0].request.url).query)["corpus"] == ["all"]
    assert capsys.readouterr().out.startswith("7 works")


def test_estimate_writes_json(data, mocked, tmp_path, capsys):
    groups = {
        "meta": {"count": 250, "next_cursor": None},
        "group_by": [{"key": "https://openalex.org/S1", "key_display_name": "JoC", "count": 250}],
    }
    mocked.add(responses.GET, WORKS, json=groups, headers=HEADERS_OK)
    out = tmp_path / "est.json"
    assert cli(data, "estimate", "--seconds-per-page", "0.5", "--json", str(out)) == 0
    est = json.loads(out.read_text())
    assert (est["works"], est["pages"], est["cost_usd"]) == (250, 3, 0.0003)
    assert "total: 250 works, 3 pages" in capsys.readouterr().out


def test_estimate_needs_timing_from_the_log(data, capsys):
    assert cli(data, "estimate") == 2


def test_verify_writes_fills_and_reports(data, mocked, tmp_path, capsys):
    rec = {
        "id": "https://openalex.org/S1",
        "display_name": "Journal of Communication",
        "issn_l": "0021-9916",
        "issn": ["0021-9916", "1460-2466"],
        "host_organization_name": "Oxford University Press",
        "societies": [],
    }
    mocked.get("https://api.openalex.org/sources/issn:0021-9916", json=rec, headers=FREE)
    mocked.get("https://api.openalex.org/sources/issn:1460-2466", json=rec, headers=FREE)
    mocked.get(
        "https://api.openalex.org/sources/issn:1050-3293",
        json={
            **rec,
            "id": "https://openalex.org/S2",
            "display_name": "Pending Journal",
            "issn_l": "1050-3293",
            "issn": ["1050-3293"],
        },
        headers=FREE,
    )
    mocked.get(
        "https://api.openalex.org/sources/issn:1077-6990",
        json={
            **rec,
            "id": "https://openalex.org/S3",
            "display_name": "Unresolved",
            "issn_l": "1077-6990",
            "issn": ["1077-6990", "2161-430X"],
            "host_organization_name": "SAGE",
        },
        headers=FREE,
    )
    report = tmp_path / "verify.csv"
    assert cli(data, "journals", "verify", "--write", "--report", str(report)) == 0
    rows = load_journals(data / "journals.csv")
    assert rows[2].issn_l == "1077-6990" and rows[2].openalex_source_id == "S3"
    assert rows[2].issns == ("1077-6990", "2161-430X") and rows[2].publisher == "SAGE"
    assert "3 checked, 0 with problems" in capsys.readouterr().out
    assert report.read_text().count("\n") == 4


def test_propose_appends_pending_rows(data, mocked, tmp_path, capsys):
    comm = {
        "meta": {"count": 1, "next_cursor": None},
        "group_by": [{"key": "https://openalex.org/S7", "key_display_name": "New J", "count": 300}],
    }
    topic = {**comm, "group_by": [{**comm["group_by"][0], "count": 330}]}
    total = {**comm, "group_by": [{**comm["group_by"][0], "count": 340}]}
    for body in (comm, topic, total):
        mocked.add(responses.GET, WORKS, json=body, headers=HEADERS_OK)
    mocked.get(
        "https://api.openalex.org/sources",
        json={
            "meta": {"count": 1},
            "results": [
                {
                    "id": "https://openalex.org/S7",
                    "display_name": "New Journal",
                    "issn_l": "1522-6379",
                    "issn": ["1522-6379"],
                    "host_organization_name": "Pub",
                    "country_code": "NL",
                    "is_in_doaj": False,
                }
            ],
        },
        headers=HEADERS_OK,
    )
    evidence = tmp_path / "ev.csv"
    assert cli(data, "journals", "propose", "--write", "--evidence", str(evidence)) == 0
    rows = load_journals(data / "journals.csv")
    assert rows[-1].name == "New Journal" and rows[-1].include == "pending"
    assert "since 2000" in rows[-1].reason
    assert "S7" in evidence.read_text()
    assert '"proposed": 1' in capsys.readouterr().out


def test_propose_can_re_merge_from_saved_evidence_without_calls(data, mocked, tmp_path, capsys):
    evidence = tmp_path / "ev.csv"
    evidence.write_text(
        "source_id,name,communication_works,works_with_topic,works,share,issn_l,issns,publisher,"
        "country_code,is_in_doaj,tier\n"
        "S1,Journal of Communication,900,1000,1100,0.9,0021-9916,0021-9916,OUP,US,False,strong\n"
        "S8,Press/Politics,500,600,650,0.8333,1040-1620,1040-1620;1940-1612,SAGE,US,False,strong\n"
    )
    assert cli(data, "journals", "propose", "--from-evidence", str(evidence), "--write") == 0
    assert len(mocked.calls) == 0
    rows = load_journals(data / "journals.csv")
    assert [r.openalex_source_id for r in rows][-1] == "S8"  # S1 is already listed
    assert rows[-1].issns == ("1940-1612",) and rows[-1].issn_l == ""
