"""The reporting study's coding kit and the model's reading. Every work, text and code here is
invented, and the API is a mock: nothing reaches the network."""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import pytest
import reliacode

from commatlas import codebook as codebooks
from commatlas import coding, content, reporting, reporting_choice, reporting_cli, tagging, tei
from commatlas import reporting_coding as kit
from commatlas import reporting_model as model
from commatlas.config import Paths
from test_tagging_batches import PRICES, FakeAnthropic

ROOT = Path(__file__).resolve().parents[1]
FREEZE = ROOT / "data" / "gold" / "freeze_2026-11-25.json"

EMPTY = {
    "empirical": "empirical",
    "human_coding": "none",
    "automated_coding": "none",
    "data_sharing": "not_mentioned",
    "code_sharing": "not_mentioned",
    "preregistration": "none",
}
CODED = {
    "empirical": "empirical",
    "human_coding": "quantitative",
    "coders": "two",
    "reliability_reported": "figure",
    "reliability_index": "kappa",
    "reliability_level": "every_variable",
    "reliability_lowest": "from_70_to_79",
    "reliability_sample": "size_only",
    "codebook_shared": "not_mentioned",
    "automated_coding": "none",
    "automated_validation": "not_applicable",
    "data_sharing": "on_request",
    "code_sharing": "not_mentioned",
    "preregistration": "none",
}


@pytest.fixture(scope="module")
def codebook():
    return codebooks.load(ROOT / kit.CODEBOOK)


@pytest.fixture(scope="module")
def names(codebook):
    return [v.name for v in codebook.variables]


@pytest.fixture(scope="module")
def terms():
    return kit.Terms(kit.read_terms(ROOT / "data" / "reporting" / "terms_v1.csv"))


# -- the codebook and its rules -------------------------------------------------------------------


def test_the_codebook_has_the_studys_fourteen_variables(codebook, names):
    assert codebook.name == kit.CODEBOOK_NAME and len(names) == 14
    assert [len(v.categories) for v in codebook.variables] == [
        2,
        3,
        5,
        5,
        7,
        4,
        4,
        4,
        4,
        4,
        4,
        5,
        4,
        3,
    ]
    for variables in (text_vars for _, text_vars, _ in kit.RULES):
        assert set(variables) <= set(names)
    # A variable comes after those it depends on: ``fill`` and ``settle`` rest on it.
    order = {n: i for i, n in enumerate(names)}
    assert order["empirical"] < order["human_coding"] < order["reliability_reported"]
    assert all(order["reliability_reported"] < order[n] for n in kit.FOLLOW_FIGURE)
    assert order["automated_coding"] < order["automated_validation"]


def test_an_unnamed_index_stands_apart_from_agreement_only(codebook):
    codes = codebook.variable("reliability_index").codes
    assert codes[4:] == ("agreement_only", "not_named", "none")


def test_each_codebook_gets_its_own_rules(codebook, names):
    ours = tagging.unit_rules(codebook, names)
    assert [r.text for r in ours] == [text for text, _, _ in kit.RULES]
    main = codebooks.load(ROOT / codebooks.DEFAULT_CODEBOOK)
    theirs = tagging.unit_rules(main, [v.name for v in main.variables])
    assert [r.text for r in theirs] == [text for text, _ in coding.RULE_SENTENCES]


@pytest.mark.parametrize(
    ("change", "broken"),
    [
        ({}, []),
        ({"empirical": "not_empirical"}, ["human_coding"]),
        ({"human_coding": "none"}, list(kit.FOLLOW_HUMAN_CODING)),
        ({"coders": "not_applicable"}, ["coders"]),
        ({"reliability_reported": "words_only"}, list(kit.FOLLOW_FIGURE)),
        ({"reliability_index": "none"}, ["reliability_index"]),
        ({"automated_coding": "machine_learning"}, ["automated_validation"]),
        ({"automated_validation": "other_check"}, ["automated_validation"]),
    ],
)
def test_the_sheets_check_and_the_models_rules_say_the_same(codebook, change, broken):
    codes = {**CODED, **change}
    assert [v for v, _ in kit.rule_problems(codes)] == broken
    holds = [
        r.check({v: codes[v] for v in r.variables}) for r in kit.cross_variable_rules(codebook)
    ]
    assert all(holds) == (not broken)


