"""Tagging through Anthropic's own API and its Message Batches (commatlas.tagging, route
"batches"). Every work and every answer is invented, and the API is a mock transport: no test
opens a network connection, and the key is a fake one."""

import json
import re
from collections import Counter
from pathlib import Path

import httpx
import pyarrow.parquet as pq
import pytest
import reliacode
from reliacode.anthropic_backend import API_VERSION

from commatlas import score, tagging
from commatlas.cli import main
from commatlas.codebook import DEFAULT_CODEBOOK, label, load
from test_codebook import ROOT
from test_coding import kit
from test_tagging import _unit_answer, _works

FAKE_KEY = "sk-ant-test-" + "0" * 24  # not a real key
MODEL = "claude-haiku-5-5"
SYSTEM_TOKENS = 1200  # what the mock counts for the shared system prompt
THINKING = {"type": "adaptive", "display": "omitted"}
PRICES = Path(__file__).resolve().parents[1] / "data" / "evidence"
PRICES = PRICES / "anthropic_prices_2026-11-25.json"


class FakeAnthropic:
    """A mock of the Messages API and the Message Batches API. A synchronous call writes the
    cache the first time and reads it after; in a batch, every third request writes it. A
    batch's results are fixed when it is made and come back in reverse order."""

    def __init__(self, answer, *, expire=None, cut_off=()):
        self.answer = answer
        self.expire = dict(expire or {})
        self.cut_off = set(cut_off)
        self.sync: list[dict] = []
        self.batches: dict[str, list[dict]] = {}
        self.requests: dict[str, list[dict]] = {}
        self.events: list = []
        self.headers: list[dict] = []
        self.cached = False

    def message(self, body, *, write):
        text = self.answer(body)
        user = sum(len(m["content"]) for m in body["messages"]) // 4
        cut = any(mark in body["messages"][0]["content"] for mark in self.cut_off)
        return {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": body["model"],
            "content": [
                {"type": "thinking", "thinking": "", "signature": "s"},
                {"type": "text", "text": text},
            ],
            "stop_reason": "max_tokens" if cut else "end_turn",
            "usage": {
                "input_tokens": user,
                "cache_creation_input_tokens": SYSTEM_TOKENS if write else 0,
                "cache_read_input_tokens": 0 if write else SYSTEM_TOKENS,
                "cache_creation": {
                    "ephemeral_5m_input_tokens": 0,
                    "ephemeral_1h_input_tokens": SYSTEM_TOKENS if write else 0,
                },
                "output_tokens": 60,
                "output_tokens_details": {"thinking_tokens": 20},
            },
        }

    def handler(self, request):
        self.headers.append(dict(request.headers))
        path = request.url.path
        if request.method == "POST" and path == "/v1/messages":
            body = json.loads(request.content)
            self.sync.append(body)
            self.events.append("sync")
            answer = self.message(body, write=not self.cached)
            self.cached = True
            return httpx.Response(200, json=answer, headers={"request-id": "req_test"})
        if request.method == "POST" and path == "/v1/messages/batches":
            sent = json.loads(request.content)["requests"]
            batch_id = f"msgbatch_test{len(self.batches) + 1:03d}"
            results = []
            for n, item in enumerate(sent):
                custom_id = item["custom_id"]
                if self.expire.get(custom_id, 0) > 0:
                    self.expire[custom_id] -= 1
                    results.append({"custom_id": custom_id, "result": {"type": "expired"}})
                    continue
                answer = self.message(item["params"], write=n % 3 == 2)
                result = {"type": "succeeded", "message": answer}
                results.append({"custom_id": custom_id, "result": result})
            self.batches[batch_id] = results
            self.requests[batch_id] = sent
            self.events.append(("batch", len(sent)))
            return httpx.Response(200, json={"id": batch_id, "processing_status": "in_progress"})
        found = re.fullmatch(r"/v1/messages/batches/(\w+)(/results)?", path)
        if request.method == "GET" and found and found.group(1) in self.batches:
            results = self.batches[found.group(1)]
            if found.group(2):
                text = "".join(json.dumps(r) + "\n" for r in reversed(results))
                return httpx.Response(200, text=text)
            kinds = Counter(r["result"]["type"] for r in results)
            counts = {k: kinds.get(k, 0) for k in ("succeeded", "errored", "canceled", "expired")}
            return httpx.Response(
                200,
                json={
                    "id": found.group(1),
                    "processing_status": "ended",
                    "request_counts": {"processing": 0, **counts},
                    "created_at": "2026-11-25T10:00:00Z",
                    "ended_at": "2026-11-25T10:04:30.500000Z",
                },
            )
        return httpx.Response(404, json={"type": "error", "error": {"type": "not_found_error"}})


