"""The monthly update on invented works: the store, every stage of a run, the stop rule, the
changes table, the pack and its release check. OpenAlex is mocked and the tagger is a fake:
no network, no model."""

from __future__ import annotations

import csv
import json
import re
from datetime import date
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import responses

from commatlas import fields, monthly
from commatlas.cli import main
from commatlas.codestore import CodeStore, StoreError, input_key, seed
from commatlas.config import Paths
from commatlas.journals import write_journals
from commatlas.normalize import SCHEMA
from conftest import FAKE_COMMIT, FAKE_KEY, HEADERS_OK
from release_data import ROOT, _write_long, internal_work, journal, tag

FREE = dict(HEADERS_OK, **{"X-RateLimit-Credits-Used": "0"})
RUN_DATE = date(2026, 12, 12)
NAMES = [
    "primary_topic",
    "secondary_topic_1",
    "secondary_topic_2",
    "empirical",
    "primary_method",
    "method_survey",
    "method_experiment",
    "method_manual_content_analysis",
    "method_computational",
    "method_interviews_focus_groups",
    "method_ethnography_observation",
    "method_case_study",
    "method_rhetorical_critical_textual",
    "method_meta_analysis_review",
    "method_secondary_archival",
    "method_other",
]


def test_months_back_and_the_window():
    assert monthly.months_back(date(2026, 11, 26), 24) == date(2024, 11, 26)
    assert monthly.months_back(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert monthly.months_back(date(2028, 2, 29), 24) == date(2026, 2, 28)
    assert monthly.window(date(2026, 11, 26)) == ("2024-11-26", "2026-11-26")


def test_next_version():
    assert monthly.next_version("1.0.0", True) == "1.1.0"
    assert monthly.next_version("1.1.0", False) == "1.1.1"
    assert monthly.next_version("1.1.3", False) == "1.1.4"


def test_slice_size_keeps_two_slices_under_the_cap():
    assert monthly.slice_size(3.0, 0.0035, 0.021) == 422
    assert monthly.slice_size(100.0, 0.0035, 0.021) == 10_000
    with pytest.raises(monthly.MonthlyStop):
        monthly.slice_size(0.01, 0.0035, 0.021)


def test_text_change_kinds_and_word_counts():
    row = monthly.text_change("1.1.0", "1.0.0", "W1", "abstract", "a b c", "a b d e")
    assert row["detail"] == "different_words" and (row["words_added"], row["words_removed"]) == (
        2,
        1,
    )
    assert monthly.text_change("1.1.0", "1.0.0", "W1", "title", "A b.", "a b")["detail"] == (
        "formatting"
    )
    assert monthly.text_change("1.1.0", "1.0.0", "W1", "abstract", None, "x")["detail"] == "added"
    assert monthly.text_change("1.1.0", "1.0.0", "W1", "abstract", "x", None)["detail"] == (
        "removed"
    )
    assert monthly.text_change("1.1.0", "1.0.0", "W1", "title", "same", "same") is None


def test_a_new_updated_date_alone_is_not_a_change():
    def row(wid, updated, **changes):
        r = {"id": wid, "updated_date": updated, "title": f"Title {wid}", "abstract": "a b c"}
        r.update({name: None for name in monthly.FIELDS_CHECKED}, excluded=False)
        r.update(changes)
        return r

    old = {w: row(w, "2026-11-01") for w in ("W1", "W2", "W3")}
    new = {
        "W1": row("W1", "2026-12-01"),  # only its updated_date moved
        "W2": row("W2", "2026-12-01", abstract="a b d"),  # moved, and a changed abstract
        "W3": row("W3", "2026-11-01", type="article"),  # a changed field, the same date
    }
    rows = monthly.diff_rows("1.1.0", "1.0.0", old, new, {})
    assert [(r["id"], r["kind"]) for r in rows] == [("W2", "abstract"), ("W3", "field")]
    assert "updated_date" not in {code for code, _ in fields.CHANGE_KINDS}
    assert monthly.updated_date_counts(old, new, rows) == {
        "updated_date": 2,
        "updated_date_only": 1,
    }


def test_the_harvest_dates_come_from_the_manifests():
    def run(check):
        return SimpleNamespace(record={"stages": {"check": check}, "run_date": "2026-11-26"})

    one_day = {"first_utc": "2026-11-27T00:24:40Z", "last_utc": "2026-11-27T00:48:59Z"}
    two_days = {"first_utc": "2026-11-26T23:50:00Z", "last_utc": "2026-11-27T00:10:00Z"}
    assert monthly.harvest_when(run(one_day)) == "on 2026-11-27 (UTC)"
    assert monthly.harvest_when(run(two_days)) == "from 2026-11-26 to 2026-11-27 (UTC)"
    assert monthly.harvest_when(run({})) == "in the run of 2026-11-26"


def test_the_store_keeps_one_row_per_work_and_key(tmp_path):
    works = tmp_path / "works.parquet"
    rows = [internal_work("W1"), internal_work("W2")]
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), works)
    tags = tmp_path / "tags.parquet"
    pq.write_table(pa.Table.from_pylist([tag("W1"), tag("W2")]), tags)
    store = CodeStore(tmp_path / "codes", NAMES)
    assert seed(store, tags, works) == {"works": 2, "added": 2}
    with pytest.raises(StoreError):
        seed(store, tags, works)
    key = input_key(rows[0]["title"], rows[0]["abstract"])
    held = store.keys()
    assert ("W1", key) in held
    plain = {"W1": "p" * 64}
    assert store.add("again", [tag("W1")], {"W1": key}, plain) == 0  # the same work and text
    assert store.add("new-text", [tag("W1")], {"W1": "f" * 64}, plain) == 1
    with pytest.raises(StoreError):
        store.add("new-text", [tag("W1")], {"W1": "e" * 64}, plain)
    assert set(store.lookup({"W1": key, "W2": "0" * 64})) == {"W1"}


