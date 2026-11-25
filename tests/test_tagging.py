"""The tagging script (commatlas.tagging). Every work here is invented, and every model is
reliacode's FakeBackend: no test opens a network connection."""

import json
import re

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import reliacode
from reliacode.coding import build_prompt

from commatlas import tagging
from commatlas.cli import main
from commatlas.codebook import DEFAULT_CODEBOOK, label, load
from test_codebook import ROOT
from test_coding import kit

VARIABLES = ("primary_topic", "empirical", "method_survey")
MODEL = "fake-model"


@pytest.fixture
def codebook(monkeypatch):
    monkeypatch.chdir(ROOT)
    return load(DEFAULT_CODEBOOK)


def _answer(codebook):
    """A FakeBackend answer: a code of the variable the prompt asks for."""
    codes = {v.name: v.codes for v in codebook.variables}

    def answer(messages):
        name = re.search(r"^Variable: (\w+)", messages[0]["content"], re.M).group(1)
        return json.dumps({"code": codes[name][len(messages[1]["content"]) % len(codes[name])]})

    return answer


def _works(tmp_path):
    """An invented works table: five works in the tagging scope and five that are not."""
    base = {
        "type": "article",
        "tag_language": "en",
        "has_abstract": True,
        "journal_tag_scope": "yes",
        "excluded": False,
        "journal_sjr_quartile": "Q1",
        "publication_year": 2010,
    }
    rows = [
        {**base, "id": f"W{i}", "title": f"Invented title {i}", "abstract": f"Invented text {i}"}
        for i in range(1, 6)
    ]
    rows += [
        {**base, "id": "W6", "type": "book-review", "title": "t", "abstract": "a"},
        {**base, "id": "W7", "journal_tag_scope": "no", "title": "t", "abstract": "a"},
        {**base, "id": "W8", "tag_language": "es", "title": "t", "abstract": "a"},
        {**base, "id": "W9", "has_abstract": False, "title": "t", "abstract": None},
        {**base, "id": "W10", "excluded": True, "title": "t", "abstract": "a"},
    ]
    rows[1]["type"] = "review"
    table = tmp_path / "works.parquet"
    pq.write_table(pa.Table.from_pylist(rows), table)
    return table


def _run(tmp_path, codebook, *, run_id="r1", part_size=2, model=MODEL, **extra):
    table = _works(tmp_path)
    ids = tagging.select_ids("population", table)
    settings = tagging.Settings(
        run_id=run_id,
        model=model,
        model_license="apache-2.0",
        base_url="http://localhost:8000/v1",
        part_size=part_size,
        **{"variables": VARIABLES, **extra},
    )
    manifest = tagging.manifest_for(
        codebook, settings, tagging.selection_record("population", ids), label(codebook)
    )
    run_dir = tmp_path / "tags" / run_id
    return tagging.read_units(table, ids), run_dir, manifest


def _ledger(run_dir, calls):
    return reliacode.Ledger(run_dir / tagging.LEDGER, budget=reliacode.Budget(call_limit=calls))


def test_the_unit_is_the_title_and_the_abstract():
    assert (
        tagging.unit_text(" A title ", "An abstract. ")
        == "Title: A title\n\nAbstract: An abstract."
    )
    assert tagging.unit_text(None, "Only an abstract") == "Abstract: Only an abstract"


def test_the_works_are_the_tagging_scope(tmp_path):
    table = _works(tmp_path)
    assert tagging.select_ids("population", table) == ["W1", "W2", "W3", "W4", "W5"]
    design = [{"id": "W2", "sample": "pilot"}, {"id": "W7", "sample": "pilot"}]
    design.append({"id": "W3", "sample": "gold"})
    assert tagging.select_ids("pilot", table, design=design) == ["W2"]
    assert tagging.select_ids("gold", table, design=design) == ["W3"]
    assert tagging.select_ids(None, table, ids=["W4", "W1", "W4"]) == ["W1", "W4"]
    with pytest.raises(tagging.TaggingError, match="not in the tagging population"):
        tagging.select_ids(None, table, ids=["W1", "W8"])
    with pytest.raises(tagging.TaggingError, match="choose the works"):
        tagging.select_ids("everything", table)


