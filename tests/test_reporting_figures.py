"""The reporting study's shares, intervals and corrected shares, on invented studies whose true
shares are known, and beside a second program that shares no code with the first."""

from __future__ import annotations

import importlib.util
import json
import math
import random
import sys

import pytest

from commatlas import reporting_figures as figures
from commatlas import reporting_scores as scores
from commatlas.reporting import GROUPS, PERIODS, ReportingError
from commatlas.reporting_stats import newcombe, wilson
from test_reporting_coding import CODED, EMPTY
from test_reporting_gold import ROOT

A, B = ("content_analysis", "2000-2014"), ("other", "2025-2026")


def script(name):
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


sim = script("simulate_reporting_study")
USED = {**dict.fromkeys(CODED, "full"), "empirical": None}


# -- a share and its interval ---------------------------------------------------------------------


def values(cell, has, of, out=0):
    return [(cell, (1, 1))] * has + [(cell, (0, 1))] * (of - has) + [(cell, (0, 0))] * out


def test_a_cell_stands_for_its_works_inside_the_population():
    assert figures.Cell(200, 40, 4).inside == pytest.approx(180)
    assert figures.Cell(200, 0, 0).inside == 200


def sample_sizes(cells):
    """The share, section 8's effective sample size, and the one it uses when p is 0 or 1, by hand.
    ``cells`` holds (works it stands for, coded, that count, that have it)."""
    whole = sum(size for size, *_ in cells)
    x = sum(size / whole * of / n for size, n, of, _ in cells)
    p = sum(size / whole * has / n for size, n, _, has in cells) / x
    v = alike = 0.0
    for size, n, of, has in cells:
        e = [1 - p] * has + [-p] * (of - has) + [0.0] * (n - of)
        m = sum(e) / n
        a = (size / whole / x) ** 2 * (1 - n / size) / (n - 1)
        v += a * sum((i - m) ** 2 for i in e) / n
        alike += a * of / n
    return p, p * (1 - p) / v if v else math.inf, 1 / alike


#: Two cells each, and whether section 8's own sample size is the smaller one (item 30).
CASES = {
    "all works, the even spread": ([(100, 20, 20, 12), (900, 30, 30, 6)], False),
    "all works, the plan's variance": ([(300, 30, 30, 0), (700, 10, 10, 5)], True),
    "a subgroup, the even spread": ([(100, 20, 12, 6), (900, 30, 6, 1)], False),
    "a subgroup, the plan's variance": ([(300, 30, 20, 0), (700, 12, 8, 4)], True),
    "a heavy cell with none": ([(100, 20, 20, 2), (900, 30, 30, 0)], False),
    "every cell all or none": ([(100, 20, 20, 20), (900, 30, 30, 0)], False),
}


@pytest.mark.parametrize(("cells", "the_plans"), CASES.values(), ids=list(CASES))
def test_a_share_takes_the_smaller_of_two_sample_sizes(cells, the_plans):
    (a, *in_a), (b, *in_b) = cells
    rows = [
        r for cell, (n, of, has) in ((A, in_a), (B, in_b)) for r in values(cell, has, of, n - of)
    ]
    s = figures.share({A: float(a), B: float(b)}, rows)
    p, plans, even = sample_sizes(cells)
    assert (plans < even) is the_plans
    assert s.share == pytest.approx(p) and s.effective_n == pytest.approx(min(plans, even))
    assert (s.low, s.high) == pytest.approx(wilson(p, min(plans, even)))
    second = script("second_reporting_figures").estimate({A: a, B: b}, rows)
    assert second == pytest.approx((s.share, s.low, s.high))


def test_a_share_of_all_works_has_the_plans_variance():
    s = figures.share({A: 300.0, B: 700.0}, values(A, 0, 30) + values(B, 5, 10))
    v = 0.7**2 * (1 - 10 / 700) * 0.5 * 0.5 / 9
    assert s.share == pytest.approx(0.35) and s.effective_n == pytest.approx(0.35 * 0.65 / v)
    assert (s.has, s.of, s.coded, s.without_a_code) == (5, 40, 40, 0)


