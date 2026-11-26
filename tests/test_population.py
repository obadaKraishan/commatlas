"""The population run in slices (commatlas.population, and the slice options of `commatlas
tag`). Every work, text and answer is invented; the API is a mock transport and the key a fake
one, so no test opens a network connection."""

import hashlib
import json
import shlex

import httpx
import pyarrow.parquet as pq
import pytest

from commatlas import population, release, tagging
from commatlas.cli import main
from commatlas.codebook import DEFAULT_CODEBOOK, label, load
from test_codebook import ROOT
from test_coding import kit, sheet
from test_tagging_batches import FAKE_KEY, PRICES, FakeAnthropic, _answers, _settings

HAIKU = tagging.load_prices(PRICES).price("claude-haiku-5-5")


@pytest.fixture
def codebook(monkeypatch):
    monkeypatch.chdir(ROOT)
    return load(DEFAULT_CODEBOOK)


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)


def test_slices_of_the_population_in_id_order():
    ids = [f"W{i:02d}" for i in range(25)][::-1]
    assert tagging.slice_count(25, 10) == 3
    assert tagging.slice_ids(ids, 1, 10) == [f"W{i:02d}" for i in range(10)]
    assert tagging.slice_ids(ids, 3, 10) == [f"W{i:02d}" for i in range(20, 25)]
    joined = [w for k in (1, 2, 3) for w in tagging.slice_ids(ids, k, 10)]
    assert joined == sorted(ids)
    for bad in (0, 4):
        with pytest.raises(tagging.TaggingError, match="numbered 1 to 3"):
            tagging.slice_ids(ids, bad, 10)
    assert tagging.slice_kind(2, 25, 10) == "population:slice 2 of 3 (10 a slice, id order)"


def test_the_warm_up_line_and_the_cost_limit():
    # The four warm-ups measured before (two lengths, twice each).
    points = [(4701, 18178), (4701, 18178), (13634, 20477), (13634, 20477)]
    intercept, slope = population.warm_up_fit(points)
    assert slope == pytest.approx(2299 / 8933) and intercept == pytest.approx(16968.1, abs=0.1)
    with pytest.raises(ValueError, match="two lengths"):
        population.warm_up_fit([(10, 5), (10, 6)])
    # Every request a 1h cache write of the warm-up's prompt and a max_tokens answer, at the
    # batch price, and three warm-ups at the synchronous price; rounded up to the cent.
    each = (24541 * 0.20 + 4000 * 0.50) / 1e6
    expected = 10_000 * each * 0.5 + 3 * each
    limit = population.worst_case(10_000, 24541, 4000, HAIKU)
    assert limit == pytest.approx(34.57) and limit >= expected and limit - expected < 0.01
    assert population.request_cost(1000, 100, HAIKU, cache=None, batch=False) == pytest.approx(
        (1000 * 0.10 + 100 * 0.50) / 1e6
    )
    # Above 100,000 prompt tokens every token is at the long-prompt price.
    assert population.request_cost(200_000, 0, HAIKU, batch=False) == pytest.approx(0.2)


def _record(works, cost, hit=0.99, complete=True):
    return {"complete": complete, "works": works, "cost": cost, "hit_rate": hit}


def test_the_stop_rule():
    plan = {
        "population_works": 30,
        "slices": [{"slice": k, "cost_limit": 4.0} for k in (1, 2, 3)],
    }
    go = population.progress(plan, {1: _record(10, 1.0)}, next_slice=2, cap=10)
    assert go["code"] == population.GO_ON and go["decision"] == "go on"
    assert go["spent"] == 1.0 and go["mean_cost_per_work"] == 0.1
    assert go["projection"] == pytest.approx(3.0)  # 1.0 spent + 20 works left x 0.1
    # The projection passes the cap: stop.
    stop = population.progress(plan, {1: _record(10, 4.0)}, next_slice=2, cap=10)
    assert stop["code"] == population.STOP_PROJECTION and stop["projection"] == 12.0
    # A slice under 80% of cache reads is reported once, before the next slice starts.
    low = {1: _record(10, 1.0, hit=0.75)}
    assert population.progress(plan, low, next_slice=2, cap=10)["code"] == population.REPORT_CACHE
    told = population.progress(plan, low, next_slice=2, reported=[1], cap=10)
    assert told["code"] == population.GO_ON
    # The spend so far plus the next slice's limit could pass the cap: stop.
    near = population.progress(plan, {1: _record(10, 0.5)}, next_slice=2, cap=4.4)
    assert near["code"] == population.STOP_CAP and near["projection"] < 4.4
    # An unfinished slice is resumed; its spend counts.
    part = {1: _record(10, 1.0), 2: {"complete": False, "cost": 0.3}}
    resume = population.progress(plan, part, next_slice=3, cap=10)
    assert resume["code"] == population.RESUME and resume["spent"] == pytest.approx(1.3)
    assert resume["works_left"] == 20
    # Spend outside the slices counts against the cap.
    assert population.progress(plan, {1: _record(10, 1.0)}, other_spend=0.5)["spent"] == 1.5