def test_every_work_and_variable_is_coded_in_checked_parts(tmp_path, codebook):
    units, run_dir, manifest = _run(tmp_path, codebook)
    manifest = tagging.open_run(run_dir, manifest)
    backend = reliacode.FakeBackend(_answer(codebook), model=MODEL, tokens=(120, 6))
    outcome = tagging.tag(
        codebook, units, run_dir, manifest, backend=backend, ledger=_ledger(run_dir, 100)
    )
    assert outcome.stopped is None and outcome.pairs_done == outcome.pairs_total == 15
    assert outcome.parts_written == [
        "part-00001.parquet",
        "part-00002.parquet",
        "part-00003.parquet",
    ]
    rows = pq.read_table(run_dir / "parts").to_pylist()
    assert len(rows) == 15 and len({(r["id"], r["variable"]) for r in rows}) == 15
    for r in rows:
        assert r["code"] in codebook.variable(r["variable"]).codes
        assert r["prompt_hash"] == build_prompt(codebook, r["variable"]).hash
        assert r["codebook_hash"] == codebook.content_hash()
        assert (r["model_requested"], r["model_license"]) == (MODEL, "apache-2.0")
        assert r["provenance"] == tagging.PROVENANCE == "llm_generated_unreviewed"
        assert (r["prompt_tokens"], r["completion_tokens"], r["answers"]) == (120, 6, 1)
    # One variable at a time within a part: consecutive calls share their system prompt.
    systems = [call[0]["content"] for call in backend.calls]
    assert systems[0] == systems[1] != systems[2]
    assert len(reliacode.read_ledger(run_dir / tagging.LEDGER)) == 15
    assert tagging.run_summary(run_dir) == {"parts": 3, "rows": 15, "missing": {}}


def test_a_budget_stop_resumes_without_coding_anything_twice(tmp_path, codebook):
    units, run_dir, manifest = _run(tmp_path, codebook)
    manifest = tagging.open_run(run_dir, manifest)
    first = reliacode.FakeBackend(_answer(codebook), model=MODEL)
    outcome = tagging.tag(
        codebook, units, run_dir, manifest, backend=first, ledger=_ledger(run_dir, 7)
    )
    assert outcome.stopped == "budget" and "calls" in outcome.detail
    assert outcome.pairs_coded == 7 and len(first.calls) == 7
    # The same command again, with a higher limit: only the 8 codes left are asked for.
    manifest = tagging.open_run(run_dir, manifest)
    second = reliacode.FakeBackend(_answer(codebook), model=MODEL)
    outcome = tagging.tag(
        codebook, units, run_dir, manifest, backend=second, ledger=_ledger(run_dir, 100)
    )
    assert outcome.stopped is None and outcome.pairs_before == 7 and len(second.calls) == 8
    rows = pq.read_table(run_dir / "parts").to_pylist()
    assert len({(r["id"], r["variable"]) for r in rows}) == len(rows) == 15


def test_an_answer_that_cannot_be_used_is_asked_again_then_left_missing(tmp_path, codebook):
    units, run_dir, manifest = _run(tmp_path, codebook, part_size=10)
    manifest = tagging.open_run(run_dir, manifest)
    backend = reliacode.FakeBackend(lambda messages: "not json", model=MODEL)
    outcome = tagging.tag(
        codebook, units, run_dir, manifest, backend=backend, ledger=_ledger(run_dir, 100)
    )
    assert outcome.missing == 15 and len(backend.calls) == 30
    rows = pq.read_table(run_dir / "parts").to_pylist()
    assert all(r["code"] is None and r["missing_reason"] and r["answers"] == 2 for r in rows)
    assert tagging.run_summary(run_dir)["missing"] == {v: 5 for v in VARIABLES}


def test_a_failing_server_keeps_what_was_coded(tmp_path, codebook):
    units, run_dir, manifest = _run(tmp_path, codebook, part_size=5)
    manifest = tagging.open_run(run_dir, manifest)
    failure = reliacode.BackendError("no server", reason="no_server", endpoint="fake")
    good = json.dumps({"code": "health"})
    answers = [good] * 5 + [failure]
    backend = reliacode.FakeBackend(answers, model=MODEL)
    outcome = tagging.tag(
        codebook, units, run_dir, manifest, backend=backend, ledger=_ledger(run_dir, 100)
    )
    assert outcome.stopped == "backend" and outcome.detail == "no_server"
    assert outcome.pairs_coded == 5  # primary_topic for the five works, written in part 1
    rows = pq.read_table(run_dir / "parts").to_pylist()
    assert {r["variable"] for r in rows} == {"primary_topic"}


def test_a_resume_with_other_settings_is_refused(tmp_path, codebook):
    _, run_dir, manifest = _run(tmp_path, codebook)
    tagging.open_run(run_dir, manifest)
    _, _, other = _run(tmp_path, codebook, model="another-model")
    with pytest.raises(tagging.TaggingError, match="other settings \\(model\\)"):
        tagging.open_run(run_dir, other)


