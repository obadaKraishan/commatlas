import gzip
import hashlib
import json
import os
from urllib.parse import parse_qs, urlsplit

import pytest
import responses

from commatlas.client import BudgetStop, HTTPStatusError
from commatlas.harvest import (
    RawDirUnavailable,
    add_params,
    check_manifest,
    date_filter,
    ensure_raw_dir,
    harvest_issns,
    is_complete,
    iter_works,
    latest_manifest,
    read_manifests,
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
    raw = (out / "run1.jsonl.gz").read_bytes()
    lines = gzip.decompress(raw).decode().splitlines()
    assert [json.loads(line)["id"] for line in lines] == ["W1", "W2", "W3", "W4", "W5"]
    manifest = json.loads((out / "run1.manifest.json").read_text())
    assert manifest["complete"] is True and manifest["works"] == 5
    assert manifest["jsonl"] == "run1.jsonl.gz" and manifest["compression"] == "gzip"
    assert manifest["jsonl_sha256"] == hashlib.sha256(raw).hexdigest()
    assert manifest["bytes_gz"] == len(raw)
    assert manifest["bytes_uncompressed"] == len(gzip.decompress(raw))
    assert manifest["dates"] == {"publication_year": 2024}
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
    assert "cap" in result.stop_reason and result.stop_kind == "budget"
    assert (result.pages, result.works, result.next_cursor) == (1, 1, "c2")
    manifest = json.loads((tmp_path / "raw/works/0021-9916/run1.manifest.json").read_text())
    assert manifest["complete"] is False and manifest["next_cursor"] == "c2"
    assert len(mocked.calls) == 1
    # the stopped file is a whole gzip stream that reads up to the last page
    assert [w["id"] for w in iter_works(tmp_path / "raw/works/0021-9916/run1.jsonl.gz")] == ["W1"]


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
    with pytest.raises(BudgetStop):
        harvest_issns(
            client,
            issn_l=ISSNS[0],
            name="JoC",
            issns=ISSNS,
            raw_dir=tmp_path / "raw",
            run_id="run2",
            year=2024,
        )
    assert len(mocked.calls) == 0
    assert not (tmp_path / "raw" / "works").exists()  # nothing is written


def test_max_pages_stops_cleanly(mocked, make_client, tmp_path):
    mock_pages(mocked, [page([{"id": "W1"}], "c2", 9), page([{"id": "W2"}], "c3", 9)])
    _, result = run(make_client, tmp_path, max_pages=1)
    assert not result.complete and result.stop_reason == "stopped after max_pages=1"
    assert result.stop_kind == "max_pages"
    assert len(mocked.calls) == 1


def test_http_error_is_recorded_then_raised(mocked, make_client, tmp_path):
    mocked.add(responses.GET, BASE, status=400, json={"error": "Invalid query parameters"})
    with pytest.raises(HTTPStatusError):
        run(make_client, tmp_path)
    manifest = json.loads((tmp_path / "raw/works/0021-9916/run1.manifest.json").read_text())
    assert manifest["complete"] is False and manifest["stop_reason"].startswith("error:")
    assert manifest["stop_kind"] == "error"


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


def test_latest_manifest_is_per_query_and_newest_first(mocked, make_client, tmp_path):
    mock_pages(mocked, [page([{"id": "W1"}], None, 1)] * 3)
    client = make_client()
    raw = tmp_path / "raw"
    common = {"issn_l": ISSNS[0], "name": "JoC", "issns": ISSNS, "raw_dir": raw}
    harvest_issns(client, run_id="20261111T100000Z-harvest", year=2024, **common)
    harvest_issns(client, run_id="20261111T110000Z-harvest", from_date="2000-01-01", **common)
    harvest_issns(client, run_id="20261111T120000Z-harvest", year=2024, **common)
    out = raw / "works" / ISSNS[0]
    assert len(read_manifests(out)) == 3
    by_year = latest_manifest(out, works_query(ISSNS, year=2024).url)
    assert by_year["run_id"] == "20261111T120000Z-harvest"
    since = latest_manifest(out, works_query(ISSNS, from_date="2000-01-01").url)
    assert since["run_id"] == "20261111T110000Z-harvest"
    assert latest_manifest(out, works_query(ISSNS, year=1999).url) is None
    assert latest_manifest(tmp_path / "nowhere", "x") is None


def test_is_complete_needs_the_file_with_its_size(mocked, make_client, tmp_path):
    mock_pages(mocked, [page([{"id": "W1"}], None, 1)])
    _, result = run(make_client, tmp_path)
    out = tmp_path / "raw" / "works" / ISSNS[0]
    manifest = latest_manifest(out, result.query_url)
    assert is_complete(manifest, out)
    assert not is_complete(dict(manifest, complete=False), out)
    assert not is_complete(dict(manifest, bytes_gz=1), out)
    assert not is_complete(None, out)
    (out / "run1.jsonl.gz").unlink()
    assert not is_complete(manifest, out)


def test_check_manifest_passes_a_good_harvest_and_names_each_problem(mocked, make_client, tmp_path):
    mock_pages(mocked, [page([{"id": "W1"}, {"id": "W2"}], None, 2)])
    _, result = run(make_client, tmp_path)
    out = tmp_path / "raw" / "works" / ISSNS[0]
    good = latest_manifest(out, result.query_url)
    assert check_manifest(good, out, deep=True) == []
    assert check_manifest(None, out) == ["no harvest for this query"]
    bad = dict(good, complete=False, stop_reason="budget", meta_count=3, unique_ids=1)
    problems = check_manifest(bad, out)
    assert "incomplete (budget)" in problems
    assert "works 2 != meta.count 3" in problems
    assert "unique ids 1 != works 2" in problems
    assert check_manifest(dict(good, jsonl_sha256="0" * 64), out) == [
        "the SHA-256 does not match the manifest"
    ]
    deep = check_manifest(dict(good, works=3, meta_count=3, unique_ids=3), out, deep=True)
    assert "the file has 2 lines, the manifest 3 works" in deep
    assert check_manifest(dict(good, jsonl="gone.jsonl.gz"), out)[-1].endswith("is missing")


def test_check_manifest_finds_repeated_ids_and_a_truncated_file(mocked, make_client, tmp_path):
    mock_pages(mocked, [page([{"id": "W1"}, {"id": "W1"}], None, 2)])
    _, result = run(make_client, tmp_path)
    out = tmp_path / "raw" / "works" / ISSNS[0]
    manifest = latest_manifest(out, result.query_url)
    assert "unique ids 1 != works 2" in check_manifest(manifest, out)
    assert "the file has 1 repeated ids" in check_manifest(manifest, out, deep=True)
    path = out / "run1.jsonl.gz"
    path.write_bytes(path.read_bytes()[:-12])  # drop the gzip trailer
    truncated = dict(manifest, bytes_gz=path.stat().st_size)
    assert check_manifest(truncated, out, deep=True)[-1].startswith("the run file cannot be read")


def test_plain_jsonl_runs_from_s1_can_be_read(tmp_path):
    path = tmp_path / "old.jsonl"
    path.write_text('{"id": "W1"}\n\n{"id": "W2"}\n')
    assert [w["id"] for w in iter_works(path)] == ["W1", "W2"]


def test_the_logged_url_masks_every_cursor_after_the_first():
    from commatlas.harvest import MASKED_CURSOR, add_params, logged_url

    first = "https://api.openalex.org/works?filter=x&per_page=100&cursor=*"
    assert logged_url(first, "*") == first
    later = "https://api.openalex.org/works?filter=x&per_page=100&cursor=IlsnLUluZ"
    assert logged_url(later, "IlsnLUluZ").endswith(f"cursor={MASKED_CURSOR}")
    # a cursor with base64 padding is percent-encoded in the URL, and is masked all the same
    padded = "IlsxNjk4NzY1NDMyLCAnaHR0cHM6Ly9vcGVuYWxleC5vcmcvVzEnXSI="
    url = add_params("https://api.openalex.org/works?filter=x", per_page=100, cursor=padded)
    assert "%3D" in url and padded not in url
    shown = logged_url(url, padded)
    assert shown == f"https://api.openalex.org/works?filter=x&per_page=100&cursor={MASKED_CURSOR}"