# -- an invented store and a run ----------------------------------------------------------------


def work_json(wid, title, abstract, *, day="2025-06-01", typ="article", issn="0021-9916",
              source="S1", updated="2026-12-01T00:00:00"):  # fmt: skip
    index = {}
    for i, word in enumerate((abstract or "").split()):
        index.setdefault(word, []).append(i)
    return {
        "id": f"https://openalex.org/{wid}",
        "doi": f"https://doi.org/10.9999/{wid.lower()}",
        "title": title,
        "display_name": title,
        "publication_date": day,
        "publication_year": int(day[:4]),
        "type": typ,
        "language": "en",
        "primary_location": {
            "source": {
                "id": f"https://openalex.org/{source}",
                "display_name": "Journal A",
                "issn_l": issn,
                "issn": [issn],
            },
            "license": None,
            "landing_page_url": f"https://example.org/{wid}",
        },
        "abstract_inverted_index": index or None,
        "updated_date": updated,
        "authorships": [],
        "open_access": {"is_oa": False, "oa_status": "closed"},
        "primary_topic": None,
        "cited_by_count": 1,
    }


TEXT = "An invented abstract of work {} about invented things in invented journals."


@pytest.fixture
def world(tmp_path, monkeypatch):
    """The base version (1.0.0) of six invented works with codes, the journals, the gold files
    and the results the build reads."""
    monkeypatch.setenv("OPENALEX_API_KEY", FAKE_KEY)
    monkeypatch.setattr("time.sleep", lambda s: None)
    data = tmp_path / "data"
    (data / "interim" / "gold").mkdir(parents=True)
    results = tmp_path / "results"
    results.mkdir()
    in_window = date(2025, 6, 1)
    base = [
        internal_work(w, publication_date=in_window, publication_year=2025, abstract=TEXT.format(w))
        for w in ("W1", "W2", "W3", "W4", "W6")
    ]
    base.append(internal_work("W5", abstract=TEXT.format("W5")))  # 2020, outside the window
    base.append(internal_work("W7", excluded=True, exclusion_rule="jmle_before_2009"))
    pq.write_table(pa.Table.from_pylist(base, schema=SCHEMA), data / "interim" / "works.parquet")
    tags = [tag(w) for w in ("W1", "W2", "W3", "W4", "W5", "W6")]
    tdir = data / "interim" / "tags" / "population-v1"
    tdir.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(tags), tdir / "population_v1_tags.parquet")
    write_journals(
        data / "journals.csv",
        [journal("Journal A", "0021-9916", "S1", origin="seed", association="ICA")],
    )
    with (data / "exclusions.csv").open("w", newline="", encoding="utf-8") as handle:
        w = csv.writer(handle)
        w.writerow(["work_id", "source_id", "rule", "reason"])
        w.writerow(["W7", "", "jmle_before_2009", "dated before the journal began"])
    for name in ("release_tags_v1.json", "population_v1_repeatability.json"):
        (results / name).write_text((ROOT / "results" / name).read_text(encoding="utf-8"))
    (results / "population_v1_summary.json").write_text(json.dumps({"works": 6, "codes": {}}))
    (results / "language_names.json").write_text(json.dumps({"known_languages": ["en", "es"]}))
    gold = data / "interim" / "gold"
    (gold / "gold_v2_compared_ids.txt").write_text("# invented\nW5\n")
    from commatlas import fields

    long = [("primary_topic", "political"), ("empirical", "empirical"), ("primary_method", "")]
    long += [(f, "absent") for f in fields.RELEASED_FLAGS if f != "method_existing_data"]
    _write_long(
        gold / "gold_v2_agreed.csv",
        [{"unit": "W5", "coder": "gold", "variable": v, "value": x} for v, x in long],
    )
    _write_long(
        gold / "gold_v2_agreed_topics.csv",
        [
            {"unit": "W5", "coder": "gold", "variable": t, "value": "absent"}
            for t in fields.TOPIC_COLUMNS
        ],
    )
    _write_long(gold / "gold_v2_agreed_method_existing_data.csv",
                [{"unit": "W5", "coder": "gold", "variable": "method_existing_data",
                  "value": "absent"}])  # fmt: skip
    paths = Paths(data)
    store = monthly.Store(tmp_path / "store")
    codes = CodeStore(store.codes_dir, NAMES)
    monthly.init(
        store,
        codes,
        works=data / "interim" / "works.parquet",
        exclusions=data / "exclusions.csv",
        tags=tdir / "population_v1_tags.parquet",
    )
    return paths, store, codes