def test_blank_cells_that_follow_are_filled_and_nothing_else(names):
    full, filled = kit.fill(EMPTY, names)
    assert filled == 8 and kit.rule_problems(full) == [] and all(full.values())
    assert full["coders"] == "not_applicable" and full["reliability_index"] == "none"
    essay, _ = kit.fill({"empirical": "not_empirical"}, names)
    assert essay["human_coding"] == "none" and essay["automated_validation"] == "not_applicable"
    assert essay["data_sharing"] == ""  # it does not follow from anything
    assert kit.fill({**EMPTY, "coders": "one"}, names)[0]["coders"] == "one"  # never changed


# -- the terms and the pages ----------------------------------------------------------------------


def test_terms_are_whole_words_in_any_spacing_and_the_longest_wins(terms):
    marked = terms.mark(
        "Krippendorff\u2019s alpha; inter\u2010coder checks; data   availability <b>"
    )
    assert '<mark class="reliability">Krippendorff</mark>' in marked
    assert '<mark class="reliability">inter\u2010coder</mark>' in marked
    assert '<mark class="data">data   availability</mark>' in marked and "&lt;b&gt;" in marked
    assert "<mark" not in terms.mark("The decoder accodeds a kapp.")
    assert terms.mark("osf.io") == '<mark class="data">osf.io</mark>'


def test_the_gold_sets_word_rule_takes_data_code_and_registration_only(terms):
    assert terms.gold_rule("The study was pre-registered.")
    assert terms.gold_rule("Files are on GitHub.")
    assert not terms.gold_rule("Two coders used a codebook; kappa was .80.")
    assert set(terms.themes) == set(kit.THEME_COLORS)


DOC = tei.Document(
    title="An invented study of posters",
    abstract=("We coded posters.",),
    body=[tei.Section("Method", ("Two coders coded 80 posters. Kappa was .75.",))],
    tables=[tei.Table("Agreement", (("Tone", ".75"), ("Color <x>", ".90")))],
    notes=["Data are available from the author."],
    back=[tei.Section("", ("No funding.",), "funding")],
)


def test_a_page_holds_the_whole_text_and_loads_nothing(terms):
    page = kit.reading_page("W1", 3, "An invented study of posters", DOC, terms)
    unmarked = re.sub(r"</?mark[^>]*>", "", page)
    plain = re.sub(r"<[^>]+>", " ", unmarked)
    for text in ("An invented study of posters", "We coded posters.", "Kappa was .75.", "Funding"):
        assert text in plain
    assert "Color &lt;x&gt;" in page and "default-src 'none'" in page
    assert not re.search(r"(?:src|href)=\"(?!#|index\.html)", page) and "http" not in plain
    # Every word that the model reads stands on the page too.
    read = set(re.findall(r"\w+", tei.full_text("An invented study of posters", DOC).lower()))
    assert read - set(re.findall(r"\w+", plain.lower())) <= {"title", "table"}


def test_the_guide_explains_every_variable(codebook, names):
    guide = kit.guide_page(codebook, codebooks.label(codebook))
    assert all(f"<code>{n}</code>" in guide for n in names)
    assert all(text in guide for text, _, _ in kit.RULES)


# -- a coder's sheet ------------------------------------------------------------------------------

IDS = ["W3", "W1", "W2"]


def fill_sheet(path, rows, header="coding"):
    from openpyxl import load_workbook

    wb = load_workbook(path)
    ws = wb[header]
    columns = {c.value: c.column for c in ws[1]}
    for i in range(2, ws.max_row + 1):
        for name, value in rows.get(ws.cell(row=i, column=1).value, {}).items():
            ws.cell(row=i, column=columns[name], value=value)
    wb.save(path)


@pytest.fixture
def sheet(tmp_path, codebook):
    path = tmp_path / "sheets" / "coder_1.xlsx"
    label = codebooks.label(codebook)
    kit.write_sheet(path, IDS, codebook, coder="coder_1", label=label, pages="../pages")
    return path


