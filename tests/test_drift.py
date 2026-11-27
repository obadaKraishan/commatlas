"""The drift measurement: kinds of change, intervals, the draw, the rule, and the command on
invented works with mocked lookups (no network)."""

from __future__ import annotations

import csv
import json
import re
from collections import Counter

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import responses

from commatlas import drift
from commatlas.cli import main
from conftest import FAKE_KEY, HEADERS_OK

FREE = dict(HEADERS_OK, **{"X-RateLimit-Credits-Used": "0"})
LOOKUP = re.compile(r"https://api\.openalex\.org/works/W\d+\?select=.*")


def test_normalized_folds_case_punctuation_width_and_space():
    assert (
        drift.normalized("  The  \uff23\uff21\uff33\uff25, of\u2014\u201cquotes\u201d!\n")
        == "the case of quotes"
    )
    assert drift.normalized(None) is None


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("A study of news.", "A study of news.", None),
        (None, None, None),
        ("A study of news.", "a study of news", drift.FORMATTING),
        ("A study  of\tnews.", "A study of news.", drift.FORMATTING),
        ("news of a study", "a study of news", drift.WORD_ORDER),
        ("A study of news.", "A study of radio.", drift.DIFFERENT),
        ("A study of news.", "A study of news and radio.", drift.DIFFERENT),
        (None, "An abstract.", drift.ADDED_REMOVED),
        ("An abstract.", None, drift.ADDED_REMOVED),
    ],
)
def test_kind(old, new, expected):
    assert drift.kind(old, new) == expected


def test_wilson_known_values():
    low, high = drift.wilson(2, 10)
    assert round(low, 4) == 0.0567 and round(high, 4) == 0.5098  # 2 of 10: 6% to 51%
    assert drift.wilson(0, 0) == (None, None)
    low, high = drift.wilson(0, 200)
    assert low == 0.0 and 0 < high < 0.02


def test_allocate_is_proportional_and_sums_to_n():
    out = drift.allocate({2000: 10, 2010: 30, 2020: 60}, 7)
    assert sum(out.values()) == 7
    assert out == {2000: 1, 2010: 2, 2020: 4}
    with pytest.raises(ValueError):
        drift.allocate({2000: 1}, 2)


def test_draw_is_seeded_sorted_and_stratified():
    works = [(f"W{i}", 2000 + i % 3) for i in range(300)]
    a = drift.draw(works, 30, seed=1)
    assert a == drift.draw(list(reversed(works)), 30, seed=1)
    assert a == sorted(a) and len(set(a)) == 30
    years = Counter(2000 + int(w[1:]) % 3 for w in a)
    assert years == {2000: 10, 2001: 10, 2002: 10}
    assert a != drift.draw(works, 30, seed=2)


@pytest.mark.parametrize(
    ("pooled", "decision"),
    [
        ({drift.FORMATTING: 3, drift.DIFFERENT: 2}, drift.NORMALIZED),
        ({drift.FORMATTING: 2, drift.DIFFERENT: 2}, drift.PLAIN),
        ({drift.WORD_ORDER: 3, drift.FORMATTING: 1}, drift.STOP),
        ({drift.DIFFERENT: 1, drift.ADDED_REMOVED: 1}, drift.PLAIN),
        ({}, drift.PLAIN),
    ],
)
def test_rule(pooled, decision):
    assert drift.rule(pooled)["decision"] == decision


OLD = {
    "publication_year": 2025,
    "publication_date": "2025-03-01",
    "title": "An invented title",
    "abstract": "An invented abstract about invented things.",
    "updated_date": "2026-11-01T00:00:00",
}


def test_compare_statuses_and_kinds():
    same = {"id": "https://openalex.org/W1", "title": OLD["title"], "updated_date": "2026-11-20"}
    r = drift.compare("W1", OLD, same, OLD["abstract"])
    assert r["status"] == drift.SAME and r["updated_date_changed"] is True
    r = drift.compare("W1", OLD, {"id": "W1", "display_name": "AN INVENTED TITLE"}, None)
    assert r["status"] == drift.CHANGED
    assert r["title_kind"] == drift.FORMATTING and r["abstract_kind"] == drift.ADDED_REMOVED
    assert drift.compare("W1", OLD, {"id": "https://openalex.org/W9"}, None)["status"] == "merged"
    assert drift.compare("W1", OLD, None, None)["status"] == drift.NOT_FOUND
    assert "title" not in r and "abstract" not in r  # kinds only, never text


def test_summarize_pools_title_and_abstract_changes():
    records = [
        {"id": "W1", "year": 2025, "date": "2025-03-01", "status": "changed",
         "title_kind": drift.FORMATTING, "abstract_kind": drift.FORMATTING},
        {"id": "W2", "year": 2005, "date": "2005-01-01", "status": "changed",
         "title_kind": None, "abstract_kind": drift.DIFFERENT},
        {"id": "W3", "year": 2015, "date": "2015-01-01", "status": "same",
         "title_kind": None, "abstract_kind": None},
        {"id": "W4", "year": 2015, "date": "2015-01-01", "status": "merged"},
    ]  # fmt: skip
    s = drift.summarize(records, "2024-11-26")
    assert s["by_status"] == {"same": 1, "changed": 2, "merged": 1, "not_found": 0}
    assert s["read"] == 3 and s["changed"]["count"] == 2
    assert s["pooled_changes"]["changes"] == 3
    assert s["rule"]["decision"] == drift.NORMALIZED  # 2 of 3 are formatting
    assert s["works_with_both_changed"] == 1
    assert s["by_group_of_years"]["dated_from_2024-11-26"]["works"] == 1
    assert "W1" not in json.dumps(s)