PULL = [
    work_json("W1", "An invented title for W1", TEXT.format("W1") + " With new words."),
    work_json("W2", "An invented title for W2", TEXT.format("W2")),
    work_json("W6", "An invented title for W6", None),
    work_json("W11", "A new invented title", TEXT.format("W11"), day="2026-12-01"),
    work_json("W12", "An invented editorial", None, typ="editorial", day="2026-12-02"),
]


def answer(request):
    url = request.url
    if "group_by=" in url:
        body = {"meta": {"count": 1, "next_cursor": None},
                "group_by": [{"key": "https://openalex.org/S1", "key_display_name": "A",
                              "count": len(PULL)}]}  # fmt: skip
        return (200, HEADERS_OK, json.dumps(body))
    m = re.search(r"/works/(W\d+)", url)
    if m:
        wid = m.group(1)
        if wid == "W3":
            return (404, FREE, json.dumps({"error": "not found"}))
        if wid == "W4":
            return (200, FREE, json.dumps(work_json("W40", "Merged", TEXT.format("W40"))))
        raise AssertionError("an unexpected lookup")
    if "cursor=*" in url:
        body = {"meta": {"count": len(PULL), "next_cursor": "abc"}, "results": PULL[:3]}
    else:
        body = {"meta": {"count": len(PULL), "next_cursor": None}, "results": PULL[3:]}
    return (200, HEADERS_OK, json.dumps(body))


class FakeTagger:
    """Codes every slice at once, at a fixed cost a work."""

    def __init__(self, fail=None, cost=0.0003, reserve=(0.0035, 0.021)):
        self.done: dict[str, dict] = {}
        self.ids: dict[str, list[str]] = {}
        self.fail = fail or set()
        self.cost, self.per_work = cost, reserve

    def reserve(self, ids):
        return self.per_work

    def plan(self, number, run_id, ids):
        self.ids[run_id] = list(ids)
        limit = self.per_work[0] * len(ids) + self.per_work[1]
        return {"slice": number, "works": len(ids), "cost_limit": limit, "call_limit": 10}

    def run(self, row):
        if row["run_id"] in self.fail:
            self.done[row["run_id"]] = {"complete": False, "cost": 0.0, "stopped": "backend"}
            return 3
        n = len(self.ids[row["run_id"]])
        self.done[row["run_id"]] = {
            "complete": True, "works": n, "cost": self.cost * n, "hit_rate": 1.0,
            "missing_codes": 0, "started_utc": "2026-12-12T10:00:00Z",
            "ended_utc": "2026-12-12T10:10:00Z",
        }  # fmt: skip
        return 0

    def record(self, run_id):
        return self.done.get(run_id)

    def rows(self, number, run_id):
        return [tag(w, run_id=run_id, slice=number) for w in self.ids[run_id]]


class FakeLanguage:
    def __call__(self, text):
        return "en", 1.0


def run_month(
    paths, store, codes, tagger, *, cap=3.0, until=None, mocked=None, day=RUN_DATE, plan_only=False
):
    from commatlas.client import OpenAlexClient
    from commatlas.usage import UsageLog

    run = monthly.Run(store, paths, day, log=lambda line: None)
    run.load_or_start(tag_cap=cap)

    def client(purpose):
        return OpenAlexClient(
            FAKE_KEY, UsageLog(paths.usage_log), run_id=f"{day:%Y%m%d}T100000Z-monthly-{purpose}"
        )

    monthly.run_stages(
        run,
        journals=__import__("commatlas.journals", fromlist=["load_journals"]).load_journals(
            paths.journals
        ),
        codes=codes,
        client=client,
        method_b=FakeLanguage,
        known=["en", "es"],
        tagger=(lambda: tagger) if tagger else None,
        root=ROOT,
        tag_cap=cap,
        until=until,
        plan_only=plan_only,
    )
    return run