def _answers(codebook, breaks=()):
    """A good answer for every work, except that a work whose text holds one of ``breaks``
    repeats its primary topic as the first secondary topic (rule 1) on its first ask."""
    good = _unit_answer(codebook)([])
    bad = _unit_answer(codebook, secondary_topic_1="political")([])

    def answer(body):
        first = body["messages"][0]["content"]
        if len(body["messages"]) == 1 and any(mark in first for mark in breaks):
            return bad
        return good

    return answer


def _settings(codebook, **extra):
    fields = {
        "run_id": "b1",
        "model": MODEL,
        "model_license": "Anthropic commercial terms",
        "base_url": "https://api.anthropic.com",
        "api_key_env": "ANTHROPIC_API_KEY",
        "temperature": None,
        "max_tokens": 4000,
        "variables": tuple(v.name for v in codebook.variables),
        "recipe": "per_unit",
        "part_size": 2,
        "backend": "anthropic",
        "route": "batches",
        "cache": "1h",
        "thinking": THINKING,
        "effort": "medium",
        "poll_every": 1.0,
    }
    return tagging.Settings(**{**fields, **extra})


def _batch_run(tmp_path, codebook, api, *, budget=None, run_id="b1", **extra):
    table = _works(tmp_path)
    ids = tagging.select_ids("population", table)
    settings = _settings(codebook, **{**extra, "run_id": run_id})
    manifest = tagging.manifest_for(
        codebook, settings, tagging.selection_record("population", ids), label(codebook)
    )
    run_dir = tmp_path / "tags" / run_id
    lines: list[str] = []
    done = tagging.execute(
        codebook,
        tagging.read_units(table, ids),
        run_dir,
        manifest,
        budget=budget or reliacode.Budget(cost_limit=1.0, call_limit=100),
        prices=tagging.load_prices(PRICES),
        settings=settings,
        inner_transport=httpx.MockTransport(api.handler),
        echo=lines.append,
    )
    return done, run_dir, lines


def _rows(run_dir):
    return [r for p in tagging.part_paths(run_dir) for r in pq.read_table(p).to_pylist()]


def _events(run_dir):
    return [json.loads(line) for line in (run_dir / tagging.INVOCATIONS).open()]


@pytest.fixture
def codebook(monkeypatch):
    monkeypatch.chdir(ROOT)
    return load(DEFAULT_CODEBOOK)


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)


def test_the_price_table_is_the_one_read_on_the_pricing_page():
    prices = tagging.load_prices(PRICES)
    haiku = prices.price(MODEL)
    assert str(prices.read_on) == "2026-11-25" and prices.currency == "USD"
    assert (haiku.input_per_million, haiku.output_per_million) == (0.10, 0.50)
    assert (haiku.cache_write_5m_per_million, haiku.cache_write_1h_per_million) == (0.125, 0.20)
    assert haiku.cache_read_per_million == 0.01 and haiku.batch_discount == 0.5
    assert haiku.long_prompt_above == 100_000
    long = haiku.long_prompt_price
    assert (long.input_per_million, long.output_per_million) == (0.50, 2.50)
    assert (long.cache_write_5m_per_million, long.cache_write_1h_per_million) == (0.625, 1.00)
    assert long.cache_read_per_million == 0.05 and long.batch_discount == 0.5