def check(path, codebook):
    return kit.check_sheet(coding.read_sheet(path), IDS, codebook)


def test_a_sheet_goes_out_blank_and_comes_back_checked(sheet, codebook, names):
    from openpyxl import load_workbook

    ws = load_workbook(sheet)["coding"]
    assert [c.value for c in ws[1]] == kit.sheet_columns(names)
    assert ws["A2"].hyperlink.target == "../pages/W3.html"
    assert len(ws.data_validations.dataValidation) == 14 + 2
    assert kit.coded_cells(sheet, codebook) == 0
    blank = check(sheet, codebook)
    assert "W1: empirical is not coded" in blank.problems and "W1: no minutes" in blank.problems
    done = {
        "W3": {**CODED, "minutes": 5},
        "W1": {**EMPTY, "minutes": 3.5, "notes": "a doubt"},
        "W2": {"cannot_code": "other", "notes": "why"},
    }
    fill_sheet(sheet, done)
    back = check(sheet, codebook)
    assert back.problems == [] and back.coder == "coder_1" and back.filled == 8
    assert set(back.codes) == {"W3", "W1"} and back.cannot_code == {"W2": "other"}
    assert back.median_minutes() == 4.25 and back.notes == 2
    with pytest.raises(reporting.ReportingError, match="holds codes already"):
        kit.write_sheet(sheet, IDS, codebook, coder="coder_1", label="x", pages="../pages")


def test_a_sheets_problems_name_cells_and_never_what_a_cell_holds(sheet, codebook):
    fill_sheet(
        sheet,
        {
            "W3": {**CODED, "coders": "a sentence of the article", "minutes": "long"},
            "W1": {**EMPTY, "coders": "two", "minutes": 1},
            "W2": {**EMPTY, "cannot_code": "not_english"},
        },
    )
    problems = check(sheet, codebook).problems
    assert problems == [
        "W3: coders is not one of its codes",
        "W3: the minutes are not a number",
        "W1: coders is two, but human_coding is none, so it is not_applicable",
        "W2: is marked not_english, but holds codes",
    ]
    rows = coding.read_sheet(sheet)
    lost = kit.check_sheet([*rows[:1], {**rows[1], "id": "a title"}], IDS, codebook).problems
    assert "1 ids are not in this set" in lost and "W1: is missing" in lost
    assert not any("a title" in p for p in lost)


def test_only_the_studys_coders_have_sheets(tmp_path, codebook):
    with pytest.raises(reporting.ReportingError, match="coder_1 or coder_2"):
        kit.write_sheet(tmp_path / "x.xlsx", IDS, codebook, coder="AB", label="x", pages=".")


# -- the differences ------------------------------------------------------------------------------


def test_a_difference_that_follows_from_another_is_not_asked(names):
    none, _ = kit.fill(EMPTY, names)
    human = {"W1": CODED, "W2": none}
    read = {"W1": {**none, "data_sharing": "on_request"}, "W2": none}
    sides = {"coder_1": human, "model": read}
    found = kit.differences(sides, names)
    assert [(d.id, d.variable) for d in found] == [("W1", "human_coding")]
    ours, still_open = kit.settle(sides, names, {("W1", "human_coding"): "quantitative"})
    assert ours == human and still_open == []
    theirs, _ = kit.settle(sides, names, {("W1", "human_coding"): "none"})
    assert theirs == read
    assert kit.settle(sides, names, {})[1][0] == ("W1", "human_coding")


def test_a_missing_answer_is_a_difference(names):
    read = {"W1": {**CODED, "coders": None}}
    found = kit.differences({"coder_1": {"W1": CODED}, "model": read}, names)
    assert [(d.variable, d.codes["model"]) for d in found] == [("coders", "(no code)")]