def test_the_frozen_check_names_every_setting_that_differs(tmp_path, codebook):
    def manifest(run_id, works, **changes):
        settings = _settings(codebook, run_id=run_id, **changes)
        return tagging.manifest_for(
            codebook, settings, tagging.selection_record("x", works), label(codebook)
        )

    gold = manifest("gold", ["W1"])
    mine = manifest("slice", ["W2", "W3"], poll_every=30.0, warm_up_factor=1.35)
    assert tagging.frozen_differences(mine, gold) == []  # not fixed: poll, warm-up, works
    changed = manifest("slice", ["W2"], effort="low", cache="5m")
    found = tagging.frozen_differences(changed, gold)
    assert [line.split(":")[0] for line in found] == ["cache", "effort"]
    freeze = _freeze(gold)
    sha = hashlib.sha256(PRICES.read_bytes()).hexdigest()
    commit = tagging.installed_reliacode_commit()
    assert (
        tagging.frozen_differences(mine, gold, freeze, prices_sha256=sha, reliacode_commit=commit)
        == []
    )
    found = tagging.frozen_differences(mine, gold, freeze, prices_sha256="0" * 64)
    assert len(found) == 1 and found[0].startswith("price table SHA-256")
    other = {**freeze, "codebook": {"hash": "sha256:other"}}
    assert tagging.frozen_differences(mine, gold, other)[0].startswith("codebook hash")


def _freeze(m):
    """An invented freeze file that records the reference run's set-up."""
    return {
        "codebook": {"hash": m["codebook_hash"]},
        "unit_prompt": {k: m["unit_prompt"][k] for k in ("hash", "version", "rules")},
        "prompt_hashes": m["prompt_hashes"],
        "model": {"id": m["model"], "license": m["model_license"], "revision": None},
        "route": {"api_version": m["api_version"]},
        "settings": {k: m[k] for k in ("max_tokens", "thinking", "effort", "attempts")},
        "outside_the_method": {"cache": m["cache"]},
        "reliacode": {
            "version": m["reliacode_version"],
            "commit": tagging.installed_reliacode_commit(),
        },
        "prices": {"sha256": hashlib.sha256(PRICES.read_bytes()).hexdigest()},
    }


NATIVE = [
    "--model",
    "claude-haiku-5-5",
    "--model-license",
    "Anthropic commercial terms",
    "--base-url",
    "https://api.anthropic.com",
    "--api-key-env",
    "ANTHROPIC_API_KEY",
    "--recipe",
    "per_unit",
    "--no-temperature",
    "--max-tokens",
    "4000",
    "--backend",
    "anthropic",
    "--batches",
    "--cache",
    "1h",
    "--effort",
    "medium",
    "--thinking",
    json.dumps({"type": "adaptive", "display": "omitted"}),
    "--poll-every",
    "1",
    "--prices",
    str(PRICES),
]


def _slice_args(plan, k, data):
    """A slice's command from the plan, run in-process: without `uv run commatlas` and without
    loading a key (the test's key is a fake one, already set)."""
    words = shlex.split(plan["slices"][k - 1]["command"])
    assert words[:4] == ["uv", "run", "commatlas", "tag"] and words[-1] == "--load-secret"
    return ["--data-dir", str(data), *words[3:-1]]