def test_the_native_backend_sends_every_setting_and_records_it(codebook, key):
    api = FakeAnthropic(_answers(codebook))
    settings = _settings(codebook)
    backend = tagging.make_backend(settings, httpx.MockTransport(api.handler))
    assert type(backend) is reliacode.AnthropicBackend
    prompt = tagging.unit_prompt(codebook, settings.variables)
    response = backend.complete(
        prompt.messages("Abstract: invented"), json_schema=prompt.json_schema
    )
    body, headers = api.sync[0], api.headers[0]
    assert body["max_tokens"] == 4000 and body["model"] == MODEL
    assert body["thinking"] == THINKING
    assert body["output_config"]["effort"] == "medium"
    assert body["output_config"]["format"] == {"type": "json_schema", "schema": prompt.json_schema}
    assert body["system"][-1]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    assert "temperature" not in body and "seed" not in body and "top_p" not in body
    assert headers["anthropic-version"] == API_VERSION == "2026-10-21"
    assert headers["authorization"] == f"Bearer {FAKE_KEY}" and FAKE_KEY not in json.dumps(body)
    p = response.parameters
    assert (p.thinking, p.effort, p.cache, p.api_version) == (THINKING, "medium", "1h", API_VERSION)
    assert p.temperature is None and p.structured_output is True
    assert response.cache_write_1h_tokens == SYSTEM_TOKENS and response.reasoning_tokens == 20
    # Without a cache, thinking or effort, none of the fields is sent.
    bare = _settings(codebook, **{"cache": None, "thinking": None, "effort": None})
    tagging.make_backend(bare, httpx.MockTransport(api.handler)).complete(
        prompt.messages("Abstract: invented"), json_schema=prompt.json_schema
    )
    assert "thinking" not in api.sync[1] and "effort" not in api.sync[1]["output_config"]
    assert "cache_control" not in api.sync[1]["system"][-1]


def test_settings_that_do_not_go_together_are_refused(codebook):
    def refused(match, **changes):
        with pytest.raises(tagging.TaggingError, match=match):
            tagging.check_settings(_settings(codebook, **changes))

    refused("for Anthropic's own API only", backend="openai")
    refused("cache: for Anthropic", backend="openai", route="sync", thinking=None, effort=None)
    refused("needs a limit", max_tokens=None)
    refused("takes no seed", seed=1)
    refused("one call per work only", recipe="per_variable")
    refused("no workers", workers=2)
    refused("the backend is one of", backend="other")
    refused("the route is one of", route="pigeons")
    tagging.check_settings(_settings(codebook, route="sync"))  # synchronous calls are allowed


def test_the_manifest_records_the_native_settings_and_old_runs_still_resume(tmp_path, codebook):
    settings = _settings(codebook)
    ids = ["W1"]
    manifest = tagging.manifest_for(
        codebook, settings, tagging.selection_record("ids", ids), label(codebook)
    )
    assert manifest["api_version"] == API_VERSION and manifest["thinking"] == THINKING
    assert (manifest["backend"], manifest["route"], manifest["cache"]) == (
        "anthropic",
        "batches",
        "1h",
    )
    for name in ("backend", "route", "cache", "thinking", "effort", "api_version"):
        assert name in tagging.FIXED
    run_dir = tmp_path / "run"
    tagging.open_run(run_dir, manifest)
    with pytest.raises(tagging.TaggingError, match="cache"):
        tagging.open_run(run_dir, {**manifest, "cache": "5m"})
    with pytest.raises(tagging.TaggingError, match="thinking"):
        tagging.open_run(run_dir, {**manifest, "thinking": {"type": "adaptive"}})
    # A manifest written before these fields existed reads as the OpenAI-compatible route.
    old = tagging.manifest_for(
        codebook,
        tagging.Settings(run_id="o", model="m", model_license="x", base_url="http://x/v1"),
        tagging.selection_record("ids", ids),
        label(codebook),
    )
    stored = {k: v for k, v in old.items() if k not in ("backend", "route", "cache", "thinking")}
    tagging.open_run(tmp_path / "old", stored)
    assert tagging.open_run(tmp_path / "old", old)["run_id"] == "o"