def test_the_decisions_are_checked(tmp_path, codebook, names):
    read = {"W1": {**CODED, "coders": "one", "data_sharing": "not_mentioned"}}
    sides = {"coder_1": {"W1": CODED}, "model": read}
    found = kit.differences(sides, names)
    path = tmp_path / "differences.xlsx"
    kit.write_differences(path, found, codebook, list(sides), pages="../pages")
    decided, _, problems = kit.check_decisions(coding.read_sheet(path), found, codebook)
    assert not decided and "W1 coders: no decision" in problems
    from openpyxl import load_workbook

    wb = load_workbook(path)
    ws = wb["coding"]
    ws["E2"], ws["F2"], ws["E3"], ws["F3"] = "model_error", "one", "coder_slip", "not_mentioned"
    wb.save(path)
    decided, kinds, problems = kit.check_decisions(coding.read_sheet(path), found, codebook)
    assert problems == ["W1 coders: is model_error, but the decided code is the model's"]
    ws["F2"] = "two"
    wb.save(path)
    decided, kinds, problems = kit.check_decisions(coding.read_sheet(path), found, codebook)
    assert problems == [] and kinds[("data_sharing", "coder_slip")] == 1
    final, still_open = kit.settle(sides, names, decided)
    assert final["W1"] == {**CODED, "data_sharing": "not_mentioned"} and still_open == []
    with pytest.raises(reporting.ReportingError, match="holds decisions already"):
        kit.write_differences(path, found, codebook, list(sides), pages="../pages")


def test_the_table_counts_works_that_do_not_apply_apart(codebook, names):
    none, _ = kit.fill(EMPTY, names)
    rows = kit.table(
        {"W1": none, "W2": CODED}, {"W1": none, "W2": {**CODED, "coders": None}}, codebook
    )
    by = {r["variable"]: r for r in rows}
    assert by["coders"]["both_not_applicable"] == 1 and by["coders"]["differ"] == 1
    assert by["coders"]["two_no_code"] == 1 and by["reliability_index"]["both_not_applicable"] == 1
    assert by["automated_coding"]["both_not_applicable"] == 0  # none is an answer there


# -- the model's reading --------------------------------------------------------------------------


def test_the_settings_are_the_frozen_ones(codebook):
    settings = model.frozen_settings(FREEZE, "r1")
    fixed = json.loads(FREEZE.read_text())["manifest_fixed_fields"]
    manifest = tagging.manifest_for(codebook, settings, {}, codebooks.label(codebook))
    own = {"run_id", "selection", "variables", "codebook", "codebook_hash", "prompt_hashes"}
    for name in set(tagging.FIXED) - own - {"unit_prompt", "server", "reliacode_version"}:
        assert manifest.get(name) == fixed.get(name, tagging.FIXED_DEFAULTS.get(name)), name


def answer(codes):
    """The model's answer in the form that the request's own schema asks for."""

    def reply(body):
        schema = body["output_config"]["format"]["schema"]
        return json.dumps(build(schema, codes))

    def build(schema, codes):
        out = {}
        for name, prop in schema["properties"].items():
            if name in codes:
                out[name] = (
                    build(prop, {"code": codes[name]}) if "properties" in prop else codes[name]
                )
            elif "properties" in prop:
                out[name] = build(prop, codes)
            else:
                out[name] = "x"
        return out

    return reply


@pytest.fixture
def study(tmp_path, monkeypatch, codebook, terms):
    """A small study on a made-up drive: one pilot work in each of 20 places."""
    monkeypatch.chdir(ROOT)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "invented")
    paths = Paths(tmp_path / "data")
    root = tmp_path / "drive" / "study"
    root.parent.mkdir()
    content.make_store(root)
    reporting_cli.local(paths).mkdir(parents=True)
    reporting_cli.store_link(paths).symlink_to(root)
    reporting_cli.tracked(paths).mkdir(parents=True)
    source = ROOT / "data" / "reporting" / "terms_v1.csv"
    (reporting_cli.tracked(paths) / "terms_v1.csv").write_text(source.read_text())
    ids = [f"W{n}" for n in range(1, 21)]
    xml = (
        b'<TEI xmlns="http://www.tei-c.org/ns/1.0"><teiHeader/><text><body><div><head>Method</head>'
        b"<p>Two coders coded posters.</p></div></body></text></TEI>"
    )
    texts = reporting_cli.store(paths)
    for w in ids:
        texts.save(w, xml)
    monkeypatch.setattr(reporting_cli, "_pilot_ids", lambda _: kit.sheet_order(ids, "pilot"))
    works = [reporting.Work(w, "other", "2025-2026", 2025, "S1", f"Title {w}") for w in ids]
    monkeypatch.setattr(reporting, "frame", lambda _: works)
    return paths, ids


