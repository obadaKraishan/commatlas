"""The scoring of the reporting study's gold set. Every work and code here is invented."""

from __future__ import annotations

import importlib.util
import json
import random

import pytest

from commatlas import agreement, reporting_cli
from commatlas import reporting_figures as figures
from commatlas import reporting_scores as scores
from commatlas.reporting import CONTENT_ANALYSIS
from commatlas.reporting_cli import EXIT_INPUT
from commatlas.reporting_coding import off_code
from test_reporting_coding import CODED, EMPTY, answer, codebook, names  # noqa: F401
from test_reporting_gold import ROOT, ready, run, small  # noqa: F401
from test_reporting_sample import prepare, read


def second_script():
    """A fresh copy of the program that computes everything again."""
    path = ROOT / "scripts" / "second_reporting_figures.py"
    spec = importlib.util.spec_from_file_location("second_reporting_figures", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def one(variable, codes):
    return {f"W{n}": {variable: c} for n, c in enumerate(codes)}


# -- the versions ---------------------------------------------------------------------------------


def test_each_variable_has_the_coarser_version_of_the_plan(codebook, names):  # noqa: F811
    held = {v.name: list(v.codes) for v in codebook.variables}
    assert set(scores.COARSER_CODES) == set(names) - {"empirical"}
    for v, merged in scores.COARSER_CODES.items():
        assert set(merged) <= set(held[v]) and not set(merged.values()) & set(held[v])
        off = scores.DOES_NOT_APPLY.get(v)
        assert off is None or (off in held[v] and off not in merged)
        # Every coarser version still has two categories at least.
        assert len({scores.in_version(v, "coarser", c) for c in held[v]} - {off}) >= 2


@pytest.mark.parametrize(
    ("variable", "version", "codes", "told"),
    [
        ("human_coding", "full", ["none"], True),
        ("human_coding", "coarser", ["quantitative"], True),
        ("human_coding", "coarser", ["none"], False),
        ("human_coding", None, ["none"], False),
        ("coders", "coarser", ["one"], True),
        ("coders", "coarser", ["two"], False),
        ("data_sharing", "coarser", ["repository_or_link", "in_article_or_supplement"], True),
        ("data_sharing", "coarser", ["repository_or_link"], False),
    ],
)
def test_a_version_shows_what_it_does_not_merge(variable, version, codes, told):
    assert scores.shows(variable, version, codes) is told


# -- the gold codes -------------------------------------------------------------------------------


def test_only_the_cells_on_which_two_people_agree_are_gold():
    first = {"W1": {"a": "x", "b": "y"}, "W2": {"a": "x", "b": "y"}, "W3": {"a": "x", "b": "y"}}
    second = {"W1": {"a": "x", "b": "z"}, "W3": {"a": "z", "b": "z"}}
    held = scores.gold_codes(first, second, ["W3"], ["a", "b"], person=True)
    assert held.codes == {"W1": {"a": "x", "b": None}, "W2": {"a": "x", "b": "y"}}
    assert held.differ == {"b": 1} and held.left_out == ("W3",)
    # The first coder's own second coding changes no gold code.
    again = scores.gold_codes(first, second, [], ["a", "b"], person=False)
    assert again.codes == first and not again.differ
    # A work that this second coding could not code is left out for every variable (item 31).
    assert set(scores.gold_codes(first, second, ["W3"], ["a", "b"], person=False).codes) == {
        "W1",
        "W2",
    }


# -- one variable ---------------------------------------------------------------------------------


def test_a_work_counts_unless_both_sides_say_that_it_does_not_apply():
    a = one("coders", ["not_applicable", "not_applicable", "one", "two", None])
    b = one("coders", ["not_applicable", "one", "one", None, "two"])
    assert scores.pairs(a, b, "coders") == [("not_applicable", "one"), ("one", "one")]
    a, b = one("reliability_level", ["none", "none"]), one("reliability_level", ["none", "overall"])
    assert scores.pairs(a, b, "reliability_level") == [("none", "overall")]
    assert scores.pairs(a, b, "reliability_level", "coarser") == [
        ("none", "less_than_every_variable")
    ]
    a = one("human_coding", ["none"])
    assert scores.pairs(a, a, "human_coding") == [("none", "none")]


@pytest.mark.parametrize(
    ("gold", "model", "result"),
    [
        (["none"] * 20 + ["quantitative"] * 5, None, "passes"),
        (["none"] * 20 + ["quantitative"] * 4, None, "not validated"),
        # One side alone with fewer than 5 works off its most common code is enough.
        (["none"] * 20 + ["quantitative"] * 5, ["none"] * 21 + ["quantitative"] * 4, "not val"),
        (["none"] * 20 + ["quantitative"] * 20, ["none", "quantitative"] * 20, "fails"),
        ([], [], "not validated"),
    ],
)
def test_a_variables_verdict(gold, model, result):
    done = scores.score_version(
        one("human_coding", gold),
        one("human_coding", gold if model is None else model),
        "human_coding",
        "full",
    )
    assert done["verdict"].startswith(result)
    assert (done["alpha"] is None) == (done["verdict"] == "not validated")


def test_the_bar_is_on_the_point_estimate_and_a_low_interval_is_said():
    assert scores.verdict(0.70, 0.60, (9, 9)) == "passes, interval below 0.70"
    assert scores.verdict(0.90, 0.70, (9, 9)) == "passes"
    assert scores.verdict(0.6999, 0.60, (9, 9)) == "fails"
    assert scores.verdict(0.90, 0.80, (9, 4)) == "not validated"


def test_alpha_is_that_of_the_project_and_the_interval_is_seeded():
    rng = random.Random(4)
    found = [(rng.choice("xyz"), rng.choice("xyyz")) for _ in range(60)]
    found += [(c, c) for c in "xyz" * 20]
    done = scores.agreement(found, "coders")
    assert done["alpha"] == pytest.approx(agreement.alpha_nominal(found))
    assert done["low"] < done["alpha"] < done["high"]
    assert done == scores.agreement(found, "coders")


def scored(gold, study, comparison, variable="reliability_reported"):
    held = scores.Gold(one(variable, gold), {}, ())
    models = {"study": one(variable, study), "comparison": one(variable, comparison)}
    return scores.score_all([variable], held, models, held.codes, {})[variable]


def test_the_coarser_version_is_scored_only_when_the_studys_full_one_does_not_pass():
    right = ["figure"] * 15 + ["words_only"] * 8 + ["not_mentioned"] * 8
    mixed = ["figure"] * 15 + ["not_mentioned"] * 8 + ["words_only"] * 8
    done = scored(right, right, mixed)
    # The comparison fails, and that decides nothing.
    assert done["used"] == "full" and set(done["study"]) == {"full"} == set(done["comparison"])
    assert done["comparison"]["full"]["verdict"] == "fails"
    done = scored(right, mixed, right)
    assert done["study"]["full"]["verdict"] == "fails" and done["used"] == "coarser"
    assert done["study"]["coarser"]["alpha"] == 1 and "coarser" in done["comparison"]
    done = scored(right, right[::-1], right)
    assert done["used"] is None


def test_a_missing_code_of_the_model_is_left_out_and_counted():
    right = ["figure"] * 10 + ["words_only"] * 10
    done = scored(right, [None, *right[1:]], right)
    assert done["study"]["full"]["works"] == 19
    assert done["without_a_model_code"] == {"study": 1, "comparison": 0}


def test_a_category_with_few_gold_works_is_marked():
    right = ["figure"] * 10 + ["words_only"] * 10 + ["discussion_only"] * 4 + ["not_applicable"]
    done = scored(right, right, right)
    assert done["codes_with_few_gold_works"] == ["discussion_only"]
    assert "not_applicable" not in done["gold_works_by_code"]


# -- from the locked sheets to the figures --------------------------------------------------------


def whole(codes):
    """The codes with those that follow from others filled in."""
    out = {}
    for v in CODED:
        out[v] = codes.get(v) or off_code(v, out)
    return out


SHARES, SHARES_NOT = {**CODED, "data_sharing": "repository_or_link"}, whole(EMPTY)


def two_kinds(body):
    """The mock model finds shared data exactly in the works whose text has a term."""
    codes = SHARES if "public repository" in body["messages"][0]["content"] else SHARES_NOT
    return answer(codes)(body)


@pytest.fixture
def finished(ready, monkeypatch):  # noqa: F811
    """The small study with both readings done: the coders and the models agree."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from commatlas import reporting

    coded = {f"W{n}": SHARES_NOT if n % 2 else SHARES for n in range(1, 28)}
    paths, table, _ = prepare(ready, monkeypatch, two_kinds, coded)
    assert read(paths, table) == 0
    works = [
        reporting.Work(w.id, w.group, w.period, w.year, f"S{1 + (n % 5 > 2)}", w.title)
        for n, w in enumerate(reporting.frame(None))
    ]
    monkeypatch.setattr(reporting, "frame", lambda _: works)
    pq.write_table(
        pa.table(
            {
                "id": [w.id for w in works],
                "method_manual_content_analysis": [int(w.group == CONTENT_ANALYSIS) for w in works],
                "primary_method": ["computational"] * len(works),
                "empirical": ["empirical"] * len(works),
            }
        ),
        table,
    )
    frame = reporting_cli.tracked(paths) / "frame_v1.json"
    held = json.loads(frame.read_text()) | {"works_table_sha256": reporting_cli._sha(table)}
    frame.write_text(json.dumps(held))
    # The small study has one period.
    monkeypatch.setattr(figures, "PERIODS", ("2020-2022",))
    monkeypatch.setattr(reporting, "PERIODS", ("2020-2022",))
    monkeypatch.setattr(figures, "LARGEST_JOURNAL_WORKS", sum(w.source_id == "S1" for w in works))
    monkeypatch.setattr(figures, "DRAWS", 50)
    return paths, table


def test_the_gold_set_is_scored_once_and_then_the_figures_follow(finished, capsys):
    paths, table = finished
    assert run(paths, "figures", "compute", "--works", table) == EXIT_INPUT
    assert "not scored yet" in capsys.readouterr().err
    assert run(paths, "figures", "score") == 0
    text = scores.scores_path(paths).read_text()
    record = json.loads(text)
    assert record["gold_works"] == {
        "drawn": 12,
        "scored": 12,
        "left_out": 0,
        "reasons_on_the_two_sheets": {},
    }
    assert record["variables"]["human_coding"]["used"] == "full"
    assert record["variables"]["empirical"]["used"] is None
    assert '"W' not in text and "Title of" not in text
    assert run(paths, "figures", "score") == EXIT_INPUT
    assert "scored once" in capsys.readouterr().err
    assert scores.scores_path(paths).read_text() == text
    # The figures, and the second script on the same inputs.
    assert run(paths, "figures", "compute", "--works", table) == 0
    text = figures.figures_path(paths).read_text()
    done = json.loads(text)
    assert '"W' not in text and "Title of" not in text
    shared = done["main"]["data_shared"]
    assert shared["given"] and shared["overall"]["has"] == 12 and shared["overall"]["of"] == 24
    assert done["main"]["agreement_figure"]["because_not_validated"] == ["reliability_reported"]
    assert done["texts"]["not_usable_by_reason"] == {"not_english": 2}
    assert sum(c["outside_the_population"] for c in done["cells"]) == 2
    second = second_script()
    second.PERIODS = ["2020-2022"]
    files = [str(f(paths)) for f in (figures.inputs_path, figures.figures_path, scores.scores_path)]
    assert second.main([files[0], "--figures", files[1], "--scores", files[2]]) == 0


def test_codes_that_were_not_scored_give_no_figure(finished, capsys):
    paths, table = finished
    assert run(paths, "figures", "score") == 0
    path = scores.scores_path(paths)
    record = json.loads(path.read_text())
    record["sha256"]["codes_study"] = "0"
    path.write_text(json.dumps(record))
    assert run(paths, "figures", "compute", "--works", table) == EXIT_INPUT
    assert "not the codes that were scored: codes_study" in capsys.readouterr().err
    assert not figures.figures_path(paths).exists()


def test_nothing_is_scored_before_the_readings_are_finished(ready, monkeypatch, capsys):  # noqa: F811
    paths, _, _ = prepare(ready, monkeypatch, answer(CODED))
    assert run(paths, "figures", "score") == EXIT_INPUT
    assert "does not hold exactly the works of the sample" in capsys.readouterr().err
    assert not scores.scores_path(paths).exists()