def test_a_batch_run_warms_up_before_each_round_and_resumes_without_paying_twice(
    tmp_path, codebook, key
):
    api = FakeAnthropic(_answers(codebook, breaks=("Invented title 3",)), cut_off=("title 5",))
    done, run_dir, lines = _batch_run(tmp_path, codebook, api)
    # A warm-up, the first round (5 works), a warm-up, the second asks (1 work).
    assert api.events == ["sync", ("batch", 5), "sync", ("batch", 1)]
    assert done.outcome.stopped is None and done.outcome.pairs_done == 5 * 16
    rows = _rows(run_dir)
    assert len(rows) == 80 and all(r["code"] is not None for r in rows)
    assert {r["id"] for r in rows} == {"W1", "W2", "W3", "W4", "W5"}  # no warm-up row
    assert {r["answers"] for r in rows if r["id"] == "W3"} == {2}
    assert {r["endpoint"] for r in rows} == {"https://api.anthropic.com/v1/messages/batches"}
    # The warm-up's text is invented, as long as the longest unit, and shares the system prompt.
    batch_system = api.requests["msgbatch_test001"][0]["params"]["system"]
    assert api.sync[0]["system"] == api.sync[1]["system"] == batch_system
    warm_text = api.sync[0]["messages"][0]["content"]
    assert "invented" in warm_text and "Invented title" not in warm_text
    longest = max(
        len(r["params"]["messages"][0]["content"]) for r in api.requests["msgbatch_test001"]
    )
    assert len(warm_text) >= longest
    # The ledger: two warm-ups (synchronous) and six batch requests, each with its batch id.
    entries = reliacode.read_ledger(run_dir / tagging.LEDGER)
    assert len(entries) == 8
    assert [e.batch_id is None for e in entries] == [True] + [False] * 5 + [True, False]
    events = _events(run_dir)
    assert [e["event"] for e in events] == ["start", "warm_up", "warm_up", "end"]
    assert [e["ledger_line"] for e in events[1:3]] == [1, 7]
    assert [(e["phase"], e["ask"], e["requests_in_round"]) for e in events[1:3]] == [
        ("first", 1, 5),
        ("first", 2, 1),
    ]
    assert events[1]["codes"] == "discarded" and events[1]["cache_write_tokens"] == SYSTEM_TOKENS
    end = events[-1]
    assert end["ask_problems"] == {"rule 1 is broken": 1}  # counted once
    assert [(s["phase"], s["ask"], s["requests"]) for s in end["sent"]] == [
        ("first", 1, 5),
        ("first", 2, 1),
    ]
    assert [b["seconds"] for b in end["batches"]] == [270.5, 270.5]
    assert end["failed"] == {} and end["resubmitted"] is False and end["warm_ups"] == 2
    assert any("Worst case" in line for line in lines)
    # The same call again finds every work done: nothing is read, sent or recorded.
    again, _, _ = _batch_run(tmp_path, codebook, api)
    assert again.outcome.pairs_coded == 0 and api.events == [
        "sync",
        ("batch", 5),
        "sync",
        ("batch", 1),
    ]
    # After a stop before the parts were written, the results are read again, never paid twice.
    for path in tagging.part_paths(run_dir):
        path.unlink()
    resumed, _, _ = _batch_run(tmp_path, codebook, api)
    assert resumed.outcome.pairs_coded == 80 and len(api.events) == 4
    assert len(reliacode.read_ledger(run_dir / tagging.LEDGER)) == 8
    assert sorted((r["id"], r["variable"], r["code"]) for r in _rows(run_dir)) == sorted(
        (r["id"], r["variable"], r["code"]) for r in rows
    )
    # No file of the run holds the key or a work's text.
    for path in run_dir.rglob("*"):
        if path.is_file() and path.suffix != ".parquet":
            text = path.read_text(encoding="utf-8")
            assert (
                FAKE_KEY not in text
                and "Invented title" not in text
                and "Invented text" not in text
            )
    # The run's record: warm-ups apart, the cache by batch, the settings, the cut-off.
    record = score.run_record(run_dir)
    assert record["route"] == "batches" and record["calls"] == 6
    assert record["warm_up_calls"]["calls"] == 2 and record["coding_calls"]["calls"] == 6
    assert record["cut_off_by_the_limit"] == 1 and record["second_asks"] == 1
    first, second = record["batches"]
    assert (first["phase"], first["ask"], first["requests"]) == ("first", 1, 5)
    assert (first["read_the_cache"], first["wrote_the_cache"], first["neither"]) == (4, 1, 0)
    assert (second["read_the_cache"], second["wrote_the_cache"]) == (1, 0)
    assert first["seconds_from_creation_to_end"] == 270.5 and first["cost"] > 0
    assert "batch_id" not in json.dumps(record["batches"])
    applied = record["applied_settings"]
    assert {a["thinking"]["display"] for a in applied} == {"omitted"}
    assert {a["effort"] for a in applied} == {"medium"} and {a["cache"] for a in applied} == {"1h"}
    assert {a["api_version"] for a in applied} == {API_VERSION}
    assert {a["temperature"] for a in applied} == {None}
    assert {a["endpoint"] for a in applied} == {
        "https://api.anthropic.com/v1/messages",
        "https://api.anthropic.com/v1/messages/batches",
    }
    assert record["largest_completion_past_the_warm_up"] == 0