def test_a_whole_run(world, mocked, monkeypatch):
    from commatlas import citation

    # a version without a Zenodo record of its own (the invented 1.1.0 is not the real one)
    monkeypatch.delitem(citation.VERSION_DOIS, "1.1.0", raising=False)
    paths, store, codes = world
    mocked.add_callback(
        responses.GET, re.compile(r"https://api\.openalex\.org/.*"), callback=answer
    )
    tagger = FakeTagger()
    run = run_month(paths, store, codes, tagger)
    s = run.record["stages"]
    assert run.record["version"] == "1.1.0" and run.record["base_version"] == "1.0.0"
    assert run.record["window"] == {"from": "2024-12-12", "to": "2026-12-12"}
    assert s["harvest"]["works"] == 5 and s["check"]["works"] == 5
    assert {k: v for k, v in s["returned"].items() if k != "done_utc"} == {
        "not_returned": 2,
        "lookups": 2,
        "deleted": 1,
        "merged": 1,
    }
    assert s["merge"]["works"] == 9  # 7 base, W11 and W12 new
    kinds = s["diff"]["works_by_kind"]
    assert kinds["new"] == 2 and kinds["not_returned"] == 2 and kinds["abstract"] == 2
    assert "updated_date" not in kinds  # W1, W2 and W6 moved; W2 has no other change
    assert (s["diff"]["updated_date"], s["diff"]["updated_date_only"]) == (3, 1)
    assert s["diff"]["by_detail"]["abstract:removed"] == 1
    assert s["diff"]["different_words_by_size"] == {"abstract:3_to_10": 1}
    assert s["select"]["selected"] == 2
    assert s["select"]["selected_by_kind"] == {"changed": 1, "new": 1}
    assert s["tag"]["works"] == 2 and s["tag"]["pending"] == 0
    b = s["build"]
    assert b["release_check"] == "passes" and b["works"] == 8 and b["tagged"] == 5
    # the pack
    out = store.releases / "1.1.0"
    works = {r["id"]: r for r in pq.read_table(out / "works.parquet").to_pylist()}
    # merged, moved and deleted records leave the tagging population, their codes dropped
    assert works["W3"]["record_status"] == "deleted" and works["W3"]["tagged"] == 0
    assert works["W3"]["untagged_reasons"] == ["record_not_current"]
    assert works["W4"]["record_status"] == "merged" and works["W4"]["merged_into"] == "W40"
    assert works["W4"]["tagged"] == 0
    # a work that lost only its abstract keeps its codes, marked
    w6 = works["W6"]
    assert w6["tagged"] == 1 and w6["untagged_reasons"] == [] and w6["has_abstract"] == 0
    assert w6["codes_kept_reasons"] == ["no_abstract"] and w6["codes_from_version"] == "1.0.0"
    assert w6["primary_topic"] == "political"
    assert works["W11"]["tagged"] == 1 and works["W1"]["tag_run_id"].startswith("monthly-20261212")
    assert works["W2"]["tag_run_id"] == "population-v1-claude-haiku-5-5-s01"
    assert [works[w]["codes_from_version"] for w in ("W1", "W2", "W5", "W11")] == [
        "1.1.0",
        "1.0.0",
        "1.0.0",
        "1.1.0",
    ]
    assert all(works[w]["codes_kept_reasons"] == [] for w in ("W1", "W2", "W5", "W11"))
    changes = pq.read_table(out / "changes.parquet").to_pylist()
    by = {(r["id"], r["kind"]) for r in changes}
    assert ("W1", "retagged") in by and ("W11", "new") in by
    assert ("W6", "untagged") not in by and ("W6", "abstract") in by  # the removal is recorded
    untagged = {r["id"]: r["detail"] for r in changes if r["kind"] == "untagged"}
    assert untagged == {"W3": "record_not_current", "W4": "record_not_current"}
    assert s["build"]["measured"]["tagged"] == 5
    retag = next(r for r in changes if r["kind"] == "retagged")
    assert retag["old_primary_topic"] == "political" and retag["old_method_survey"] == 1
    assert all(r["version"] == "1.1.0" and r["previous_version"] == "1.0.0" for r in changes)
    manifest = json.loads((out / "manifest.json").read_text())
    assert "changes" in manifest["configs"] and manifest["previous_version"] == "1.0.0"
    assert manifest["commit"] == FAKE_COMMIT and run.record["commits"] == [FAKE_COMMIT]
    # the harvest dates are the manifests' UTC days, not the run's date (2026-12-12 here)
    day = s["check"]["first_utc"][:10]
    assert s["check"]["last_utc"][:10] == day
    assert manifest["harvest"].endswith(f"to 2026-12-12 again on {day} (UTC)")
    card = (out / "README.md").read_text()
    assert f"were pulled again from OpenAlex on {day} (UTC)" in card
    assert "Version 1.1.0** updates version 1.0.0" in card
    assert "A new `updated_date` alone is not a change" in card
    assert not any(r["kind"] == "updated_date" for r in changes)
    assert "with a changed `updated_date`" not in card
    assert "zenodo.24564817" in card and "has no Zenodo record of its own" in card
    # the inputs beside the pack, and the release check through the command
    assert (store.releases / "1.1.0-inputs.json").exists()
    assert main(["--data-dir", str(paths.data), "release", "check", "--version", "1.1.0",
                 "--pack-root", str(store.releases)]) == 0  # fmt: skip
    # the usage log holds no work id
    log = paths.usage_log.read_text()
    assert "W-masked" in log and "cursor=masked" in log and not re.search(r"/works/W\d", log)
    # the state: built, not delivered; a second run of the same date has nothing left to do
    state = store.state()
    assert [v["version"] for v in state["versions"]] == ["1.0.0", "1.1.0"]
    assert state["versions"][-1]["delivered"] is False
    again = run_month(paths, store, codes, tagger)
    assert again.record["stages"] == s
    report = monthly.report(run.record)
    assert "1.1.0" in report and not re.search(r"\bW\d+\b", report)
    assert "`updated_date` moved for 3 works (1 with no other change); not a change" in report