def test_a_rare_practice_missing_from_a_heavy_cell_does_not_look_certain():
    """2 of 20 in a cell with a tenth of the weight, 0 of 30 in the other: a share of 1%."""
    s = figures.share({A: 100.0, B: 900.0}, values(A, 2, 20) + values(B, 0, 30))
    _, plans, _ = sample_sizes([(100, 20, 20, 2), (900, 30, 30, 0)])
    assert s.share == pytest.approx(0.01)
    assert plans > 200 and s.effective_n < 50
    assert s.high > 0.10 > 2 * wilson(0.01, plans)[1]


@pytest.mark.parametrize("has", [0, 1])
def test_a_share_of_none_or_all_takes_the_same_spread_in_every_cell(has):
    sizes = {A: 100.0, B: 900.0}
    s = figures.share(sizes, values(A, 20 * has, 20) + values(B, 30 * has, 30))
    n = 1 / (0.1**2 * 0.8 / 19 + 0.9**2 * (1 - 30 / 900) / 29)
    assert s.share == has and s.effective_n == pytest.approx(n)
    assert (s.low, s.high) == pytest.approx(wilson(has, n))


def test_missing_codes_are_counted_and_a_whole_cell_has_no_chance_in_it():
    s = figures.share({A: 20.0}, [*values(A, 5, 20), (A, None), (B, (1, 1))])
    assert (s.low, s.share, s.high) == (0.25, 0.25, 0.25) and s.without_a_code == 1
    assert s.record()["effective_n"] is None
    assert figures.share({A: 90.0}, values(A, 0, 0, 5)).share is None
    with pytest.raises(ReportingError, match="fewer than 2 coded works"):
        figures.share({A: 90.0, B: 9.0}, values(A, 1, 5))


def test_the_difference_of_two_shares_is_newcombes():
    # Newcombe (1998), example (a): 56/70 and 48/80.
    low, high = newcombe(0.8, wilson(0.8, 70), 0.6, wilson(0.6, 80))
    assert (round(low, 4), round(high, 4)) == (0.0524, 0.3339)
    assert math.isclose(wilson(0.5, math.inf)[1], 0.5)


# -- what each main figure counts -----------------------------------------------------------------


def figure(name):
    return next(f for f in figures.MAIN if f.name == name)


@pytest.mark.parametrize(
    ("name", "change", "expected"),
    [
        ("agreement_figure", {}, (1, 1)),
        ("agreement_figure", {"coders": "one"}, (0, 1)),
        ("agreement_figure", {"reliability_reported": "words_only"}, (0, 1)),
        ("agreement_figure", {"human_coding": "qualitative"}, (0, 0)),
        ("agreement_figure", {"coders": None}, None),
        ("agreement_every_variable", {}, (1, 1)),
        ("agreement_every_variable", {"reliability_level": "overall"}, (0, 1)),
        ("agreement_every_variable", {"coders": "one"}, (0, 1)),
        ("codebook_shared", {}, (0, 1)),
        ("codebook_shared", {"human_coding": "qualitative"}, (0, 1)),
        ("codebook_shared", {"codebook_shared": "link_or_supplement"}, (1, 1)),
        ("automated_compared", {}, (0, 0)),
        ("data_shared", {"data_sharing": "in_article_or_supplement"}, (1, 1)),
        ("data_shared", {}, (0, 1)),
        ("code_shared", {"code_sharing": "repository_or_link"}, (1, 1)),
        ("preregistration", {"preregistration": "claimed"}, (1, 1)),
        ("data_shared", {"empirical": "not_empirical"}, (0, 1)),
    ],
)
def test_what_a_work_adds_to_a_main_figure(name, change, expected):
    assert figures.value({**CODED, **change}, figure(name), USED) == expected