def test_the_population_run_from_plan_to_table(tmp_path, monkeypatch, capsys, codebook, key):
    data = kit(tmp_path, monkeypatch)
    api = FakeAnthropic(_answers(codebook, breaks=("Invented title 9",)))
    real = tagging.make_backend
    monkeypatch.setattr(
        tagging,
        "make_backend",
        lambda settings, transport=None: real(settings, transport=httpx.MockTransport(api.handler)),
    )
    tags = data / "interim" / "tags"
    # The reference run: the gold works, by the same route.
    base = ["--data-dir", str(data), "tag", "--run-id", "gold-ref", *NATIVE]
    assert main([*base, "--works", "gold", "--call-limit", "100", "--cost-limit", "0.5"]) == 0
    gold_ids = tmp_path / "gold_ids.txt"
    ids = sorted({r["id"] for r in sheet(data / "interim" / "coding" / "gold_v0.csv")})
    gold_ids.write_text("\n".join(ids) + "\n", encoding="utf-8")
    reference = json.loads((tags / "gold-ref" / "manifest.json").read_text(encoding="utf-8"))
    freeze = tmp_path / "freeze.json"
    freeze.write_text(json.dumps(_freeze(reference)), encoding="utf-8")
    warm = tmp_path / "warm_ups.json"
    points = [
        {"text_characters": 50, "prompt_tokens": 1213},
        {"text_characters": 450, "prompt_tokens": 1313},
    ]
    warm.write_text(json.dumps({"runs": {"r": {"record": {"warm_ups": points}}}}), "utf-8")
    plan_file = tmp_path / "plan.json"
    capsys.readouterr()

    # The plan: three slices of 4, 4 and 2 works.
    args = ["--data-dir", str(data), "population", "plan", "--same-as", str(tags / "gold-ref")]
    args += ["--freeze", str(freeze), "--prices", str(PRICES), "--gold-ids", str(gold_ids)]
    args += ["--warm-ups-from", str(warm), "--slice-size", "4", "--poll-every", "1"]
    assert main([*args, "--json", str(plan_file)]) == 0
    printed = capsys.readouterr().out
    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    assert [s["works"] for s in plan["slices"]] == [4, 4, 2]
    assert plan["population_works"] == 10 and plan["gold_works_inside"] == len(ids)
    assert plan["warm_up_fit"]["tokens_a_character"] == pytest.approx(0.25)
    assert all(
        s["cost_limit"] > 0 and s["warm_up_characters"] >= 1.35 * s["longest_unit_characters"]
        for s in plan["slices"]
    )
    assert "Invented" not in printed and "Invented" not in plan_file.read_text(encoding="utf-8")
    assert api.events.count("sync") == 2  # the reference run's two warm-ups only: no call

    # A slice whose settings differ from the frozen set-up sends nothing.
    sent = len(api.events)
    changed = _slice_args(plan, 1, data)
    changed[changed.index("--effort") + 1] = "low"
    assert main(changed) == 2
    err = capsys.readouterr().err
    assert "differs from the frozen set-up: effort" in err and len(api.events) == sent
    assert main([*_slice_args(plan, 1, data), "--works", "gold"]) == 2  # a slice of the gold?
    assert "--slice is a slice of the population" in capsys.readouterr().err

    # Slice 1, then the stop rule before slice 2.
    assert main(_slice_args(plan, 1, data)) == 0
    printed = capsys.readouterr().out
    assert "frozen set-up: every fixed setting equals gold-ref's" in printed
    events = [json.loads(x) for x in (tags / population.run_id(1) / "invocations.jsonl").open()]
    warm_up = next(e for e in events if e["event"] == "warm_up")
    assert warm_up["text_characters"] == plan["slices"][0]["warm_up_characters"]
    assert next(e for e in events if e["event"] == "start")["warm_up_factor"] == 1.35
    check = ["--data-dir", str(data), "population", "check", "--plan", str(plan_file)]
    # The mock writes the cache on every third batch request: 3 reads of 4 is under 80%.
    assert main([*check, "--next", "2"]) == population.REPORT_CACHE
    printed = capsys.readouterr().out
    assert "report: slice 1 read the cache on 75.0%" in printed and "slice 1: 4 works" in printed
    assert main([*check, "--next", "2", "--reported", "1"]) == population.GO_ON
    progress = json.loads((tags / "population-v1" / "progress.json").read_text("utf-8"))
    assert progress["slices"]["1"]["complete"] and progress["works_done"] == 4
    assert main([*check, "--next", "2", "--reported", "1", "--cap", "0.0001"]) == (
        population.STOP_PROJECTION
    )
    for k in (2, 3):
        assert main(_slice_args(plan, k, data)) == 0
    # Run again, a finished slice sends nothing.
    sent = len(api.events)
    assert main(_slice_args(plan, 3, data)) == 0 and len(api.events) == sent
    capsys.readouterr()
    assert main([*check, "--reported", "1", "2", "3"]) == population.GO_ON
    assert "10 works done, 0 left" in capsys.readouterr().out

    # The table: every population work once, with the merged flag and the provenance.
    summary = tmp_path / "summary.json"
    args = ["--data-dir", str(data), "population", "table", "--plan", str(plan_file)]
    assert main([*args, "--json", str(summary)]) == 0
    rows = pq.read_table(tags / "population-v1" / population.TABLE).to_pylist()
    assert len(rows) == 10 and len({r["id"] for r in rows}) == 10
    assert {r["provenance"] for r in rows} == {"llm_generated_unreviewed"}
    assert {r["slice"] for r in rows} == {1, 2, 3}
    assert all(r[release.MERGED] in ("present", "absent") for r in rows)
    assert all(r["missing_variables"] == [] and r["missing_reason"] is None for r in rows)
    counts = json.loads(summary.read_text(encoding="utf-8"))
    assert counts["works"] == 10 and counts["slices"] == {"1": 4, "2": 4, "3": 2}
    assert "Invented" not in summary.read_text(encoding="utf-8")

    # The repeatability check: the gold works in the slices against the reference run.
    out = tmp_path / "repeat.json"
    args = ["--data-dir", str(data), "population", "repeat", "--plan", str(plan_file)]
    args += ["--gold-run", str(tags / "gold-ref"), "--gold-ids", str(gold_ids)]
    assert main([*args, "--resamples", "20", "--json", str(out)]) == 0
    record = json.loads(out.read_text(encoding="utf-8"))
    assert record["works_compared"] == len(ids)
    by = {t["tag"]: t for t in record["tags"]}
    assert by["primary_topic"]["percent"] == 100.0 and release.MERGED in by
    assert "verdict" not in by["primary_topic"]


