import csv
from datetime import timedelta

from commatlas.usage import (
    COLUMNS,
    CREDIT_USD,
    UsageLog,
    build_record,
    credits_to_usd,
    redact_url,
    usd_to_credits,
)
from conftest import HEADERS_OK, NOW


def record(credits="1", now=NOW, status=200, payload=None, headers=None):
    hdrs = dict(HEADERS_OK if headers is None else headers)
    if credits is not None:
        hdrs["X-RateLimit-Credits-Used"] = credits
    else:
        hdrs.pop("X-RateLimit-Credits-Used", None)
    return build_record(
        url="https://api.openalex.org/works?filter=x",
        status=status,
        headers=hdrs,
        payload=payload,
        run_id="r",
        purpose="test",
        attempt=1,
        elapsed_s=0.25,
        now=now,
    )


def test_credit_conversion():
    assert CREDIT_USD == 0.0001
    assert usd_to_credits(0.80) == 8000
    assert credits_to_usd(1) == 0.0001


def test_redact_url_removes_any_api_key():
    assert redact_url("https://x/works?api_key=abc&per_page=1") == (
        "https://x/works?api_key=REDACTED&per_page=1"
    )
    assert redact_url("https://x/works?filter=a&API_KEY=abc") == (
        "https://x/works?filter=a&API_KEY=REDACTED"
    )
    assert redact_url("https://x/works?filter=a") == "https://x/works?filter=a"


def test_header_cost_is_used():
    rec = record(payload={"meta": {"count": 5}, "results": [{}, {}]})
    assert (rec.credits_used, rec.cost_usd, rec.cost_source) == (1, "0.0001", "header")
    assert (rec.meta_count, rec.results, rec.daily_limit, rec.remaining) == (
        "5",
        "2",
        "10000",
        "9999",
    )
    assert rec.date_utc == "2026-11-11"


def test_missing_header_on_a_list_assumes_one_credit():
    rec = record(credits=None, payload={"meta": {"count": 5}, "results": []})
    assert (rec.credits_used, rec.cost_source) == (1, "assumed")


def test_missing_header_on_a_singleton_assumes_free():
    rec = record(credits=None, payload={"id": "https://openalex.org/S1"})
    assert (rec.credits_used, rec.cost_source) == (0, "assumed")


def test_error_without_header_costs_nothing():
    rec = record(credits=None, status=503, payload=None)
    assert (rec.credits_used, rec.cost_source, rec.status) == (0, "none", "503")


def test_meta_cost_fields_are_kept_raw():
    rec = record(payload={"meta": {"count": 1, "cost_usd": 0.0001, "page": 1}, "results": []})
    assert rec.meta_cost_raw == '{"cost_usd": 0.0001}'


def test_group_by_results_are_counted():
    rec = record(payload={"meta": {"count": 9}, "group_by": [{"key": "a"}] * 3})
    assert rec.results == "3"


def test_log_writes_header_once_and_sums_by_utc_day(tmp_path):
    log = UsageLog(tmp_path / "usage_log.csv")
    log.append(record(credits="1"))
    log.append(record(credits="2"))
    log.append(record(credits="5", now=NOW - timedelta(days=1)))
    with (tmp_path / "usage_log.csv").open(newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == COLUMNS
    assert len(rows) == 4
    assert log.credits_on("2026-11-11") == 3
    assert log.credits_on("2026-11-10") == 5
    assert UsageLog(tmp_path / "usage_log.csv").cost_on("2026-11-11") == 0.0003
    assert len(log.rows()) == 3


def test_empty_log(tmp_path):
    log = UsageLog(tmp_path / "none.csv")
    assert log.credits_on("2026-11-11") == 0
    assert log.rows() == []


def test_meta_cost_usd_is_the_fallback_when_the_header_is_missing():
    rec = record(credits=None, payload={"meta": {"count": 0, "cost_usd": 0.001}, "results": []})
    assert (rec.credits_used, rec.cost_usd, rec.cost_source) == (10, "0.0010", "meta")