def test_a_work_that_is_not_empirical_leaves_when_that_variable_is_used():
    used = {**USED, "empirical": "full"}
    codes = {**EMPTY, "empirical": "not_empirical"}
    assert figures.value(codes, figure("data_shared"), used) == (0, 0)
    assert figures.value(codes, figure("data_shared"), USED) == (0, 1)


def test_a_figure_needs_versions_that_show_it():
    coarse = {**USED, "human_coding": "coarser"}
    assert figure("agreement_figure").not_validated(coarse) == []
    assert figure("codebook_shared").not_validated(coarse) == ["human_coding"]
    none = {**USED, "coders": None}
    assert figure("agreement_figure").not_validated(none) == []
    assert figures.value({**CODED, "coders": "one"}, figure("agreement_figure"), none) == (1, 1)
    none = {**USED, "reliability_level": None}
    assert figure("agreement_every_variable").not_validated(none) == ["reliability_level"]
    assert figure("agreement_figure").not_validated(none) == []


# -- the corrected shares -------------------------------------------------------------------------


def corrected_example(gold):
    """Two cells of one group: 40 works each, half with a term, the model says yes to 10 of 40."""
    cells = {("other", p): 400.0 for p in PERIODS[:2]}
    works, parts = [], {}
    for c in cells:
        for n in range(40):
            w = figures.SampleWork(f"W{len(works)}", *c, term=n % 2 == 0)
            works.append(w)
            parts[w.id] = (int(n < 10), 1)
    held = {w.id: gold(w, parts[w.id]) for n, w in enumerate(works) if n % 40 < 20}
    return cells, works, parts, held


def test_without_an_error_the_corrected_share_is_the_models():
    done = figures.corrected(*corrected_example(lambda w, mine: mine), draws=200)
    assert done.share == pytest.approx(0.25) and done.low < 0.25 < done.high
    assert (done.gold_works, done.gold_works_left_out) == (40, 0)


def test_the_strata_give_the_mean_error_their_weight():
    # With a term, the model missed every one that it did not call: 10 of 20 gold works a cell
    # have a term, and the model said yes to 5 of them. The mean error there is 0.5, in half of
    # the works.
    done = figures.corrected(
        *corrected_example(lambda w, mine: (1, 1) if w.term else mine), draws=200
    )
    assert done.share == pytest.approx(0.25 + 0.5 * 0.5)


def test_no_corrected_share_where_the_gold_set_is_too_small():
    cells, works, parts, held = corrected_example(lambda w, mine: mine)
    only = {i: v for i, v in held.items() if next(w for w in works if w.id == i).term}
    assert "no gold work" in figures.corrected(cells, works, parts, only, draws=20).why_not
    # Four gold works that the model called no, and that are yes in every second case.
    few = {"W10": (1, 1), "W11": (1, 1), "W12": (0, 1), "W13": (0, 1)}
    assert "too small" in figures.corrected(cells, works, parts, few, draws=200).why_not
    # A denominator that some draws take away.
    nothing = {i: (0, 0) for i in parts}
    done = figures.corrected(cells, works, nothing, {i: (0, 0) for i in held}, draws=20)
    assert done.share is None and "too small" in done.why_not


def test_gold_works_without_a_code_leave_the_correction():
    cells, works, parts, held = corrected_example(lambda w, mine: mine)
    parts["W0"], held["W1"] = None, None
    done = figures.corrected(cells, works, parts, held, draws=50)
    assert (done.gold_works, done.gold_works_left_out) == (38, 2)


# -- invented studies -----------------------------------------------------------------------------


def invented(scenario, number):
    frame = sim.invented_frame(scenario)
    study, more = sim.draw_study(frame, random.Random(f"{scenario}:test:{number}"), scenario)
    scored = scores.score_all(
        sim.VARIABLES, more["gold"], study.codes, more["first"], more["second"]
    )
    used = {v: r["used"] for v, r in scored.items()}
    cells = study.cells, study.cells_without
    return figures.Study(*cells, study.works, study.codes, study.gold, used), scored