def test_the_table_keeps_a_work_whose_code_is_missing(tmp_path, codebook):
    import pyarrow as pa

    names = [v.name for v in codebook.variables]
    run = tmp_path / "s01"
    (run / "parts").mkdir(parents=True)
    rows = []
    for w, missing in (("W1", ()), ("W2", ("primary_topic", "secondary_topic_1"))):
        for v in names:
            code = None if v in missing else ("absent" if v.startswith("method_") else "x")
            if v == release.MERGED_FROM[1] and w == "W1":
                code = "present"
            rows.append(
                {
                    "id": w,
                    "variable": v,
                    "code": code,
                    "missing_reason": "the last answer breaks rule 1" if code is None else None,
                    "model_requested": "m",
                    "model_returned": "m",
                    "model_license": "l",
                    "provenance": "llm_generated_unreviewed",
                    "prompt_hash": "sha256:p",
                    "codebook_hash": "sha256:c",
                    "answered_utc": "2026-11-25T00:00:00Z",
                }
            )
    pq.write_table(pa.Table.from_pylist(rows), run / "parts" / "part-00001.parquet")
    table = population.table_rows(run, 1, names, {"run_id": "s01"})
    by = {r["id"]: r for r in table}
    assert by["W1"][release.MERGED] == "present" and by["W1"]["missing_variables"] == []
    assert by["W2"]["primary_topic"] is None and by["W2"][release.MERGED] == "absent"
    assert by["W2"]["missing_variables"] == ["primary_topic", "secondary_topic_1"]
    assert by["W2"]["missing_reason"] == "the last answer breaks rule 1"
    summary = population.table_summary(table, names)
    assert summary["works_with_a_missing_code"] == 1
    assert summary["missing_codes_by_variable"] == {"primary_topic": 1, "secondary_topic_1": 1}
    pa.Table.from_pylist(table, schema=population.table_schema(names))  # the schema holds