def run(paths, *args):
    import argparse

    parser = argparse.ArgumentParser()
    reporting_cli.add_parser(parser.add_subparsers())
    parsed = parser.parse_args(["reporting", *args])
    return parsed.func(parsed, paths)


def test_the_pilot_from_the_kit_to_the_freeze(study, monkeypatch, capsys, codebook, names):
    paths, ids = study
    folder = reporting_cli.pilot_dir(paths)
    api = FakeAnthropic(answer({**CODED, "coders": "one"}))
    real = tagging.make_backend

    def backend(settings, transport=None):
        return real(settings, transport=httpx.MockTransport(api.handler))

    monkeypatch.setattr(
        model.read_works,
        "__kwdefaults__",
        {**model.read_works.__kwdefaults__, "backend_factory": backend},
    )
    monkeypatch.setattr(tagging.Settings, "poll_every", 0.0)
    reading = ("read", "--works", "w", "--run-id", "p1")
    assert run(paths, *reading) == reporting_cli.EXIT_INPUT  # no sheet was made
    assert run(paths, "kit", "--works", "w", "--coder", "coder_1") == 0
    assert len(list((folder / "pages").glob("W*.html"))) == 20
    # The model reads nothing before the sheet is back, checked and unchanged.
    assert run(paths, *reading) == reporting_cli.EXIT_INPUT and api.events == []
    assert run(paths, "check-sheet", "coder_1") == reporting_cli.EXIT_ERROR
    assert run(paths, *reading) == reporting_cli.EXIT_INPUT and api.events == []
    sheet = folder / "sheets" / "coder_1.xlsx"
    fill_sheet(sheet, {w: {**CODED, "minutes": 4} for w in ids})
    assert run(paths, *reading) == reporting_cli.EXIT_INPUT and api.events == []
    assert run(paths, "check-sheet", "coder_1") == 0
    capsys.readouterr()
    assert run(paths, *reading, "--dry-run") == 0 and api.events == []
    assert "waiting for: nobody" in capsys.readouterr().out
    assert run(paths, *reading) == 0 and api.events == ["sync", ("batch", 20)]
    assert run(paths, "compare", "--run-id", "p1") == 0
    out = capsys.readouterr().out
    assert "20 cells to decide, in 20 works" in out and "Title W" not in out
    assert run(paths, "decide", "--run-id", "p1") == reporting_cli.EXIT_ERROR
    differences = folder / "sheets" / "differences.xlsx"
    fill_sheet(differences, {w: {"decision": "model_error", "decided_code": "two"} for w in ids})
    assert run(paths, "decide", "--run-id", "p1") == 0
    decided = json.loads((folder / "checks" / "decided.codes.json").read_text())
    assert decided["W1"] == CODED
    # The same model on the same codebook still differs on 20 works: a stop, not a freeze.
    assert run(paths, "compare", "--run-id", "p1", "--decided") == reporting_cli.EXIT_STOP
    api.answer = answer(CODED)
    assert run(paths, "read", "--works", "w", "--run-id", "p2") == 0
    assert run(paths, "freeze", "--run-id", "p2") == reporting_cli.EXIT_INPUT  # not compared
    assert run(paths, "compare", "--run-id", "p2", "--decided") == 0
    assert run(paths, "freeze", "--run-id", "p2") == 0
    frozen = json.loads(next(reporting_cli.tracked(paths).glob("freeze_*.json")).read_text())
    assert frozen["codebook"]["hash"] == codebook.content_hash()
    held = frozen["study"]
    assert held["settings"]["model"] == "claude-haiku-5-5" and held["pilot"]["works"] == 20
    assert not {"comparison", "choice", "departure_from_the_rule"} & set(frozen)
    assert run(paths, "freeze", "--run-id", "p2") == reporting_cli.EXIT_INPUT  # once


