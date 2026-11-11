import csv
import gzip
import json
import re
from datetime import datetime, timezone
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
                tag_scope="yes",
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
    out = capsys.readouterr().out
    assert "3 journals OK ({'yes': 1, 'pending': 2, 'no': 0})" in out
    assert "tag_scope of the 1 included: yes 1, no 0" in out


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
    assert est["by_origin"]["seed"]["works"] == 250
    printed = capsys.readouterr().out
    assert "total: 1 journals, 250 works (0 under other source ids), 3 pages" in printed
    assert "by origin:" in printed and "by SJR quartile (Communication):" in printed
    args = ["estimate", "--seconds-per-page", "0.5"]
    assert cli(data, *args, "--limit-works", "600000", "--limit-gzip-gb", "12") == 0
    assert "within the limits" in capsys.readouterr().out
    assert cli(data, *args, "--limit-works", "100") == 4
    assert "OVER THE LIMIT: 250 works > 100" in capsys.readouterr().out
    assert cli(data, *args, "--limit-gzip-gb", "0.000001") == 4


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


# -- resume, the budget stop and the manifest check -----------------------------------------

RANGE = ("--from-date", "2000-01-01", "--to-date", "2000-12-31")


@pytest.fixture
def two(data):
    """Two include=yes journals."""
    write_journals(
        data / "journals.csv",
        [
            Journal(
                "A",
                "0021-9916",
                ("0021-9916",),
                "S1",
                "",
                "ICA",
                "yes",
                "",
                origin="seed",
                tag_scope="yes",
            ),
            Journal(
                "B",
                "1050-3293",
                ("1050-3293",),
                "S2",
                "",
                "ICA",
                "yes",
                "",
                origin="seed",
                tag_scope="yes",
            ),
        ],
    )
    return data


def runs(data, issn, pattern="*.jsonl.gz"):
    return sorted((data / "raw" / "works" / issn).glob(pattern))


def test_a_second_run_skips_complete_journals(two, mocked, capsys):
    mocked.add(responses.GET, WORKS, json=page([{"id": "W1"}], None, 1), headers=HEADERS_OK)
    assert cli(two, "harvest", "--all", *RANGE) == 0
    assert len(mocked.calls) == 2
    capsys.readouterr()
    assert cli(two, "harvest", "--all", *RANGE) == 0
    assert len(mocked.calls) == 2  # no new requests
    out = capsys.readouterr().out
    assert out.count("skipped") == 2
    assert "done: 2 of 2 journals complete (0 harvested now, 2 before)" in out


def test_redo_harvests_again_into_a_new_file(two, mocked, monkeypatch, capsys):
    mocked.add(responses.GET, WORKS, json=page([{"id": "W1"}], None, 1), headers=HEADERS_OK)
    clock = iter(["20261111T100000Z", "20261111T110000Z"])
    monkeypatch.setattr("commatlas.cli._run_id", lambda command: f"{next(clock)}-{command}")
    assert cli(two, "harvest", "--issn", "0021-9916", *RANGE) == 0
    assert cli(two, "harvest", "--issn", "0021-9916", "--redo", *RANGE) == 0
    assert len(runs(two, "0021-9916")) == 2 and len(mocked.calls) == 2


def test_a_complete_run_for_other_dates_does_not_count(two, mocked, monkeypatch, capsys):
    stamps = iter(["20261111T100000Z", "20261111T110000Z"])
    monkeypatch.setattr("commatlas.cli._run_id", lambda command: f"{next(stamps)}-{command}")
    mocked.add(responses.GET, WORKS, json=page([{"id": "W1"}], None, 1), headers=HEADERS_OK)
    assert cli(two, "harvest", "--issn", "0021-9916", "--year", "2024") == 0
    assert cli(two, "harvest", "--issn", "0021-9916", *RANGE) == 0
    assert len(mocked.calls) == 2