def test_an_expired_request_is_sent_once_more_and_never_again(tmp_path, codebook, key):
    # Expired once: sent again, after its own warm-up, and coded.
    api = FakeAnthropic(_answers(codebook), expire={"a1-t2": 1})
    done, run_dir, _ = _batch_run(tmp_path, codebook, api)
    assert api.events == ["sync", ("batch", 5), "sync", ("batch", 1)]
    assert done.outcome.pairs_done == 80 and all(r["code"] for r in _rows(run_dir))
    events = _events(run_dir)
    assert [e["event"] for e in events] == ["start", "warm_up", "resubmit", "warm_up", "end"]
    assert events[2] == {**events[2], "requests": 1, "reasons": {"expired": 1}}
    assert events[3]["phase"] == "resubmit" and events[-1]["resubmitted"] is True
    assert score.run_record(run_dir)["batches"][1]["phase"] == "resubmit"
    # Expired twice: no codes, with the reason, and nothing is sent a third time.
    api = FakeAnthropic(_answers(codebook), expire={"a1-t2": 2})
    done, run_dir, _ = _batch_run(tmp_path, codebook, api, run_id="b2")
    assert api.events == ["sync", ("batch", 5), "sync", ("batch", 1)]
    missing = [r for r in _rows(run_dir) if r["code"] is None]
    assert len(missing) == 16 and {r["id"] for r in missing} == {"W2"}
    assert all(
        "expired, and again when it was sent once more" in r["missing_reason"] for r in missing
    )
    assert {r["finish_reason"] for r in missing} == {"batch_expired"}
    assert done.outcome.missing == 16 and _events(run_dir)[-1]["failed"] == {"expired": 1}
    for path in tagging.part_paths(run_dir):
        path.unlink()
    _batch_run(tmp_path, codebook, api, run_id="b2")
    assert len(api.events) == 4  # the resume reads; it sends nothing


def test_the_budget_stops_a_round_before_it_is_sent(tmp_path, codebook, key):
    api = FakeAnthropic(_answers(codebook))
    budget = reliacode.Budget(cost_limit=0.0001, call_limit=100)
    done, run_dir, _ = _batch_run(tmp_path, codebook, api, budget=budget)
    # The warm-up is made (the first call always is); the round's worst case is refused.
    assert api.events == ["sync"] and done.outcome.stopped == "budget"
    assert done.outcome.detail == "the cost limit" and not tagging.part_paths(run_dir)
    # A failing API stops the run with its reason, after recording the failed call.
    broken = FakeAnthropic(_answers(codebook))
    broken.handler = lambda request: httpx.Response(400, json={"type": "error"})
    done, run_dir, _ = _batch_run(tmp_path, codebook, broken, run_id="b3")
    assert done.outcome.stopped == "backend" and done.outcome.detail == "bad_request"
    assert [e.outcome for e in reliacode.read_ledger(run_dir / tagging.LEDGER)] == ["failed"]


def test_the_round_hook_warms_up_once_per_round_and_keeps_the_lines():
    warmed, echoed = [], []
    rounds = tagging.Rounds(lambda *a: warmed.append(a), lambda: True, echoed.append)
    rounds("Sending 1,204 requests for ask 1 in 2 batches. Worst case: ...")
    rounds("Batch msgbatch_x sent: 1,204 requests (ask 1).")
    assert warmed == [("first", 1, 1204)]
    assert rounds.sent == [{"batch_id": "msgbatch_x", "phase": "first", "ask": 1, "requests": 1204}]
    rounds.covered = True
    rounds("Sending 3 requests for ask 2 in 1 batch.")
    assert len(warmed) == 1 and not rounds.covered  # this round's warm-up was already made
    unsized = tagging.Rounds(lambda *a: warmed.append(a), lambda: False, echoed.append)
    with pytest.raises(tagging.RoundStart) as stop:
        unsized("Sending 1 request for ask 1 in 1 batch.")
    assert (stop.value.ask, stop.value.requests) == (1, 1) and len(echoed) == 3


def test_the_warm_up_text_is_invented_and_long_enough():
    for characters, size in ((1, 0), (500, 0), (26_282, 26_354)):
        text = tagging.warm_up_text(characters, size)
        assert len(text) >= characters and len(text.encode("utf-8")) >= size
        assert text.startswith(f"Title: {tagging.WARM_UP_TITLE}\n\nAbstract: This abstract")
    assert tagging.warm_up_text(10) == tagging.warm_up_text(10)  # always the same text