def test_the_readings_have_one_limit_together(tmp_path, monkeypatch, codebook):
    for n, cost in enumerate((0.40, 0.45)):
        folder = tmp_path / f"r{n}"
        folder.mkdir()
        lines = [{"event": "start"}, {"event": "end", "ledger_cost": cost}]
        (folder / tagging.INVOCATIONS).write_text("".join(json.dumps(x) + "\n" for x in lines))
    assert model.spent(tmp_path) == pytest.approx(0.85)
    monkeypatch.setattr(model, "PILOT_LIMIT_USD", 1.30)
    (tmp_path / "r2").mkdir()
    (tmp_path / "r2" / tagging.INVOCATIONS).write_text('{"event": "start"}\n')
    assert model.spent(tmp_path) == pytest.approx(1.30)  # no end on record: its whole limit
    settings = model.frozen_settings(FREEZE, "r3")
    prices = tagging.load_prices(PRICES)
    with pytest.raises(reporting.ReportingError, match="is spent"):
        model.read_works(codebook, [("W1", "x")], tmp_path, settings, prices, kind="t", waiting=[])
    assert isinstance(prices, reliacode.PriceTable)


def test_the_limit_of_an_unfinished_reading_is_its_own(tmp_path):
    (tmp_path / "r1").mkdir()
    line = {"event": "start", "budget": {"cost_limit": 1.9}}
    (tmp_path / "r1" / tagging.INVOCATIONS).write_text(json.dumps(line) + "\n")
    assert model.spent(tmp_path) == pytest.approx(1.9)


# -- the choice among the set-ups -----------------------------------------------------------------


def test_the_set_ups_differ_only_in_what_the_plan_says():
    a, b, c = (model.frozen_settings(FREEZE, "r", s) for s in "abc")
    changed = {
        s: {n: getattr(x, n) for n in model.FROZEN if getattr(x, n) != getattr(a, n)}
        for s, x in (("b", b), ("c", c))
    }
    assert (a.model, a.effort, a.max_tokens) == ("claude-haiku-5-5", "medium", 4000)
    assert changed["b"] == {"effort": "high", "max_tokens": 8000}
    assert changed["c"] == {"model": "claude-sonnet-5-6", "max_tokens": 8000}


def test_the_price_table_holds_both_models_and_haikus_prices_as_before():
    new = tagging.load_prices(ROOT / "data" / "evidence" / "anthropic_prices_2026-12-25.json")
    old = tagging.load_prices(PRICES)
    assert new.prices["claude-haiku-5-5"] == old.prices["claude-haiku-5-5"]
    sonnet = new.prices["claude-sonnet-5-6"]
    assert (sonnet.input_per_million, sonnet.output_per_million) == (2.0, 10.0)
    assert (sonnet.cache_write_1h_per_million, sonnet.batch_discount) == (4.0, 0.5)


def test_only_new_codes_are_asked_and_nobody_is_named(tmp_path, codebook):
    decided = {"W1": CODED, "W2": CODED, "W3": CODED}
    a = {"W1": {**CODED, "coders": "one"}, "W2": {**CODED, "data_sharing": None}, "W3": CODED}
    off = {n: "not_applicable" for n in kit.FOLLOW_HUMAN_CODING}
    b = {
        "W1": {**CODED, "coders": "three_or_more"},
        "W2": CODED,
        "W3": {**CODED, "human_coding": "none", **off, **dict.fromkeys(kit.FOLLOW_FIGURE, "none")},
    }
    asked = reporting_choice.new_differences(decided, [a, b], codebook, {})
    # A missing code and the codes that follow from human_coding are not asked.
    assert [(x.id, x.variable, x.now, x.others) for x in asked] == [
        ("W1", "coders", "two", ("one", "three_or_more")),
        ("W3", "human_coding", "quantitative", ("none",)),
    ]
    assert reporting_choice.new_differences(decided, [b, a], codebook, {}) == asked
    seen = {("W1", "coders"): {"two", "one"}}
    again = reporting_choice.new_differences(decided, [a, b], codebook, seen)
    assert again[0].others == ("three_or_more",)
    path = tmp_path / "s.xlsx"
    reporting_choice.write_sheet(path, asked, codebook, pages="../pages")
    rows = coding.read_sheet(path)
    head = {"id", "variable", "decided_now", "other_codes", "decision", "decided_code"}
    assert set(rows[0]) == head | {"codebook_should_say", "notes"}
    assert rows[0]["other_codes"] == "one; three_or_more"