def test_budget_stop_prints_how_to_resume_then_resume_finishes(two, mocked, monkeypatch, capsys):
    stamps = iter(["20261111T210000Z", "20261112T000500Z"])
    monkeypatch.setattr("commatlas.cli._run_id", lambda command: f"{next(stamps)}-{command}")
    monkeypatch.setattr(
        "commatlas.cli.utc_now", lambda: datetime(2026, 11, 11, 21, 30, tzinfo=timezone.utc)
    )
    spent = dict(HEADERS_OK, **{"X-RateLimit-Remaining": "2000"})  # 8,000 credits used today
    mocked.add(responses.GET, WORKS, json=page([{"id": "W1"}], None, 1), headers=HEADERS_OK)
    mocked.add(responses.GET, WORKS, json=page([{"id": "W2"}], "c2", 3), headers=spent)
    assert cli(two, "harvest", "--all", *RANGE) == 3
    out = capsys.readouterr().out
    assert "STOPPED: stopping: today's OpenAlex spend" in out
    assert "1 of 2 journals are complete; 1 are left." in out
    assert "midnight UTC: 2026-11-12 00:00 UTC" in out and "in 2 h 30 min" in out
    assert (
        f"uv run commatlas --data-dir {two} harvest --all --from-date 2000-01-01 "
        "--to-date 2000-12-31" in out
    )
    assert len(mocked.calls) == 2
    stopped = runs(two, "1050-3293", "*.manifest.json")
    assert len(stopped) == 1 and json.loads(stopped[0].read_text())["complete"] is False

    # after midnight UTC: journal A is skipped, journal B is harvested again into a new file
    mocked.replace(responses.GET, WORKS, json=page([{"id": "W2"}], None, 1), headers=HEADERS_OK)
    monkeypatch.setattr(
        "commatlas.cli.utc_now", lambda: datetime(2026, 11, 12, 0, 5, tzinfo=timezone.utc)
    )
    assert cli(two, "harvest", "--all", *RANGE) == 0
    out = capsys.readouterr().out
    assert "complete in 20261111T210000Z-harvest (1 works), skipped" in out
    assert "done: 2 of 2 journals complete (1 harvested now, 1 before)" in out
    assert len(runs(two, "1050-3293")) == 2  # the stopped file is kept, never overwritten
    assert cli(two, "check", *RANGE) == 0


def test_a_spent_budget_stops_before_any_file_is_written(two, mocked, capsys):
    UsageLog(two / "usage_log.csv").append(
        build_record(
            url="u",
            status=200,
            headers={"X-RateLimit-Credits-Used": "8000"},
            payload=None,
            run_id="r",
            purpose="p",
            attempt=1,
            elapsed_s=0,
            now=utc_now(),
        )
    )
    assert cli(two, "harvest", "--all", *RANGE) == 3
    out = capsys.readouterr().out
    assert "0 of 2 journals are complete; 2 are left." in out and "Resume after that" in out
    assert len(mocked.calls) == 0 and not (two / "raw" / "works").exists()


def test_a_plan_stop_says_waiting_will_not_help(data, mocked, capsys):
    mocked.add(responses.GET, WORKS, status=429, json={"error": "Plan upgrade required"})
    assert cli(data, "harvest", "--issn", "0021-9916", "--year", "2024") == 3
    out = capsys.readouterr().out
    assert "waiting will not help" in out and "Resume after that" not in out


def test_an_http_error_mid_harvest_says_how_to_resume(data, mocked, capsys):
    mocked.add(responses.GET, WORKS, status=400, json={"error": "Invalid query parameters"})
    assert cli(data, "harvest", "--issn", "0021-9916", "--year", "2024") == 1
    err = capsys.readouterr().err
    assert "Invalid query parameters" in err and "resume with: uv run commatlas" in err


def test_max_pages_goes_on_to_the_next_journal(two, mocked, capsys):
    mocked.add(responses.GET, WORKS, json=page([{"id": "W1"}], "c2", 2), headers=HEADERS_OK)
    assert cli(two, "harvest", "--all", "--max-pages", "1", *RANGE) == 0
    assert len(mocked.calls) == 2
    assert capsys.readouterr().out.count("STOPPED (stopped after max_pages=1)") == 2


def test_check_passes_lists_failures_and_writes_a_report(two, mocked, tmp_path, capsys):
    mocked.add(responses.GET, WORKS, json=page([{"id": "W1"}], None, 1), headers=HEADERS_OK)
    assert cli(two, "harvest", "--issn", "0021-9916", *RANGE) == 0
    capsys.readouterr()
    report = tmp_path / "check.csv"
    assert cli(two, "check", "--deep", "--report", str(report), *RANGE) == 1
    out = capsys.readouterr().out
    assert "FAIL B [1050-3293]: no harvest for this query" in out
    assert "2 journals checked (deep): 1 passed, 1 failed. 1 works" in out
    rows = list(csv.DictReader(report.open()))
    assert [r["problems"] for r in rows] == ["", "no harvest for this query"]
    assert rows[0]["works"] == "1" and rows[0]["origin"] == "seed"


def test_harvest_by_source_id(data, mocked, capsys):
    rows = load_journals(data / "journals.csv")
    rows.append(
        Journal(
            "Source Journal",
            "",
            ("1972-5094",),
            "S4306506775",
            "",
            "",
            "yes",
            "found by title",
            origin="sjr",
            sjr_edition="2025",
            sjr_rank="401",
            tag_scope="yes",
            harvest_by="source_id",
        )
    )
    write_journals(data / "journals.csv", rows)
    mocked.add(responses.GET, WORKS, json=page([{"id": "W1"}], None, 1), headers=HEADERS_OK)
    assert cli(data, "harvest", "--source-id", "S4306506775", *RANGE) == 0
    assert "primary_location.source.id:S4306506775" in mocked.calls[0].request.url
    assert (data / "raw" / "works" / "S4306506775").is_dir()
    assert cli(data, "harvest", "--source-id", "S9999", *RANGE) == 2
    assert "source S9999 is not in" in capsys.readouterr().err