def test_the_request_sizes_are_reliacodes_own(codebook, monkeypatch):
    settings = _settings(codebook)
    backend = tagging.make_backend(settings)  # no request is sent
    names = list(settings.variables)
    prompt = tagging.unit_prompt(codebook, names)
    texts = ["Abstract: invented", 'Title: "quoted" é\n\nAbstract: ünïcode\ttab', "x" * 999]
    sizes = tagging.request_sizes(codebook, texts, backend, names)
    for n, (text, size) in enumerate(zip(texts, sizes, strict=True), 1):
        body, _ = backend._request(prompt.messages(text), prompt.json_schema)
        line = {"custom_id": f"a1-t{n}", "params": body}
        assert size == len(json.dumps(line, ensure_ascii=False).encode("utf-8")) + 2
    import reliacode.batches as rb

    assert tagging.batches_needed(sizes) == 1 and tagging.batches_needed([]) == 0
    monkeypatch.setattr(rb, "_MAX_BYTES", max(sizes) + 1)
    assert tagging.batches_needed(sizes) == 3
    monkeypatch.setattr(rb, "_MAX_REQUESTS", 1)
    monkeypatch.setattr(rb, "_MAX_BYTES", 10**9)
    assert tagging.batches_needed(sizes) == 3
    requests = [{"custom_id": f"a1-t{n}", "params": {"x": "y" * s}} for n, s in enumerate(sizes, 1)]
    assert len(rb._chunks(requests)) == 3  # the same rule as reliacode's own split


def test_cli_tag_on_the_native_route(tmp_path, monkeypatch, capsys, codebook, key):
    data = kit(tmp_path, monkeypatch)
    api = FakeAnthropic(_answers(codebook))
    real = tagging.make_backend

    def mocked(settings, transport=None):
        return real(settings, transport=httpx.MockTransport(api.handler))

    monkeypatch.setattr(tagging, "make_backend", mocked)
    args = ["--data-dir", str(data), "tag", "--run-id", "native", "--model", MODEL]
    args += ["--model-license", "Anthropic commercial terms"]
    args += ["--base-url", "https://api.anthropic.com", "--api-key-env", "ANTHROPIC_API_KEY"]
    args += ["--works", "gold", "--recipe", "per_unit", "--no-temperature", "--max-tokens", "4000"]
    args += ["--backend", "anthropic", "--batches", "--cache", "1h", "--effort", "medium"]
    args += ["--thinking", json.dumps(THINKING), "--poll-every", "1", "--call-limit", "100"]
    args += ["--cost-limit", "0.5", "--prices", str(PRICES)]
    assert main([*args, "--dry-run"]) == 0
    printed = capsys.readouterr().out
    assert re.search(r"batches: \d+ requests for ask 1, \d+ bytes \(mean \d+", printed)
    assert "in 1 batches" in printed and api.events == []
    assert main(args) == 0
    printed = capsys.readouterr().out
    assert api.events[0] == "sync" and api.events[1][0] == "batch"
    assert "warm-up before first round, ask 1" in printed and "codes discarded" in printed
    assert re.search(r"batch, ask 1: \d+ requests, \d+ succeeded, 0 errored", printed)
    assert "Invented" not in printed and FAKE_KEY not in printed
    manifest = json.loads((data / "interim" / "tags" / "native" / "manifest.json").read_text())
    assert (manifest["backend"], manifest["route"], manifest["effort"]) == (
        "anthropic",
        "batches",
        "medium",
    )
    # The OpenAI-compatible route refuses the native settings, and a bad price file is refused.
    assert main([*args, "--run-id", "x", "--backend", "openai", "--dry-run"]) == 2
    assert "for Anthropic's own API only" in capsys.readouterr().err
    assert main([*args, "--run-id", "x", "--price-in", "1", "--dry-run"]) == 2
    assert "give --prices, or" in capsys.readouterr().err
    other = tmp_path / "prices.json"
    other.write_text(
        json.dumps(
            {
                "currency": "USD",
                "read_on": "2026-11-25",
                "prices": {"m": {"input_per_million": 1, "output_per_million": 1}},
            }
        )
    )
    bad = [*args[: args.index("--prices")], "--prices", str(other)]
    assert main([*bad, "--run-id", "x", "--dry-run"]) == 2
    assert "has no price for claude-haiku-5-5" in capsys.readouterr().err