def test_a_decision_that_opens_a_cell_takes_no_models_code(names):
    none = kit.fill(EMPTY, names)[0]
    final, still_open = reporting_choice.settle(
        {"W1": none}, names, {("W1", "automated_coding"): "machine_learning"}
    )
    assert still_open == [("W1", "automated_validation")]
    decisions = {
        ("W1", "automated_coding"): "machine_learning",
        ("W1", "automated_validation"): "none_reported",
    }
    final, still_open = reporting_choice.settle({"W1": none}, names, decisions)
    assert still_open == [] and final["W1"]["automated_validation"] == "none_reported"
    assert kit.rule_problems(final["W1"]) == []


@pytest.mark.parametrize(
    ("a", "b", "c", "better", "dearer"),
    [
        ((8, 20), (8, 20), (7, 1), "a", False),  # equal: a stays; one fewer work is not enough
        ((8, 20), (8, 19), (6, 30), "b", True),
        ((8, 20), (7, 40), (6, 6), "b", False),
        ((8, 20), (9, 9), (6, 25), "a", True),
    ],
)
def test_the_rule_for_choosing(a, b, c, better, dearer):
    scores = [reporting_choice.Score(*x) for x in (a, b, c)]
    assert reporting_choice.choose(*scores) == (better, dearer)


def test_a_missing_code_counts_as_a_difference():
    got = reporting_choice.score({"W1": CODED, "W2": CODED}, {"W1": {**CODED, "coders": None}})
    assert got == reporting_choice.Score(works=2, cells=1 + len(CODED))


def test_the_test_of_the_set_ups_stays_blind_until_the_decisions(study, monkeypatch, capsys):
    paths, ids = study
    folder = reporting_cli.pilot_dir(paths)

    def reply(body):
        sonnet = body["model"] == "claude-sonnet-5-6"
        high = body["output_config"]["effort"] == "high"
        assert body["max_tokens"] == (8000 if sonnet or high else 4000)
        return answer(CODED if sonnet else {**CODED, "coders": "one" if high else "three_or_more"})(
            body
        )

    api = FakeAnthropic(reply)
    real = tagging.make_backend
    kwargs = {
        **model.read_works.__kwdefaults__,
        "backend_factory": lambda settings, transport=None: real(
            settings, transport=httpx.MockTransport(api.handler)
        ),
    }
    monkeypatch.setattr(model.read_works, "__kwdefaults__", kwargs)
    monkeypatch.setattr(tagging.Settings, "poll_every", 0.0)
    assert run(paths, "kit", "--works", "w", "--coder", "coder_1") == 0
    fill_sheet(folder / "sheets" / "coder_1.xlsx", {w: {**CODED, "minutes": 3} for w in ids})
    assert run(paths, "check-sheet", "coder_1") == 0
    assert run(paths, "choose", "sheet") == reporting_cli.EXIT_INPUT  # nothing decided yet
    first = [kit.Difference("W1", "data_sharing", {"coder_1": "on_request", "model": "one"})]
    book, _ = reporting_cli._study_codebook()
    kit.write_differences(
        folder / "sheets" / "differences.xlsx", first, book, ["coder_1", "model"], pages="../pages"
    )
    reporting_cli._write_json(folder / "checks" / "decided.codes.json", {w: CODED for w in ids})
    for setup in "abc":
        assert run(paths, "choose", "sheet") == reporting_cli.EXIT_INPUT  # a reading is missing
        reading = ("read", "--works", "w", "--run-id", f"setup-{setup}", "--setup", setup)
        assert run(paths, *reading) == 0
    capsys.readouterr()
    assert run(paths, "choose", "sheet") == 0
    assert "20 cells to decide, in 20 works" in capsys.readouterr().out
    assert run(paths, "choose", "table") == reporting_cli.EXIT_INPUT  # blind until decided
    shown = capsys.readouterr()
    assert "no set-up is shown" in shown.err and "coders" not in shown.out
    assert run(paths, "choose", "decide") == reporting_cli.EXIT_ERROR
    sheet = folder / "sheets" / "new_differences.xlsx"
    fill_sheet(sheet, {w: {"decision": "model_error", "decided_code": "two"} for w in ids})
    assert run(paths, "choose", "sheet") == reporting_cli.EXIT_INPUT  # never written over
    assert run(paths, "choose", "decide") == 0
    capsys.readouterr()
    assert run(paths, "choose", "table") == 0
    out = capsys.readouterr().out
    assert re.search(r"works that differ\s+20\s+20\s+0", out) and "c may replace it" in out
    wrong = ("freeze", "--run-id", "setup-c", "--setup", "b")
    assert run(paths, *wrong) == reporting_cli.EXIT_INPUT
    assert run(paths, "freeze", "--run-id", "setup-c", "--setup", "c") == 0
    frozen = json.loads(next(reporting_cli.tracked(paths).glob("freeze_*.json")).read_text())
    assert frozen["study"]["model"] == "claude-sonnet-5-6"
    assert frozen["choice"]["setups"]["c"]["works"] == 0


