import json
import os
from urllib.parse import parse_qs, urlsplit

import pytest
import responses

from commatlas.client import HTTPStatusError
from commatlas.harvest import (
    RawDirUnavailable,
    add_params,
    date_filter,
    ensure_raw_dir,
    harvest_issns,
    works_query,
)
from commatlas.usage import UsageLog, build_record
from conftest import HEADERS_OK, page

ISSNS = ("0021-9916", "1460-2466")
BASE = "https://api.openalex.org/works"


def mock_pages(mocked, pages, status=200):
    """Register pages in order; each mocked call consumes one page."""
    for body in pages:
        mocked.add(responses.GET, BASE, json=body, headers=HEADERS_OK, status=status)


def run(make_client, tmp_path, **kwargs):
    client = make_client()
    result = harvest_issns(
        client,
        issn_l=ISSNS[0],
        name="Journal of Communication",
        issns=ISSNS,
        raw_dir=tmp_path / "raw",
        run_id="run1",
        year=2024,
        **kwargs,
    )
    return client, result


def test_query_uses_or_over_issns_and_the_year():
    url = works_query(ISSNS, year=2024).url
    assert "filter=primary_location.source.issn:0021-9916%7C1460-2466,publication_year:2024" in url


def test_date_filters():
    assert date_filter(from_date="2000-01-01", to_date="2026-11-10") == {
        "from_publication_date": "2000-01-01",
        "to_publication_date": "2026-11-10",
    }
    with pytest.raises(ValueError):
        date_filter(year=2024, from_date="2000-01-01")


def test_too_many_issns_and_no_issns_are_refused():
    with pytest.raises(ValueError):
        works_query([])
    with pytest.raises(ValueError):
        works_query([f"0000-{i:04d}" for i in range(101)])


def test_add_params_keeps_the_cursor_star():
    assert add_params("https://x/works?filter=a", per_page=100, cursor="*") == (
        "https://x/works?filter=a&per_page=100&cursor=*"
    )
    assert add_params("https://x/sources", per_page=1) == "https://x/sources?per_page=1"


def test_cursor_paging_writes_every_work_and_a_complete_manifest(mocked, make_client, tmp_path):
    mock_pages(
        mocked,
        [
            page([{"id": "W1"}, {"id": "W2"}], "c2", 5),
            page([{"id": "W3"}, {"id": "W4"}], "c3", 5),
            page([{"id": "W5"}], "c4", 5),
            page([], None, 5),
        ],
    )
    client, result = run(make_client, tmp_path, per_page=2)
    assert (result.pages, result.works, result.unique_ids, result.meta_count) == (4, 5, 5, 5)
    assert result.complete and result.stop_reason == "" and result.next_cursor is None
    assert result.credits == 4 and result.cost_usd == 0.0004
    out = tmp_path / "raw" / "works" / "0021-9916"
    lines = (out / "run1.jsonl").read_text().splitlines()
    assert [json.loads(line)["id"] for line in lines] == ["W1", "W2", "W3", "W4", "W5"]
    manifest = json.loads((out / "run1.manifest.json").read_text())
    assert manifest["complete"] is True and manifest["works"] == 5
    assert len(manifest["jsonl_sha256"]) == 64
    assert manifest["versions"]["pyalex"].startswith("0.21")
    cursors = [parse_qs(urlsplit(c.request.url).query)["cursor"][0] for c in mocked.calls]
    assert cursors == ["*", "c2", "c3", "c4"]
    first = parse_qs(urlsplit(mocked.calls[0].request.url).query)
    assert first["per_page"] == ["2"]
    assert first["filter"] == [
        "primary_location.source.issn:0021-9916|1460-2466,publication_year:2024"
    ]
    assert len(client.usage.rows()) == 4


def test_null_cursor_ends_the_harvest(mocked, make_client, tmp_path):
    mock_pages(mocked, [page([{"id": "W1"}], None, 1)])
    _, result = run(make_client, tmp_path)
    assert result.complete and result.pages == 1 and len(mocked.calls) == 1


def test_default_page_size_is_100(mocked, make_client, tmp_path):
    mock_pages(mocked, [page([], None, 0)])
    _, result = run(make_client, tmp_path)
    assert parse_qs(urlsplit(mocked.calls[0].request.url).query)["per_page"] == ["100"]
    assert result.complete and result.works == 0


def test_page_size_is_bounded(make_client, tmp_path):
    with pytest.raises(ValueError):
        run(make_client, tmp_path, per_page=201)


def test_budget_stop_leaves_a_partial_manifest(mocked, make_client, tmp_path):
    spent = dict(HEADERS_OK, **{"X-RateLimit-Remaining": "2000"})  # 8000 credits used today
    mocked.add(responses.GET, BASE, json=page([{"id": "W1"}], "c2", 3), headers=spent)
    _, result = run(make_client, tmp_path)
    assert not result.complete and result.stopped
    assert "cap" in result.stop_reason
    assert (result.pages, result.works, result.next_cursor) == (1, 1, "c2")
    manifest = json.loads((tmp_path / "raw/works/0021-9916/run1.manifest.json").read_text())
    assert manifest["complete"] is False and manifest["next_cursor"] == "c2"
    assert len(mocked.calls) == 1


def test_cap_already_reached_makes_no_request(mocked, make_client, tmp_path):
    log = UsageLog(tmp_path / "data" / "usage_log.csv")
    log.append(
        build_record(
            url="u",
            status=200,
            headers={"X-RateLimit-Credits-Used": "8000"},
            payload=None,
            run_id="r",
            purpose="p",
            attempt=1,
            elapsed_s=0,
            now=__import__("conftest").NOW,
        )
    )
    client = make_client(usage_log=log)
    result = harvest_issns(
        client,
        issn_l=ISSNS[0],
        name="JoC",
        issns=ISSNS,
        raw_dir=tmp_path / "raw",
        run_id="run2",
        year=2024,
    )
    assert result.stopped and result.pages == 0 and len(mocked.calls) == 0


def test_max_pages_stops_cleanly(mocked, make_client, tmp_path):
    mock_pages(mocked, [page([{"id": "W1"}], "c2", 9), page([{"id": "W2"}], "c3", 9)])
    _, result = run(make_client, tmp_path, max_pages=1)
    assert not result.complete and result.stop_reason == "stopped after max_pages=1"
    assert len(mocked.calls) == 1


def test_http_error_is_recorded_then_raised(mocked, make_client, tmp_path):
    mocked.add(responses.GET, BASE, status=400, json={"error": "Invalid query parameters"})
    with pytest.raises(HTTPStatusError):
        run(make_client, tmp_path)
    manifest = json.loads((tmp_path / "raw/works/0021-9916/run1.manifest.json").read_text())
    assert manifest["complete"] is False and manifest["stop_reason"].startswith("error:")


def test_raw_files_are_never_overwritten(mocked, make_client, tmp_path):
    mock_pages(mocked, [page([], None, 0), page([], None, 0)])
    run(make_client, tmp_path)
    with pytest.raises(FileExistsError):
        run(make_client, tmp_path)


def test_dangling_raw_symlink_is_refused(tmp_path):
    link = tmp_path / "raw"
    os.symlink(tmp_path / "unmounted-drive" / "raw", link)
    with pytest.raises(RawDirUnavailable, match="Mount the data drive"):
        ensure_raw_dir(link)


def test_raw_symlink_to_a_real_directory_is_used(tmp_path):
    target = tmp_path / "drive" / "raw"
    target.mkdir(parents=True)
    link = tmp_path / "raw"
    os.symlink(target, link)
    assert ensure_raw_dir(link) == link