def test_the_cap_leaves_works_pending(world, mocked):
    paths, store, codes = world
    mocked.add_callback(
        responses.GET, re.compile(r"https://api\.openalex\.org/.*"), callback=answer
    )
    run = run_month(paths, store, codes, None)
    s = run.record["stages"]
    assert {k: v for k, v in s["tag"].items() if k != "done_utc"} == {
        "works": 0,
        "slices": 0,
        "spent": 0.0,
        "stopped": "no cap",
        "pending": 2,
    }
    out = store.releases / "1.1.0"
    works = {r["id"]: r for r in pq.read_table(out / "works.parquet").to_pylist()}
    assert works["W11"]["untagged_reasons"] == ["tags_pending"] and works["W11"]["tagged"] == 0
    assert works["W1"]["untagged_reasons"] == ["tags_pending"]
    changes = pq.read_table(out / "changes.parquet").to_pylist()
    w1 = {r["kind"]: r for r in changes if r["id"] == "W1"}
    assert w1["untagged"]["detail"] == "tags_pending" and w1["untagged"]["old_empirical"]
    assert s["build"]["pending"] == 2
    card = (out / "README.md").read_text()
    assert "2 works wait for a later version" in card


def test_an_unfinished_slice_stops_and_resumes(world, mocked):
    paths, store, codes = world
    mocked.add_callback(
        responses.GET, re.compile(r"https://api\.openalex\.org/.*"), callback=answer
    )
    tagger = FakeTagger(fail={"monthly-20261212-claude-haiku-5-5-s01"})
    with pytest.raises(monthly.MonthlyStop, match="did not finish"):
        run_month(paths, store, codes, tagger)
    tagger.fail = set()
    tagger.done.clear()
    run = run_month(paths, store, codes, tagger)
    assert run.record["stages"]["tag"]["works"] == 2
    assert run.record["stages"]["build"]["release_check"] == "passes"


def test_the_projection_stops_before_a_slice(world, mocked):
    paths, store, codes = world
    mocked.add_callback(
        responses.GET, re.compile(r"https://api\.openalex\.org/.*"), callback=answer
    )
    # one work a slice (a reserve of $1.40 under half the $3 cap), and $2 a work spent: after
    # the first slice the projection is $4, past the cap
    tagger = FakeTagger(cost=2.0, reserve=(1.4, 0.0))
    run = run_month(paths, store, codes, tagger, cap=3.0)
    t = run.record["stages"]["tag"]
    assert t["works"] == 1 and t["pending"] == 1 and "projection" in t["stopped"]
    assert run.record["stages"]["build"]["pending"] == 1


def test_the_cap_guard_stops_before_a_slice(world, mocked):
    paths, store, codes = world
    mocked.add_callback(
        responses.GET, re.compile(r"https://api\.openalex\.org/.*"), callback=answer
    )
    tagger = FakeTagger(cost=0.0, reserve=(1.4, 0.0))
    tagger.plan = lambda number, run_id, ids: (
        tagger.ids.__setitem__(run_id, list(ids))
        or {"slice": number, "works": len(ids), "cost_limit": 3.5 if number == 2 else 1.4,
            "call_limit": 10}
    )  # fmt: skip
    run = run_month(paths, store, codes, tagger, cap=3.0)
    t = run.record["stages"]["tag"]
    assert t["works"] == 1 and "could pass the cap" in t["stopped"]