def test_a_set_up_that_the_rule_does_not_give_needs_a_departure(
    study, monkeypatch, capsys, codebook
):
    """The rule keeps a; the maintainer takes c, and the record says so and holds both."""
    paths, _ = study
    checks = reporting_cli.pilot_dir(paths) / "checks"
    choice = {"setups": {}, "better_of_a_and_b": "a", "c_may_replace_it": False}
    reporting_cli._write_json(checks / "setups.choice.json", choice)
    for setup in "ac":
        settings = model.frozen_settings(FREEZE, f"setup-{setup}", setup)
        run_dir = reporting_cli.runs_dir(paths) / f"setup-{setup}"
        run_dir.mkdir(parents=True)
        manifest = tagging.manifest_for(codebook, settings, {}, codebooks.label(codebook))
        reporting_cli._write_json(run_dir / "manifest.json", manifest)
        rows = [{"variable": "coders", "differ": 2 if setup == "a" else 0}]
        reporting_cli._write_json(checks / f"setup-{setup}.against_decided.json", rows)
    price = {"setup-a": 0.0013, "setup-c": 0.025}
    monkeypatch.setattr(model, "cost_per_work", lambda run_dir: price[run_dir.name])
    monkeypatch.setattr(model, "run_counts", lambda _: {"works": {"W1": {}}})
    take_c = ("freeze", "--run-id", "setup-c", "--setup", "c")
    assert run(paths, *take_c) == reporting_cli.EXIT_INPUT
    assert "the rule for choosing does not give set-up c" in capsys.readouterr().err
    departure = ("--departure", "the plan, item 19", "--sample-limit", "35")
    assert run(paths, *take_c, *departure, "--comparison", "c") == reporting_cli.EXIT_INPUT
    assert not list(reporting_cli.tracked(paths).glob("freeze_*.json"))
    assert run(paths, *take_c, *departure, "--comparison", "a") == 0
    frozen = json.loads(next(reporting_cli.tracked(paths).glob("freeze_*.json")).read_text())
    assert frozen["departure_from_the_rule"] == "the plan, item 19"
    assert frozen["choice"] == choice and frozen["limit_for_the_sample_usd"] == 35
    c, a = frozen["study"], frozen["comparison"]
    assert (c["setup"], c["model"], c["settings"]["max_tokens"]) == ("c", "claude-sonnet-5-6", 8000)
    assert (a["setup"], a["model"], a["settings"]["max_tokens"]) == ("a", "claude-haiku-5-5", 4000)
    assert c["settings"]["effort"] == a["settings"]["effort"] == "medium"
    assert (c["price"]["usd_for_the_sample"], a["price"]["usd_for_the_sample"]) == (25.0, 1.3)
    assert c["price"]["usd_per_million_tokens"]["output_per_million"] == 10.0
    # Both models get the same prompt, and each record says which.
    assert c["unit_prompt"]["hash"] == a["unit_prompt"]["hash"]
    for held in (a, c):
        assert held["manifest_fixed_fields"]["model"] == held["model"]
