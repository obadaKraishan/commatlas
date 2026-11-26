from datetime import timedelta

import pytest
import requests

from commatlas.client import (
    BudgetExhausted,
    BudgetStop,
    HTTPStatusError,
    OpenAlexError,
    PlanRequired,
    RetriesExhausted,
    classify_429,
)
from commatlas.usage import UsageLog, build_record
from conftest import FAKE_KEY, HEADERS_OK, NOW

URL = "https://api.openalex.org/works?filter=publication_year:2024&per_page=100&cursor=*"
OK = {"meta": {"count": 2, "next_cursor": None}, "results": [{"id": "W1"}, {"id": "W2"}]}


def seed_log(log: UsageLog, credits: int, when=NOW) -> None:
    log.append(
        build_record(
            url="https://api.openalex.org/works",
            status=200,
            headers={"X-RateLimit-Credits-Used": str(credits)},
            payload=None,
            run_id="earlier",
            purpose="seed",
            attempt=1,
            elapsed_s=0.0,
            now=when,
        )
    )


def test_success_returns_payload_and_logs_the_cost(mocked, make_client):
    mocked.get(URL, json=OK, headers=HEADERS_OK)
    client = make_client()
    payload, rec = client.get_json(URL, purpose="test")
    assert payload == OK
    assert (rec.status, rec.credits_used, rec.cost_source, rec.results) == ("200", 1, "header", "2")
    assert client.usage.credits_on("2026-11-11") == 1


def test_key_goes_in_the_header_never_in_the_url_or_log(mocked, make_client):
    mocked.get(URL, json=OK, headers=HEADERS_OK)
    client = make_client()
    client.get_json(URL, purpose="test")
    request = mocked.calls[0].request
    assert request.headers["Authorization"] == f"Bearer {FAKE_KEY}"
    assert request.headers["User-Agent"].startswith("commatlas/")
    assert FAKE_KEY not in request.url
    assert FAKE_KEY not in client.usage.path.read_text()


def test_a_lookup_that_names_a_work_is_logged_under_a_masked_url(mocked, make_client):
    work = "https://api.openalex.org/works/W123456789?select=id,abstract_inverted_index"
    masked = "https://api.openalex.org/works/W-masked?select=id,abstract_inverted_index"
    mocked.get(
        work, json={"id": "W123456789"}, headers={**HEADERS_OK, "X-RateLimit-Credits-Used": "0"}
    )
    client = make_client()
    payload, rec = client.get_json(work, purpose="test", expected_credits=0, log_url=masked)
    assert payload == {"id": "W123456789"} and rec.url == masked
    assert "W123456789" not in client.usage.path.read_text()
    assert mocked.calls[0].request.url == work


def test_rate_limit_429_is_retried_after_retry_after(mocked, make_client, sleeper):
    mocked.get(URL, status=429, json={"error": "Rate limit exceeded"}, headers={"Retry-After": "2"})
    mocked.get(URL, json=OK, headers=HEADERS_OK)
    client = make_client()
    payload, _ = client.get_json(URL, purpose="test")
    assert payload == OK
    assert sleeper.waits == [2.0]
    rows = client.usage.rows()
    assert [(r["status"], r["attempt"], r["credits_used"]) for r in rows] == [
        ("429", "1", "0"),
        ("200", "2", "1"),
    ]


def test_5xx_is_retried_with_exponential_backoff(mocked, make_client, sleeper):
    mocked.get(URL, status=503, body="busy")
    mocked.get(URL, status=502, body="busy")
    mocked.get(URL, json=OK, headers=HEADERS_OK)
    payload, _ = make_client().get_json(URL, purpose="test")
    assert payload == OK
    assert sleeper.waits == [1.0, 2.0]


def test_backoff_is_capped(make_client):
    client = make_client(backoff_max=5.0)
    assert client._backoff(10) == 5.0


def test_timeouts_are_retried(mocked, make_client, sleeper):
    mocked.get(URL, body=requests.Timeout("slow"))
    mocked.get(URL, json=OK, headers=HEADERS_OK)
    client = make_client()
    client.get_json(URL, purpose="test")
    assert sleeper.waits == [1.0]
    assert client.usage.rows()[0]["status"] == ""


def test_retries_are_exhausted(mocked, make_client, sleeper):
    mocked.get(URL, status=500, body="down")
    client = make_client(max_retries=3)
    with pytest.raises(RetriesExhausted, match="HTTP 500 after 3 retries"):
        client.get_json(URL, purpose="test")
    assert len(mocked.calls) == 4
    assert len(sleeper.waits) == 3