def test_a_part_that_fails_its_check_stops_the_run(tmp_path, codebook):
    units, run_dir, manifest = _run(tmp_path, codebook)
    manifest = tagging.open_run(run_dir, manifest)
    backend = reliacode.FakeBackend(_answer(codebook), model=MODEL)
    tagging.tag(codebook, units, run_dir, manifest, backend=backend, ledger=_ledger(run_dir, 100))
    path = run_dir / "parts" / "part-00002.parquet"
    rows = pq.read_table(path).to_pylist()
    rows[0]["code"] = "not-a-code"
    pq.write_table(pa.Table.from_pylist(rows, schema=tagging.ROW_SCHEMA), path)
    problems, _ = tagging.check_part(path, codebook, manifest, {w for w, _ in units}, set())
    where = f"part-00002.parquet: {rows[0]['id']} {rows[0]['variable']}"
    assert problems == [f"{where}: the code is not one of the variable's codes"]
    with pytest.raises(tagging.TaggingError, match="move it out"):
        tagging.tag(
            codebook, units, run_dir, manifest, backend=backend, ledger=_ledger(run_dir, 200)
        )


def test_cli_tag_prints_no_text_and_a_dry_run_makes_no_call(
    tmp_path, monkeypatch, capsys, codebook
):
    data = kit(tmp_path, monkeypatch)
    made = []

    def fake(settings):
        made.append(reliacode.FakeBackend(_answer(codebook), model=settings.model, tokens=(90, 5)))
        return made[-1]

    monkeypatch.setattr(tagging, "make_backend", fake)
    base = ["--data-dir", str(data), "tag", "--run-id", "test-run", "--model", MODEL]
    base += ["--model-license", "apache-2.0", "--base-url", "http://localhost:11434/v1"]
    args = [*base, "--works", "gold", "--variables", *VARIABLES, "--call-limit", "1000"]
    assert main([*args, "--dry-run"]) == 0
    printed = capsys.readouterr().out
    assert "0 calls would be refused" in printed and "no call is made" in printed and not made
    assert not (data / "interim" / "tags").exists()
    priced = ["--price-in", "0", "--price-out", "0", "--prices-read-on", "2026-11-24"]
    assert main([*args, *priced, "--cost-limit", "1"]) == 0
    printed = capsys.readouterr().out
    assert re.search(r"coded \d+ this start", printed) and "cost 0.0000 USD" in printed
    run_dir = data / "interim" / "tags" / "test-run"
    for where in (printed, (run_dir / tagging.LEDGER).read_text(encoding="utf-8")):
        assert "Invented" not in where and "title" not in where.lower()
    events = [json.loads(line)["event"] for line in (run_dir / tagging.INVOCATIONS).open()]
    assert events == ["start", "end"]
    # A second start finds everything done and makes no call.
    assert main([*args]) == 0
    assert len(made) == 2 and made[0].calls and not made[1].calls
    assert "coded 0 this start" in capsys.readouterr().out
    # The budget is required, and a cost limit needs the prices.
    with pytest.raises(SystemExit):
        main([*base, "--works", "gold"])
    assert main([*args, "--cost-limit", "1"]) == 2
    assert "a cost limit needs the prices" in capsys.readouterr().err
    # Extra request fields must be one JSON object.
    assert main([*args, "--extra-body", '["low"]', "--dry-run"]) == 2
    assert "should be a JSON object" in capsys.readouterr().err
    assert main([*args, "--extra-body", "{not json", "--dry-run"]) == 2
    good = '{"reasoning": {"effort": "low"}}'
    assert main([*args, "--run-id", "other-run", "--extra-body", good, "--dry-run"]) == 0
    capsys.readouterr()
    # One call per work: the dry run counts works, and names the unit prompt.
    assert main([*args, "--run-id", "unit-run", "--recipe", "per_unit", "--dry-run"]) == 0
    printed = capsys.readouterr().out
    assert "one call per work; unit prompt sha256:" in printed and "0 calls would be" in printed
    assert main([*args, "--run-id", "unit-run", "--recipe", "per_unit"]) == 0
    printed = capsys.readouterr().out
    # This fake answers one variable a call, so every unit answer lacks fields: both asks.
    assert "served by {}" in printed and "'no field for empirical': 12" in printed