def test_an_estimate_above_the_ceiling_harvests_nothing(world, mocked):
    paths, store, codes = world

    def costly(request):
        body = {"meta": {"count": 1, "next_cursor": None},
                "group_by": [{"key": "https://openalex.org/S1", "key_display_name": "A",
                              "count": 900_000}]}  # fmt: skip
        return (200, HEADERS_OK, json.dumps(body))

    mocked.add_callback(
        responses.GET, re.compile(r"https://api\.openalex\.org/.*"), callback=costly
    )
    with pytest.raises(monthly.MonthlyStop, match="ceiling"):
        run_month(paths, store, codes, None)
    assert not list((paths.data / "raw").glob("works/*/*.jsonl.gz"))


def test_a_run_from_uncommitted_code_stops_before_any_call(world, mocked, monkeypatch):
    paths, store, codes = world

    def dirty(root=None):
        raise monthly.pack.PackError("the tracked code differs from HEAD")

    monkeypatch.setattr(monthly.pack, "source_commit", dirty)
    with pytest.raises(monthly.MonthlyStop, match="differs from HEAD") as stop:
        run_month(paths, store, codes, None)
    assert stop.value.code == 2 and len(mocked.calls) == 0
    assert not paths.usage_log.exists() or "monthly" not in paths.usage_log.read_text()


def test_the_commands(world, mocked, tmp_path, capsys, monkeypatch):
    paths, store, _codes = world
    mocked.add_callback(
        responses.GET, re.compile(r"https://api\.openalex\.org/.*"), callback=answer
    )
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr("commatlas.language.MethodB", FakeLanguage)
    monkeypatch.setattr("commatlas.cli._free_disk_problem", lambda *a: None)
    report = tmp_path / "report.md"
    code = main(["--data-dir", str(paths.data), "monthly", "run", "--store", str(store.root),
                 "--run-date", "2026-12-12", "--no-tag", "--report", str(report)])  # fmt: skip
    assert code == 0 and report.exists()
    out = capsys.readouterr().out
    assert "monthly run 2026-12-12: version 1.1.0 after 1.0.0" in out
    assert not re.search(r"\bW\d+\b", out)
    assert main(["--data-dir", str(paths.data), "monthly", "report", "--store", str(store.root),
                 "--run-date", "2026-12-12"]) == 0  # fmt: skip
    assert main(["--data-dir", str(paths.data), "monthly", "init", "--store", str(store.root)]) == 2


def test_kept_codes_are_carried_to_the_next_version(world, mocked):
    paths, store, codes = world
    mocked.add_callback(
        responses.GET, re.compile(r"https://api\.openalex\.org/.*"), callback=answer
    )
    run_month(paths, store, codes, FakeTagger())
    state = store.state()
    state["versions"][-1]["delivered"] = True  # as the job marks it once delivered
    store.save(state)
    later = date(2027, 1, 12)
    run = run_month(paths, store, codes, FakeTagger(), day=later)
    assert run.record["version"] == "1.1.1" and run.record["base_version"] == "1.1.0"
    assert run.record["stages"]["select"]["selected"] == 0
    works = {
        r["id"]: r for r in pq.read_table(store.releases / "1.1.1" / "works.parquet").to_pylist()
    }
    assert works["W6"]["codes_kept_reasons"] == ["no_abstract"]
    assert works["W6"]["codes_from_version"] == "1.0.0"  # the version it was last tagged in
    assert {w: works[w]["codes_from_version"] for w in ("W1", "W2", "W11")} == {
        "W1": "1.1.0",
        "W2": "1.0.0",
        "W11": "1.1.0",
    }
    assert works["W3"]["tagged"] == 0 and works["W4"]["tagged"] == 0
    changes = pq.read_table(store.releases / "1.1.1" / "changes.parquet").to_pylist()
    assert not [r for r in changes if r["kind"] in ("retagged", "untagged")]
    u = run.record["update"]
    assert u["codes_kept"] == {"works": 1, "by_reasons": {"no_abstract": 1}}
    assert u["codes_by_run"] == {"2026-12-12": 2, "population": 3}
    assert [r["run_date"] for r in u["runs"]] == ["2026-12-12"]
    assert store.state()["versions"][-1]["codes"].endswith("2027-01-12/codes.parquet")
    card = (store.releases / "1.1.1" / "README.md").read_text()
    assert "Of the 5 tagged works, 3 have codes from version 1.0.0's population run and 2 " in card
    assert "| The works tagged by the monthly run of 2026-12-12, 2, once |" in card
    assert "**Codes kept:** 1 works tagged in version 1.1.0" in card
    assert "**What each hash holds," in card and "for a `retagged` row, the text key" in card
    assert "not English / no abstract (`codes_kept_reasons`) | 0 / 1 |" in card
    assert "OpenAlex wrote on 2026-11-27 that the records reported are fixed" in card