@pytest.mark.parametrize(
    ("body", "headers", "error"),
    [
        (
            {"error": "not_enough_credits", "message": "costs more than you have left"},
            {},
            BudgetExhausted,
        ),
        ({"error": "Daily budget exceeded"}, {}, BudgetExhausted),
        ({"error": "Rate limit exceeded"}, {"X-RateLimit-Remaining": "0"}, BudgetExhausted),
        ({"error": "Rate limit exceeded"}, {"Retry-After": "40000"}, BudgetExhausted),
        ({"error": "Plan upgrade required"}, {}, PlanRequired),
    ],
)
def test_budget_and_plan_429s_stop_without_retry(
    mocked, make_client, sleeper, body, headers, error
):
    mocked.get(URL, status=429, json=body, headers=headers)
    with pytest.raises(error):
        make_client().get_json(URL, purpose="test")
    assert len(mocked.calls) == 1
    assert sleeper.waits == []


def test_classify_429_defaults_to_rate():
    assert classify_429({"error": "Rate limit exceeded"}, {"Retry-After": "1"}, 300) == "rate"
    assert classify_429(None, {}, 300) == "rate"


def test_other_4xx_raise_with_the_server_message(mocked, make_client, sleeper):
    mocked.get(URL, status=400, json={"error": "Invalid query parameters", "message": "bad filter"})
    with pytest.raises(HTTPStatusError, match="bad filter") as info:
        make_client().get_json(URL, purpose="test")
    assert info.value.status == 400
    assert FAKE_KEY not in str(info.value)
    assert sleeper.waits == []


def test_non_json_success_is_an_error(mocked, make_client):
    mocked.get(URL, status=200, body="<html>")
    with pytest.raises(OpenAlexError, match="not a JSON object"):
        make_client().get_json(URL, purpose="test")


def test_cap_stops_before_any_request(mocked, make_client, tmp_path):
    log = UsageLog(tmp_path / "data" / "usage_log.csv")
    seed_log(log, 8000)
    mocked.get(URL, json=OK, headers=HEADERS_OK)
    with pytest.raises(BudgetStop, match=r"\$0.80 cap"):
        make_client(usage_log=log).get_json(URL, purpose="test")
    assert len(mocked.calls) == 0


def test_cap_boundary_allows_exactly_up_to_the_cap(mocked, make_client, tmp_path):
    log = UsageLog(tmp_path / "data" / "usage_log.csv")
    seed_log(log, 7999)
    mocked.get(URL, json=OK, headers=HEADERS_OK)
    client = make_client(usage_log=log)
    client.get_json(URL, purpose="test")  # 7999 + 1 = 8000 credits = $0.80: allowed
    with pytest.raises(BudgetStop):
        client.get_json(URL, purpose="test")
    assert len(mocked.calls) == 1


def test_yesterdays_spend_does_not_count(mocked, make_client, tmp_path):
    log = UsageLog(tmp_path / "data" / "usage_log.csv")
    seed_log(log, 9000, when=NOW - timedelta(days=1))
    mocked.get(URL, json=OK, headers=HEADERS_OK)
    payload, _ = make_client(usage_log=log).get_json(URL, purpose="test")
    assert payload == OK


def test_custom_cap(mocked, make_client):
    mocked.get(URL, json=OK, headers=HEADERS_OK)
    client = make_client(cap_usd=0.0002)
    client.get_json(URL, purpose="test")
    client.get_json(URL, purpose="test")
    with pytest.raises(BudgetStop):
        client.get_json(URL, purpose="test")


def test_server_reported_spend_also_stops(mocked, make_client):
    spent = dict(HEADERS_OK, **{"X-RateLimit-Remaining": "2000"})  # 8000 of 10000 used today
    mocked.get(URL, json=OK, headers=spent)
    client = make_client()
    client.get_json(URL, purpose="test")  # this page is returned and logged
    with pytest.raises(BudgetStop):
        client.get_json(URL, purpose="test")
    assert len(mocked.calls) == 1


def test_empty_key_is_refused(tmp_path):
    from commatlas.client import OpenAlexClient

    with pytest.raises(ValueError):
        OpenAlexClient("", UsageLog(tmp_path / "u.csv"), run_id="r")