def test_the_part_check_names_every_kind_of_problem(tmp_path, codebook):
    units, run_dir, manifest = _run(tmp_path, codebook)
    manifest = tagging.open_run(run_dir, manifest)
    ids = {w for w, _ in units}
    good = tagging.rows_of(
        reliacode.code(
            codebook,
            {"W1": "Abstract: invented"},
            backend=reliacode.FakeBackend(_answer(codebook), model=MODEL),
            variables=["empirical"],
        ).results,
        manifest,
    )[0]
    rows = [
        {**good, "variable": "method_other"},
        {**good, "id": "W99"},
        good,
        {**good, "code": None, "missing_reason": None, "id": "W2"},
        {**good, "id": "W3", "prompt_hash": "sha256:" + "0" * 64, "model_requested": "other"},
    ]
    path = tmp_path / "part.parquet"
    pq.write_table(pa.Table.from_pylist(rows, schema=tagging.ROW_SCHEMA), path)
    problems, pairs = tagging.check_part(path, codebook, manifest, ids, {("W1", "empirical")})
    kinds = [p.split(": ")[-1] for p in problems]
    assert kinds == [
        "not a variable of this run",
        "not a work of this run",
        "coded twice",
        "no code and no reason",
        "another prompt hash",
        "another model_requested",
    ]
    assert pairs == {
        ("W99", "empirical"),
        ("W1", "empirical"),
        ("W2", "empirical"),
        ("W3", "empirical"),
    }
    (tmp_path / "junk.parquet").write_text("not parquet", encoding="utf-8")
    assert (
        "cannot be read"
        in tagging.check_part(tmp_path / "junk.parquet", codebook, manifest, ids, set())[0][0]
    )
    pq.write_table(pa.table({"id": ["W1"]}), path)
    assert "columns" in tagging.check_part(path, codebook, manifest, ids, set())[0][0]
    # A part that would code a pair twice is renamed .bad after writing.
    with pytest.raises(tagging.TaggingError, match="failed its check after writing"):
        tagging.write_part(run_dir, [good], codebook, manifest, ids, {("W1", "empirical")})
    assert (run_dir / "parts" / "part-00001.bad").exists()
    with pytest.raises(tagging.TaggingError, match="not in the table"):
        tagging.read_units(tmp_path / "works.parquet", ["W1", "W404"])


def test_the_backend_is_reliacodes_openai_compatible_one_and_sends_nothing_when_made():
    settings = tagging.Settings(
        run_id="r",
        model="qwen3:4b",
        model_license="apache-2.0",
        base_url="http://localhost:11434/v1",
        api_key_env="SOME_KEY_NAME",
        seed=7,
    )
    backend = tagging.make_backend(settings)
    assert isinstance(backend, reliacode.OpenAICompatibleBackend)
    assert backend.endpoint == "http://localhost:11434/v1/chat/completions"
    assert (backend.model, backend.api_key_env, backend.seed) == ("qwen3:4b", "SOME_KEY_NAME", 7)
    backend.close()


def test_a_missing_token_count_is_never_written_as_zero(tmp_path, codebook):
    _, run_dir, manifest = _run(tmp_path, codebook)
    manifest = tagging.open_run(run_dir, manifest)
    run = reliacode.code(
        codebook,
        {"W1": "Abstract: invented"},
        backend=reliacode.FakeBackend(_answer(codebook), model=MODEL),
        variables=["empirical"],
    )
    row = tagging.rows_of(run.results, manifest)[0]
    assert row["prompt_tokens"] is None and row["completion_tokens"] is None


def test_a_unit_that_cannot_fit_the_context_is_refused_and_counted(tmp_path, codebook):
    units, run_dir, manifest = _run(tmp_path, codebook, context_tokens=4000, max_tokens=64)
    long = "word " * 5000  # an invented unit far longer than the context
    units = [*units[:2], ("W3", f"Abstract: {long}")]
    manifest = tagging.open_run(run_dir, manifest)
    backend = reliacode.FakeBackend(_answer(codebook), model=MODEL)
    outcome = tagging.tag(
        codebook,
        units,
        run_dir,
        manifest,
        backend=backend,
        ledger=_ledger(run_dir, 100),
        count_tokens=lambda messages: sum(len(m["content"].split()) for m in messages),
    )
    rows = pq.read_table(run_dir / "parts").to_pylist()
    refused = [r for r in rows if r["finish_reason"] == "refused"]
    assert outcome.refused == len(refused) == 3 and {r["id"] for r in refused} == {"W3"}
    assert all(r["code"] is None and r["missing_reason"].startswith("refused:") for r in refused)
    assert len(backend.calls) == 6  # the refused unit was never sent, and nothing was cut short
    assert len({(r["id"], r["variable"]) for r in rows}) == 9
    # Without a counter, the UTF-8 bytes bound the tokens.
    assert tagging.byte_bound([{"role": "user", "content": "é"}]) == 2 + 16


def test_several_workers_code_everything_once(tmp_path, codebook):
    units, run_dir, manifest = _run(tmp_path, codebook, part_size=5)
    manifest = tagging.open_run(run_dir, manifest)
    backend = reliacode.FakeBackend(_answer(codebook), model=MODEL, tokens=(50, 5))
    ledger = tagging.LockedLedger(run_dir / tagging.LEDGER, budget=reliacode.Budget(call_limit=99))
    outcome = tagging.tag(
        codebook, units, run_dir, manifest, backend=backend, ledger=ledger, workers=3
    )
    assert outcome.stopped is None and outcome.pairs_done == 15 and len(backend.calls) == 15
    rows = pq.read_table(run_dir / "parts").to_pylist()
    assert len({(r["id"], r["variable"]) for r in rows}) == len(rows) == 15
    assert len(reliacode.read_ledger(run_dir / tagging.LEDGER)) == 15


