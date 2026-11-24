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
        variables=VARIABLES,
        **extra,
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
    assert "dry run: no call is made" in printed and not made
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
    assert "needs --price-in" in capsys.readouterr().err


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