def test_the_plan_comes_before_any_model_call(world, mocked):
    paths, store, codes = world
    mocked.add_callback(
        responses.GET, re.compile(r"https://api\.openalex\.org/.*"), callback=answer
    )
    tagger = FakeTagger()
    run = run_month(paths, store, codes, tagger, plan_only=True)
    assert "tag" not in run.record["stages"] and not tagger.done
    p = run.record["tag_plan"]
    assert p["works"] == 2 and p["slices"] == 1 and p["projected"] is None
    assert p["worst_case"] == pytest.approx(0.0035 * 2 + 0.021)
    assert "The plan, before any call" in monthly.report(run.record)
    # the same run without the flag goes on from that plan
    run = run_month(paths, store, codes, tagger)
    assert run.record["stages"]["tag"]["works"] == 2
    # a later run projects from this one's mean cost a work
    state = store.state()
    state["versions"][-1]["delivered"] = True
    store.save(state)
    basis = monthly.earlier_mean_cost(
        SimpleNamespace(store=store, record={"run_date": "2027-01-12"})
    )
    assert basis["runs"] == ["2026-12-12"]
    assert basis["mean_cost_per_work"] == pytest.approx(0.0003)


def test_a_store_keyed_by_the_plain_key_is_rekeyed_before_a_run(world, mocked):
    paths, store, codes = world
    # make the store as it was before the re-key: plain keys, no plain_key column, the rule "plain"
    part = codes.parts()[0]
    t = pq.read_table(part)
    plain = t["plain_key"]
    t = t.drop(["plain_key"])
    t = t.set_column(t.schema.get_field_index("input_key"), "input_key", plain)
    pq.write_table(t, part)
    state = store.state()
    state["key_rule"] = "plain"
    state["versions"][0].pop("codes")
    store.save(state)
    with pytest.raises(monthly.MonthlyStop, match="rekey"):
        run_month(paths, store, codes, None)
    assert len(mocked.calls) == 0
    counts = monthly.rekey(store, codes, dry_run=True)
    assert counts["written"] is False and store.state()["key_rule"] == "plain"
    counts = monthly.rekey(store, codes)
    assert counts["rows_before"] == counts["rows_after"] == 6
    state = store.state()
    assert state["key_rule"] == "normalized" and state["rekeyed"]["rows_after"] == 6
    assert (store.root / "codes-plain" / part.name).exists()
    with pytest.raises(monthly.MonthlyStop, match="already"):
        monthly.rekey(store, codes)
    mocked.add_callback(
        responses.GET, re.compile(r"https://api\.openalex\.org/.*"), callback=answer
    )
    run = run_month(paths, store, codes, FakeTagger())
    assert run.record["stages"]["build"]["release_check"] == "passes"
    assert main(["--data-dir", str(paths.data), "monthly", "rekey", "--store", str(store.root),
                 "--dry-run"]) == 2  # fmt: skip


def test_a_card_only_change_names_the_versions_doi(world, mocked, monkeypatch):
    from commatlas import citation

    paths, store, codes = world
    monkeypatch.delitem(citation.VERSION_DOIS, "1.1.0", raising=False)
    mocked.add_callback(
        responses.GET, re.compile(r"https://api\.openalex\.org/.*"), callback=answer
    )
    run_month(paths, store, codes, FakeTagger())
    out = store.releases / "1.1.0"
    before = json.loads((out / "manifest.json").read_text())
    assert "has no Zenodo record of its own" in (out / "README.md").read_text()
    monkeypatch.setitem(citation.VERSION_DOIS, "1.1.0", "10.5281/zenodo.99999999")
    code = main(["--data-dir", str(paths.data), "release", "card", "--version", "1.1.0",
                 "--pack-root", str(store.releases)])  # fmt: skip
    assert code == 0
    card = (out / "README.md").read_text()
    assert "https://doi.org/10.5281/zenodo.99999999" in card
    after = json.loads((out / "manifest.json").read_text())
    changed = [f["path"] for f, g in zip(before["files"], after["files"], strict=True) if f != g]
    assert changed == ["README.md"]
    assert after["card_changes"][0]["commit"] == FAKE_COMMIT
    assert {k: v for k, v in after.items() if k not in ("files", "card_changes")} == {
        k: v for k, v in before.items() if k != "files"
    }