def test_the_key_is_loaded_into_the_process_by_name_and_never_shown(tmp_path, monkeypatch, capsys):
    from commatlas import config

    secrets = tmp_path / "secrets.env"
    secrets.write_text("OTHER=1\nSOME_TEST_KEY='invented-value-123'\n", encoding="utf-8")
    secrets.chmod(0o600)
    monkeypatch.setenv(config.SECRETS_FILE_ENV, str(secrets))
    monkeypatch.delenv("SOME_TEST_KEY", raising=False)
    assert config.load_named_secret("SOME_TEST_KEY") is True
    assert __import__("os").environ["SOME_TEST_KEY"] == "invented-value-123"
    monkeypatch.delenv("SOME_TEST_KEY")
    assert config.load_named_secret("NOT_THERE") is False
    assert "invented-value" not in capsys.readouterr().out


def test_cli_tag_reads_a_table_of_units_and_records_the_server(
    tmp_path, monkeypatch, capsys, codebook
):
    table = _works(tmp_path)
    units = tmp_path / "units.parquet"
    pq.write_table(pq.read_table(table, columns=["id", "title", "abstract"]).slice(0, 3), units)
    ids = tmp_path / "ids.txt"
    ids.write_text("W1\nW2\n", encoding="utf-8")
    server = tmp_path / "server.json"
    server.write_text(json.dumps({"software": "vllm", "dtype": "half"}), encoding="utf-8")
    longest = tmp_path / "longest.json"
    longest.write_text(json.dumps({"longest_unit_characters": 26329}), encoding="utf-8")
    made = []

    def fake(settings):
        made.append(reliacode.FakeBackend(_answer(codebook), model=settings.model))
        return made[-1]

    monkeypatch.setattr(tagging, "make_backend", fake)
    run_dir = tmp_path / "run"
    args = ["--data-dir", str(tmp_path / "data"), "tag", "--run-id", "k1", "--model", MODEL]
    args += ["--model-license", "apache-2.0", "--base-url", "http://localhost:8000/v1"]
    args += ["--units", str(units), "--ids", str(ids), "--run-dir", str(run_dir)]
    args += ["--variables", *VARIABLES, "--call-limit", "100", "--context-tokens", "16384"]
    args += ["--server-json", str(server), "--longest-unit-json", str(longest), "--workers", "2"]
    args += ["--model-revision", "abc123"]
    assert main(args) == 0
    printed = capsys.readouterr().out
    assert "26329 characters" in printed and "Invented" not in printed
    manifest = json.loads((run_dir / tagging.MANIFEST).read_text(encoding="utf-8"))
    assert manifest["server"] == {"software": "vllm", "dtype": "half"}
    assert (manifest["context_tokens"], manifest["model_revision"]) == (16384, "abc123")
    assert manifest["selection"]["works"] == 2 and len(made[0].calls) == 6
    ids.write_text("W1\nW9\n", encoding="utf-8")
    assert main([*args[:-2], "--model-revision", "abc123"]) == 2
    assert "not in units.parquet" in capsys.readouterr().err


def test_the_longest_unit_is_counted_without_its_text(tmp_path, codebook):
    table = _works(tmp_path)
    record = tagging.longest_unit(codebook, table, ["W1", "W2"])
    assert record["works"] == 2 and record["longest_unit_characters"] == len(
        tagging.unit_text("Invented title 1", "Invented text 1")
    )
    assert record["largest_call_byte_bound_tokens"] > record["longest_unit_bytes"]


def test_the_budget_stays_exact_with_calls_in_flight(tmp_path, codebook):
    import threading
    import time

    lock = threading.Lock()
    seen = {"now": 0, "most": 0}

    def slow(messages):
        with lock:
            seen["now"] += 1
            seen["most"] = max(seen["most"], seen["now"])
        time.sleep(0.01)
        with lock:
            seen["now"] -= 1
        return _answer(codebook)(messages)

    for limit, kwargs in ((7, {"call_limit": 7}), (4, {"token_limit": 500})):
        (tmp_path / str(limit)).mkdir()
        units, run_dir, manifest = _run(tmp_path / str(limit), codebook, part_size=5)
        manifest = tagging.open_run(run_dir, manifest)
        backend = reliacode.FakeBackend(slow, model=MODEL, tokens=(100, 5))
        ledger = tagging.LockedLedger(run_dir / tagging.LEDGER, budget=reliacode.Budget(**kwargs))
        outcome = tagging.tag(
            codebook, units, run_dir, manifest, backend=backend, ledger=ledger, workers=4
        )
        # 7 calls for a call limit of 7; for 500 tokens of 105-token calls, 4 (a fifth would
        # pass it). Never one more, though 4 threads ask at once.
        assert outcome.stopped == "budget" and len(backend.calls) == limit, kwargs
        assert len(reliacode.read_ledger(run_dir / tagging.LEDGER)) == limit
    assert seen["most"] > 1  # the calls did overlap