# -- the command --------------------------------------------------------------------------------


@pytest.fixture
def tables(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", FAKE_KEY)
    monkeypatch.setattr("time.sleep", lambda s: None)
    data = tmp_path / "data"
    (data / "interim").mkdir(parents=True)
    rows = [
        {
            "id": f"W{i}",
            "publication_date": f"{2000 + i % 3}-01-01",
            "publication_year": 2000 + i % 3,
            "title": f"An invented title number {i}",
            "abstract": f"An invented abstract number {i}, about nothing at all.",
            "updated_date": "2026-11-01T00:00:00",
        }
        for i in range(1, 13)
    ]
    works = data / "interim" / "works.parquet"
    pq.write_table(pa.Table.from_pylist(rows), works)
    tags = data / "interim" / "tags.parquet"
    pq.write_table(pa.Table.from_pylist([{"id": r["id"]} for r in rows[:9]]), tags)
    return data, works, tags, {r["id"]: r for r in rows}


def inverted(text):
    index = {}
    for i, word in enumerate(text.split()):
        index.setdefault(word, []).append(i)
    return index


def answer(rows, how):
    def callback(request):
        wid = request.url.split("/works/")[1].split("?")[0]
        r = rows[wid]
        body = {"id": f"https://openalex.org/{wid}", "title": r["title"], "updated_date": "x"}
        text = how(wid, r["abstract"])
        if text == "404":
            return (404, FREE, json.dumps({"error": "not found"}))
        body["abstract_inverted_index"] = inverted(text) if text else None
        return (200, FREE, json.dumps(body))

    return callback


def run(data, works, tags, tmp_path, *extra):
    out = tmp_path / "drift.json"
    code = main(
        ["--data-dir", str(data), "drift", "--sample", "6", "--seed", "3", "--table", str(works),
         "--tags", str(tags), "--json", str(out), *extra]
    )  # fmt: skip
    return code, json.loads(out.read_text()) if out.exists() else None


def test_the_command_masks_ids_and_counts_kinds(tables, mocked, tmp_path, capsys):
    data, works, tags, rows = tables

    def how(wid, text):
        n = int(wid[1:])
        if n % 3 == 0:
            return text.upper()  # formatting only
        return text

    mocked.add_callback(responses.GET, LOOKUP, callback=answer(rows, how))
    code, result = run(data, works, tags, tmp_path)
    assert code == 0
    assert result["calls"] == 6 and result["credits"] == 0 and result["lookups"] == 6
    assert result["population"] == 9  # only the tagged works are drawn
    assert result["rule"]["decision"] == drift.NORMALIZED
    log = (data / "usage_log.csv").read_text()
    assert "W-masked" in log and not re.search(r"/works/W\d", log)
    printed = capsys.readouterr().out
    assert "invented" not in printed and not re.search(r"\bW\d+\b", printed)
    assert "invented" not in json.dumps(result) and not re.search(r"\bW\d+\b", json.dumps(result))
    detail = pq.read_table(data / "interim" / "drift" / "drift_3.parquet").to_pylist()
    assert len(detail) == 6 and "abstract" not in detail[0]


def test_word_order_stops_with_exit_5(tables, mocked, tmp_path):
    data, works, tags, rows = tables
    mocked.add_callback(
        responses.GET, LOOKUP, callback=answer(rows, lambda w, t: " ".join(reversed(t.split())))
    )
    code, result = run(data, works, tags, tmp_path)
    assert code == 5 and result["rule"]["decision"] == drift.STOP


def test_the_call_limit_and_its_ceiling(tables, mocked, tmp_path):
    data, works, tags, rows = tables
    mocked.add_callback(responses.GET, LOOKUP, callback=answer(rows, lambda w, t: "404"))
    code, result = run(data, works, tags, tmp_path, "--max-calls", "5")
    assert code == 0 and result["calls"] <= 5 and result["stopped"]
    assert result["by_status"]["not_found"] == result["lookups"] == 3  # 3 calls, room for 2 more
    assert main(["--data-dir", str(data), "drift", "--max-calls", "221"]) == 2


def test_the_usage_log_has_one_row_per_call(tables, mocked, tmp_path):
    data, works, tags, rows = tables
    mocked.add_callback(responses.GET, LOOKUP, callback=answer(rows, lambda w, t: t))
    run(data, works, tags, tmp_path)
    with (data / "usage_log.csv").open(newline="") as handle:
        logged = [r for r in csv.DictReader(handle) if r["purpose"] == "drift: one work"]
    assert len(logged) == 6 and {r["credits_used"] for r in logged} == {"0"}