@pytest.mark.parametrize("scenario", list(sim.SCENARIOS))
def test_the_second_program_gives_the_same_scores_and_figures(scenario, tmp_path, capsys):
    study, scored = invented(scenario, 1)
    done = figures.all_figures(study, sim.VARIABLES, draws=600)
    files = {"i": figures.as_json(study), "f": done, "s": {"variables": scored}}
    for name, data in files.items():
        (tmp_path / name).write_text(json.dumps(data))
    second = script("second_reporting_figures")
    inputs, by_figures, by_scores = (str(tmp_path / n) for n in "ifs")
    args = [inputs, "--figures", by_figures, "--scores", by_scores]
    args += ["--draws", "600", "--tolerance", "0.2"]
    assert second.main(args) == 0, capsys.readouterr().out
    # It sees a share, a version and an alpha that are not the same.
    name = next(n for n, f in done["main"].items() if f["given"])
    done["main"][name]["overall"]["share"] += 1e-4
    scored["human_coding"]["study"]["full"]["alpha"] -= 1e-4
    scored["data_sharing"]["used"] = None
    for file, data in files.items():
        (tmp_path / file).write_text(json.dumps(data))
    capsys.readouterr()
    assert second.main(args) == 1
    out = capsys.readouterr().out
    assert f"{name}, overall" in out and "human_coding, full: another alpha" in out
    assert "data_sharing: another version is in use" in out


def test_the_second_program_shares_no_code():
    text = (ROOT / "scripts" / "second_reporting_figures.py").read_text()
    assert "commatlas." not in text.replace("``commatlas.", "") and "import commatlas" not in text


def test_the_intervals_hold_the_true_shares_about_as_often_as_they_say():
    """A small run of the simulation; ``scripts/simulate_reporting_study.py`` makes a large one."""
    done = [sim.one_study(("few_errors", n, 40)) for n in range(50)]
    summary = sim.summary("few_errors", done)
    held = [r["how_often_the_95%_interval_holds"] for r in summary.values()]
    assert all(h["the_models_share"] >= 0.85 for h in held)
    # In one period, rare practices too (item 30).
    assert all(h["the_same_in_one_period"] >= 0.9 for h in held)
    assert sum(h["the_models_share"] for h in held) / len(held) > 0.92
    assert sum(h["the_true_share_corrected"] for h in held) / len(held) > 0.88
    for r in summary.values():
        assert r["mean_estimate"] == pytest.approx(r["models_share"], abs=0.02)
        assert r["mean_corrected"] == pytest.approx(r["true_share"], abs=0.03)


def test_the_record_holds_every_part_of_the_plan():
    study, _ = invented("no_errors", 2)
    study = figures.Study(
        study.cells, study.cells_without, study.works, study.codes, study.gold, USED
    )
    done = figures.all_figures(study, sim.VARIABLES, draws=30)
    assert len(done["cells"]) == 15 and set(done["main"]) == {f.name for f in figures.MAIN}
    one = done["main"]["agreement_figure"]
    assert set(one["by_period"]) == set(PERIODS) and set(one["by_group"]) == set(GROUPS)
    assert one["corrected_in_group"]["group"] == "content_analysis"
    assert done["main"]["automated_compared"]["corrected_in_group"]["group"] == "computational"
    assert "corrected_in_group" not in done["main"]["data_shared"]
    assert {"comparison", "without_the_largest_journal", "last_period_minus_first"} <= set(one)
    assert set(done["main_figure_1_without_automated_coding"]) == {
        "agreement_figure_without_automated_coding",
        "agreement_every_variable_without_automated_coding",
    }
    tags = done["tags_beside_codes"]
    assert tags["empirical"] == {"given": False, "because_not_validated": ["empirical"]}
    assert sum(tags["primary_method"]["works"].values()) == one["overall"]["coded"]
    for v, r in done["descriptive"].items():
        if r["used"]:
            whole = sum(c["overall"]["share"] for c in r["categories"].values())
            assert whole == pytest.approx(1, abs=1e-5), v
    assert not any(w.id in json.dumps(done) for w in study.works[:50])