def test_the_ledger_counters_the_lock_reads_still_exist(tmp_path):
    ledger = tagging.LockedLedger(tmp_path / "l.jsonl", budget=reliacode.Budget(call_limit=1))
    for name in ("_calls", "_tokens", "_cost", "_largest_tokens", "_largest_cost"):
        assert hasattr(ledger, name), name


def test_the_token_counter_renders_the_template_then_tokenizes():
    class Tok:
        """A fake tokenizer whose apply_chat_template(tokenize=True) returns a dict, as
        transformers 5 does: len() of that would count its keys."""

        def apply_chat_template(self, messages, tokenize=False, add_generation_prompt=True):
            text = "".join(f"<s>{m['role']}\n{m['content']}</s>" for m in messages) + "<s>a\n"
            return {"input_ids": [1, 2], "attention_mask": [1, 1]} if tokenize else text

        def __call__(self, text, add_special_tokens=False):
            return {"input_ids": text.split()}

    count = tagging.token_counter_for(Tok())
    messages = [{"role": "system", "content": "a b c"}, {"role": "user", "content": "d e"}]
    assert count(messages) == len(Tok().apply_chat_template(messages).split()) == 6  # not 2 keys


def _chat_handler(sent, *, model="claude-haiku-5-5", content='{"code": "x"}', extra=None):
    """A mock chat-completions server that keeps every request body it gets."""
    import httpx

    def handler(request):
        sent.append(json.loads(request.content))
        body = {
            "id": "x",
            "model": model,
            "choices": [
                {"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13},
            **(extra or {}),
        }
        return httpx.Response(200, json=body)

    return handler


def test_a_model_that_refuses_temperature_gets_none_sent_by_reliacode_itself():
    import httpx

    sent = []
    settings = tagging.Settings(
        run_id="r",
        model="claude-haiku-5-5",
        model_license="x",
        base_url="https://example.invalid/v1",
        temperature=None,
    )
    backend = tagging.make_backend(settings, httpx.MockTransport(_chat_handler(sent)))
    # The wrapper is retired: reliacode's own backend leaves the field out (temperature=None).
    assert type(backend) is reliacode.OpenAICompatibleBackend
    assert not hasattr(tagging, "NoTemperatureBackend")
    response = backend.complete([{"role": "user", "content": "invented"}])
    assert "temperature" not in sent[0] and "seed" not in sent[0]
    assert response.parameters.temperature is None and response.text == '{"code": "x"}'
    # With a temperature, the field is sent and recorded.
    plain = tagging.make_backend(
        tagging.Settings(**{**settings.__dict__, "temperature": 0.0}),
        httpx.MockTransport(_chat_handler(sent)),
    )
    assert plain.complete([{"role": "user", "content": "invented"}]).parameters.temperature == 0
    assert sent[1]["temperature"] == 0


def test_extra_request_fields_are_sent_and_recorded_with_every_call():
    import httpx

    sent = []
    extra = {
        "provider": {"only": ["example/fp4"], "allow_fallbacks": False, "data_collection": "deny"},
        "reasoning": {"effort": "low"},
    }
    settings = tagging.Settings(
        run_id="r",
        model="open/model",
        model_license="apache-2.0",
        base_url="https://example.invalid/v1",
        temperature=None,
        seed=7,
        extra_body=extra,
    )
    backend = tagging.make_backend(settings, httpx.MockTransport(_chat_handler(sent)))
    response = backend.complete([{"role": "user", "content": "invented"}])
    assert sent[0]["provider"] == extra["provider"] and sent[0]["reasoning"] == {"effort": "low"}
    assert sent[0]["seed"] == 7 and "temperature" not in sent[0]
    assert response.parameters.extra_body == extra


def test_a_manifest_from_before_the_extra_fields_still_resumes(tmp_path, codebook):
    _, run_dir, manifest = _run(tmp_path, codebook)
    assert manifest["extra_body"] == {}
    old = {k: v for k, v in manifest.items() if k != "extra_body"}
    tagging.open_run(run_dir, old)
    assert tagging.open_run(run_dir, manifest)["run_id"] == "r1"
    other = {**manifest, "extra_body": {"reasoning": {"effort": "low"}}}
    with pytest.raises(tagging.TaggingError, match="extra_body"):
        tagging.open_run(run_dir, other)


# -- one call per work ---------------------------------------------------------------------------

#: An answer for every variable that follows every cross-variable rule.
GOOD_WORK = {
    "primary_topic": "political",
    "secondary_topic_1": "health",
    "secondary_topic_2": "none",
    "empirical": "empirical",
    "primary_method": "survey",
}


def _unit_answer(codebook, **changes):
    """A FakeBackend answer to the unit prompt: one code for every variable."""
    flags = [v.name for v in codebook.variables if v.name.startswith("method_")]
    work = {**dict.fromkeys(flags, "absent"), "method_survey": "present", **GOOD_WORK, **changes}
    return lambda messages: json.dumps({v.name: work[v.name] for v in codebook.variables})


def _unit_run(tmp_path, codebook, **extra):
    names = tuple(v.name for v in codebook.variables)
    return _run(tmp_path, codebook, variables=names, recipe="per_unit", **{"part_size": 3, **extra})


def test_one_call_per_work_codes_every_variable_with_the_rules(tmp_path, codebook):
    from test_coding import UNIT_PROMPT_HASH

    units, run_dir, manifest = _unit_run(tmp_path, codebook)
    assert manifest["recipe"] == "per_unit" and manifest["unit_prompt"]["version"] == 1
    assert manifest["unit_prompt"]["hash"] == UNIT_PROMPT_HASH
    assert set(manifest["prompt_hashes"].values()) == {UNIT_PROMPT_HASH}
    assert len(manifest["unit_prompt"]["rules"]) == 7
    manifest = tagging.open_run(run_dir, manifest)
    backend = reliacode.FakeBackend(_unit_answer(codebook), model=MODEL, tokens=(900, 40))
    outcome = tagging.tag(
        codebook, units, run_dir, manifest, backend=backend, ledger=_ledger(run_dir, 100)
    )
    assert outcome.stopped is None and outcome.pairs_done == 5 * 16 and outcome.missing == 0
    assert len(backend.calls) == 5  # one call per work, no second ask
    rows = [r for p in tagging.part_paths(run_dir) for r in pq.read_table(p).to_pylist()]
    assert len(rows) == 80 and {r["prompt_hash"] for r in rows} == {UNIT_PROMPT_HASH}
    # The shared call's tokens are on each work's first row only, so a sum counts it once.
    assert sum(r["prompt_tokens"] or 0 for r in rows) == 5 * 900
    firsts = [r for r in rows if r["prompt_tokens"] is not None]
    assert [r["variable"] for r in firsts] == ["primary_topic"] * 5
    lines = reliacode.read_ledger(run_dir / tagging.LEDGER)
    assert len(lines) == 5 and all("+" in e.variable for e in lines)
    # Resuming finds every work done and makes no call.
    again = tagging.tag(
        codebook, units, run_dir, manifest, backend=backend, ledger=_ledger(run_dir, 100)
    )
    assert again.pairs_coded == 0 and len(backend.calls) == 5


def test_a_rule_broken_twice_leaves_its_variables_missing_with_the_reason(tmp_path, codebook):
    units, run_dir, manifest = _unit_run(tmp_path, codebook)
    manifest = tagging.open_run(run_dir, manifest)
    # Every answer repeats the primary topic as the first secondary topic (rule 1).
    answer = _unit_answer(codebook, secondary_topic_1="political")
    backend = reliacode.FakeBackend(answer, model=MODEL, tokens=(900, 40))
    with tagging.AskProblems() as asks:
        outcome = tagging.tag(
            codebook, units, run_dir, manifest, backend=backend, ledger=_ledger(run_dir, 100)
        )
    assert len(backend.calls) == 10 and outcome.missing == 5 * 2  # primary_topic, secondary_topic_1
    assert asks.kinds == {"rule 1 is broken": 10}
    rows = [r for p in tagging.part_paths(run_dir) for r in pq.read_table(p).to_pylist()]
    missing = [r for r in rows if r["code"] is None]
    assert {r["variable"] for r in missing} == {"primary_topic", "secondary_topic_1"}
    sentence = manifest["unit_prompt"]["rules"][0][0]
    assert all(f"The codes break this rule: {sentence}" in r["missing_reason"] for r in missing)
    assert {r["answers"] for r in rows} == {2}
    # The tokens of both asks are on each work's first row.
    assert sum(r["prompt_tokens"] or 0 for r in rows) == 10 * 900


def test_one_call_per_work_with_workers_refusals_and_a_partial_work(tmp_path, codebook):
    units, run_dir, manifest = _unit_run(tmp_path, codebook, workers=2)
    manifest = tagging.open_run(run_dir, manifest)
    backend = reliacode.FakeBackend(_unit_answer(codebook), model=MODEL, tokens=(900, 40))
    outcome = tagging.tag(
        codebook,
        units,
        run_dir,
        manifest,
        backend=backend,
        ledger=_ledger(run_dir, 100),
        workers=2,
    )
    assert outcome.pairs_done == 80 and len(backend.calls) == 5
    # A work coded for some variables only cannot be finished with one call per work.
    first = tagging.part_paths(run_dir)[0]
    rows = pq.read_table(first).to_pylist()
    pq.write_table(pa.Table.from_pylist(rows[1:], schema=tagging.ROW_SCHEMA), first)
    with pytest.raises(tagging.TaggingError, match="some variables only"):
        tagging.tag(
            codebook, units, run_dir, manifest, backend=backend, ledger=_ledger(run_dir, 100)
        )
    # A work that cannot fit the context is refused for every variable, and no call is made.
    small, small_dir, small_manifest = _unit_run(tmp_path, codebook, run_id="r2", context_tokens=99)
    small_manifest = tagging.open_run(small_dir, small_manifest)
    quiet = reliacode.FakeBackend(_unit_answer(codebook), model=MODEL)
    refused = tagging.tag(
        codebook, small, small_dir, small_manifest, backend=quiet, ledger=_ledger(small_dir, 10)
    )
    assert refused.refused == 80 and len(quiet.calls) == 0
    # The manifest's unit prompt must be the one the run would send.
    other = {**small_manifest, "unit_prompt": {**small_manifest["unit_prompt"], "hash": "x"}}
    with pytest.raises(tagging.TaggingError, match="unit prompt"):
        tagging.tag(codebook, small, small_dir, other, backend=quiet, ledger=_ledger(small_dir, 1))


def test_an_unknown_recipe_is_refused(tmp_path, codebook):
    with pytest.raises(tagging.TaggingError, match="recipe"):
        _run(tmp_path, codebook, recipe="per_paragraph")


def test_the_ask_problems_follow_reliacodes_log_lines_for_both_recipes(tmp_path, codebook):
    # One call per variable: an answer outside the codes is asked again.
    with tagging.AskProblems() as asks:
        reliacode.code(
            codebook,
            {"X": "Abstract: invented"},
            backend=reliacode.FakeBackend(['{"code": "maybe"}', '{"code": "empirical"}']),
            variables=["empirical"],
        )
    assert asks.kinds == {"the code in the answer is not one of the codes": 1}
    # One call per work: an answer that is not JSON names that kind.
    with tagging.AskProblems() as asks:
        reliacode.code(
            codebook,
            {"X": "Abstract: invented"},
            backend=reliacode.FakeBackend(["not json", _unit_answer(codebook)([])]),
            recipe="per_unit",
        )
    assert asks.kinds == {"the answer is not a JSON object": 1}
    # The handler is removed when the block ends.
    import logging

    assert not any(
        isinstance(h, tagging.AskProblems) for h in logging.getLogger("reliacode.coding").handlers
    )


def test_the_response_tally_counts_who_served_and_the_cached_tokens(tmp_path, codebook):
    import httpx

    sent = []
    content = _unit_answer(codebook)([])
    served = {
        "provider": "ExampleCo",
        "usage": {
            "prompt_tokens": 1000,
            "completion_tokens": 50,
            "prompt_tokens_details": {"cached_tokens": 800},
        },
    }
    tally = tagging.ResponseTally(
        httpx.MockTransport(_chat_handler(sent, content=content, extra=served))
    )
    units, run_dir, manifest = _unit_run(tmp_path, codebook)
    settings = tagging.Settings(
        run_id="r1",
        model=MODEL,
        model_license="apache-2.0",
        base_url="http://localhost:8000/v1",
        variables=tuple(v.name for v in codebook.variables),
        recipe="per_unit",
        part_size=3,
        temperature=None,
        extra_body={"provider": {"only": ["exampleco"], "allow_fallbacks": False}},
    )
    done = tagging.execute(
        codebook,
        units,
        run_dir,
        manifest,
        budget=reliacode.Budget(call_limit=20),
        settings=settings,
        inner_transport=tally,
    )
    end = json.loads((run_dir / tagging.INVOCATIONS).read_text().splitlines()[-1])
    assert done.outcome.pairs_done == 80 and len(sent) == 5
    assert end["served_by"] == {"ExampleCo": 5} and end["cached_prompt_tokens"] == 4000
    assert end["answers_reporting_cached_tokens"] == 5 and end["ask_problems"] == {}
    assert all(body["provider"]["only"] == ["exampleco"] for body in sent)
    assert all("temperature" not in body for body in sent)
    # An answer without a provider (Anthropic's) and a body that is not JSON are still counted.
    plain = tagging.ResponseTally(
        httpx.MockTransport(lambda request: httpx.Response(200, text="x"))
    )
    with httpx.Client(transport=plain) as client:
        client.post("http://localhost:8000/v1/chat/completions", json={})
    assert plain.summary()["served_by"] == {} and plain.summary()["cached_prompt_tokens"] == 0
    anthropic = tagging.ResponseTally(httpx.MockTransport(_chat_handler([])))
    with httpx.Client(transport=anthropic) as client:
        client.post("http://localhost:8000/v1/chat/completions", json={})
    assert anthropic.summary()["served_by"] == {tagging.ResponseTally.NOT_GIVEN: 1}