def test_a_version_that_carries_the_last_ones_data(world, mocked, monkeypatch, capsys):
    """1.2.0 after 1.1.0: no pull, no tagging; the tables byte-equal, the SJR table added, the
    card's Updates naming both, the state recording it; the next run builds 1.2.1."""
    from commatlas import citation, kaggle_meta, pack, pack_check

    paths, store, codes = world
    # an invented 1.2.0, before its own record: neither its DOI nor 1.1.0's
    monkeypatch.delitem(citation.VERSION_DOIS, "1.1.0", raising=False)
    monkeypatch.delitem(citation.VERSION_DOIS, "1.2.0", raising=False)
    mocked.add_callback(
        responses.GET, re.compile(r"https://api\.openalex\.org/.*"), callback=answer
    )
    run_month(paths, store, codes, FakeTagger())
    state = store.state()
    state["versions"][-1]["delivered"] = True
    store.save(state)
    assert monthly.next_run(store) == {"base": "1.1.0", "next": "1.1.1"}
    calls = len(mocked.calls)
    with pytest.raises(monthly.MonthlyStop, match="not after"):
        monthly.carry(store, paths, version="1.1.0", root=ROOT, log=lambda *_: None)
    out = monthly.carry(store, paths, version="1.2.0", root=ROOT, log=lambda *_: None)
    assert out["release_check"] == "passes" and len(mocked.calls) == calls  # no request
    new, old = store.releases / "1.2.0", store.releases / "1.1.0"
    m = json.loads((new / "manifest.json").read_text())
    assert m["carries"] == "1.1.0" and m["previous_version"] == "1.0.0"
    assert m["configs"] == [*json.loads((old / "manifest.json").read_text())["configs"][:-1],
                            "sjr", "gold"]  # fmt: skip
    for name in ("works.parquet", "changes.csv.gz", "gold.parquet", "00_start_here_works.csv"):
        assert pack.sha256_file(new / name) == pack.sha256_file(old / name), name
    card = (new / "README.md").read_text()
    assert "**Version 1.2.0** holds version 1.1.0's data unchanged" in card
    assert "**Version 1.1.0** updates version 1.0.0" in card
    assert "since version 1.0.0, the last version on Zenodo and on Kaggle" in card
    assert "(version 1.1.0's update, carried)" in card and "## The SJR table" in card
    assert "is a minor release: its own Zenodo record follows" in card
    report = (store.releases / "1.2.0-report.md").read_text()
    assert report.splitlines()[0].startswith("CommAtlas 1.2.0: version 1.1.0's data")
    assert not re.search(r"\bW\d+\b", report)
    v = store.state()["versions"][-1]
    assert (v["version"], v["carries"], v["delivered"], v["changes"]) == (
        "1.2.0",
        "1.1.0",
        False,
        True,
    )
    assert v["works"] == state["versions"][-1]["works"]
    # a table that is not the carried version's fails the check
    broken = dict(m, files=[dict(f, sha256="0" * 64) if f["path"] == "works.parquet" else f
                            for f in m["files"]])  # fmt: skip
    assert "works.parquet: differs from version 1.1.0's" in pack_check.carried_problems(new, broken)
    # once delivered, the next run builds 1.2.1; the command says so and writes nothing
    state = store.state()
    state["versions"][-1]["delivered"] = True
    store.save(state)
    capsys.readouterr()
    assert main(["--data-dir", str(paths.data), "monthly", "next", "--store", str(store.root)]) == 0
    assert "the next run builds 1.2.1" in capsys.readouterr().out
    # the Kaggle copy leaves the SJR table out and says where it is
    assert main(["--data-dir", str(paths.data), "release", "kaggle", "--version", "1.2.0",
                 "--pack-root", str(store.releases)]) == 0  # fmt: skip
    folder = store.releases / "1.2.0-kaggle"
    assert not any(p.name.startswith("sjr.") for p in folder.iterdir())
    meta = json.loads((folder / kaggle_meta.METADATA_NAME).read_text())
    assert kaggle_meta.KAGGLE_SJR_NOTE in meta["description"]
    assert "sjr.parquet" not in meta["description"] and "on Zenodo" in meta["userSpecifiedSources"]
    # the Zenodo description: the SJR table, CC BY-NC 4.0, the citation escaped as HTML
    capsys.readouterr()
    assert main(["--data-dir", str(paths.data), "release", "zenodo-description", "--version",
                 "1.2.0", "--pack-root", str(store.releases)]) == 0  # fmt: skip
    html = capsys.readouterr().out
    assert (
        "holds version 1.1.0's data, the monthly update of 2026-12-12, and adds the SJR table"
        in html
    )
    assert "the SJR table under CC BY-NC 4.0" in html and "Journal &amp; Country Rank" in html
