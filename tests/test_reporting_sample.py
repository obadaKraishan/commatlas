"""The models' reading of the reporting study's sample: what stops it, how it resumes, its one
limit. The API is a mock; every work, text and code here is invented."""

from __future__ import annotations

import json
import shutil

import httpx
import pytest

from commatlas import population, reporting, reporting_cli, tagging
from commatlas import reporting_gold as gold
from commatlas import reporting_sample as sample
from commatlas import reporting_second as second
from commatlas.reporting import ReportingError
from test_reporting_coding import CODED, answer, codebook, names  # noqa: F401
from test_reporting_gold import ROOT, complete, ready, run, small, xml  # noqa: F401
from test_tagging_batches import FakeAnthropic

INPUT = reporting_cli.EXIT_INPUT
IDS = {f"W{n}" for n in range(1, 25)}


def prepare(ready, monkeypatch, reply, change=None):  # noqa: F811
    """The small study, complete: every text there, both sheets locked, the API a mock.
    ``change`` gives the two coders' codes for the works that differ from ``CODED``."""
    paths, table = ready
    shutil.copy(ROOT / "data" / "reporting" / sample.FREEZE, reporting_cli.tracked(paths))
    monkeypatch.setattr(sample, "SLICE", 10)
    monkeypatch.setattr(second, "_pilot_ids", lambda _: [])
    monkeypatch.setattr(tagging.Settings, "poll_every", 0.0)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "invented")
    fake = FakeAnthropic(reply)
    real = tagging.make_backend
    monkeypatch.setattr(
        sample,
        "make_backend",
        lambda settings, transport=None: real(
            settings, transport=httpx.MockTransport(lambda r: fake.handler(r))
        ),
    )
    # The cells are smaller than the study's: all their usable works are the sample.
    assert run(paths, "second", "kit", "gold", "--works", table) == 0
    for name in ("coder_1", "coder_2"):
        if name == "coder_2":
            made = second.handed_over(paths, "gold") / "sheets" / "coder_2.xlsx"
            shutil.copy(made, gold.gold_dir(paths) / "sheets" / "coder_2.xlsx")
        ids = set(gold.sheet_ids(paths, name))
        complete(paths, name, {w: c for w, c in (change or {}).items() if w in ids})
        assert run(paths, "gold", "lock", name) == 0
    return paths, table, fake


@pytest.fixture
def api(ready, monkeypatch):  # noqa: F811
    return prepare(ready, monkeypatch, answer(CODED))


def read(paths, table, *args):
    return run(paths, "sample", "read", "--works", table, *args)


def test_both_set_ups_read_every_work_once_the_comparison_first(api, capsys):
    paths, table, fake = api
    assert read(paths, table) == 0
    out = capsys.readouterr().out
    assert "both set-ups have read the sample" in out
    assert fake.events == ["sync", ("batch", 10), "sync", ("batch", 10), "sync", ("batch", 4)] * 2
    freeze = sample.read_freeze(paths)
    sent = [[r["params"]["model"] for r in batch] for batch in fake.requests.values()]
    models = [freeze[role]["settings"]["model"] for role in sample.ROLES]
    assert [set(s) for s in sent] == [{models[0]}] * 3 + [{models[1]}] * 3
    assert "haiku" in models[0] and "sonnet" in models[1]
    for role in sample.ROLES:
        codes = sample.sample_codes(paths, role)
        assert set(codes) == IDS and codes["W1"]["coders"] == CODED["coders"]
    # No title, no text and no code is printed, and the same command sends nothing more.
    assert "Title of" not in out and "posters" not in out and CODED["human_coding"] not in out
    events = list(fake.events)
    assert read(paths, table) == 0
    assert fake.events == events


def test_the_gold_works_are_read_like_all_others(api):
    paths, table, _ = api
    units = sample.read_texts(paths, table, sorted(IDS))
    assert [len(t) for _, t in units] == sorted((len(t) for _, t in units), reverse=True)
    parts = sample.slices(units)
    held = {w["id"] for w in gold.gold_works(paths)}
    assert [len(p) for p in parts] == [10, 10, 4]
    assert held < {w for p in parts for w, _ in p}
    assert read(paths, table) == 0
    kinds = [
        json.loads((sample.run_dir_of(paths, r, n) / tagging.MANIFEST).read_text())["selection"]
        for r in sample.ROLES
        for n in (1, 2, 3)
    ]
    assert kinds[:3] == kinds[3:] and "gold" not in json.dumps(kinds)


# -- what stands in the way -----------------------------------------------------------------------


def refuses(api, capsys, *reasons):
    paths, table, fake = api
    capsys.readouterr()
    assert read(paths, table) == INPUT
    err = capsys.readouterr().err
    assert all(r in err for r in reasons), err
    assert not fake.events and not fake.headers and not sample.sample_runs(paths).exists()


def test_nothing_is_sent_while_a_sheet_is_open(api, capsys):
    paths, _, _ = api
    held = gold.locks_path(paths).read_text()
    locks = json.loads(held)
    del locks["sheets"]["coder_2"]
    gold.locks_path(paths).write_text(json.dumps(locks))
    refuses(api, capsys, "no second coding of the 50 works is locked")
    gold.locks_path(paths).unlink()
    refuses(api, capsys, "coder_1 is not locked")
    gold.locks_path(paths).write_text(held)
    complete(paths, "coder_1", {gold.sheet_ids(paths, "coder_1")[0]: {"coders": "one"}})
    refuses(api, capsys, "changed after its lock")


def test_nothing_is_sent_while_the_locks_are_not_public(api, capsys, monkeypatch):
    monkeypatch.setattr(gold, "pushed", lambda path: False)
    refuses(api, capsys, "nothing is sent")


def test_nothing_is_sent_while_a_work_has_no_final_status(api, capsys):
    paths, _, _ = api
    orders = reporting_cli.orders_path(paths)
    rows = reporting.read_orders(orders)
    row = {**rows[0], "id": "W500", "rank": 500, "position": 5.0, "use": reporting.RESERVE}
    reporting.write_orders(orders, [*rows, row])
    refuses(api, capsys, "1 works of the sample have no final status yet")


def test_nothing_is_sent_when_too_many_gold_works_cannot_be_coded(api, capsys, monkeypatch):
    monkeypatch.setattr(gold, "MAX_CANNOT_CODE", -1)
    refuses(api, capsys, "cannot be coded")


def test_nothing_is_sent_with_another_freeze_file(api, capsys):
    paths, _, _ = api
    path = reporting_cli.tracked(paths) / sample.FREEZE
    path.write_text(path.read_text().replace("medium", "high"))
    refuses(api, capsys, "not the frozen record")


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda f: f["codebook"].update(hash="sha256:0"), "the codebook is not the frozen one"),
        (
            lambda f: f["study"]["unit_prompt"].update(hash="sha256:0"),
            "the study's set-up is not the frozen one (unit_prompt)",
        ),
        (
            lambda f: f["comparison"]["settings"].update(effort="low"),
            "the comparison's set-up is not the frozen one (effort)",
        ),
        (lambda f: f["reliacode"].update(commit="0"), "the installed reliacode"),
        (lambda f: f["prices"].update(sha256="0"), "the price table"),
    ],
)
def test_nothing_is_sent_with_anything_else_than_the_frozen(
    api, capsys, monkeypatch, change, reason
):
    paths, _, _ = api
    path = reporting_cli.tracked(paths) / sample.FREEZE
    freeze = json.loads(path.read_text())
    change(freeze)
    path.write_text(json.dumps(freeze))
    monkeypatch.setattr(sample, "FREEZE_SHA256", reporting_cli._sha(path))
    refuses(api, capsys, reason)


def test_nothing_is_sent_without_a_key_or_with_another_works_table(api, capsys, monkeypatch):
    _, table, _ = api
    monkeypatch.setattr(sample, "load_named_secret", lambda name: False)
    refuses(api, capsys, "ANTHROPIC_API_KEY is not in the secrets file")
    with open(table, "a") as f:
        f.write("x")
    refuses(api, capsys, "the works table is not that of version")


def test_the_frozen_record_is_the_tracked_one(codebook):  # noqa: F811
    path = ROOT / "data" / "reporting" / sample.FREEZE
    assert reporting_cli._sha(path) == sample.FREEZE_SHA256
    assert sample.not_as_frozen(json.loads(path.read_text()), codebook) == []
    assert sample.LIMIT_USD == 35.0 and sample.SLICE == 100


# -- the limit, and going on after a stop ---------------------------------------------------------


def test_one_limit_holds_over_all_slices_and_the_same_command_goes_on(api, capsys, monkeypatch):
    paths, table, fake = api
    prices = tagging.load_prices(ROOT / sample.read_freeze(paths)["prices"]["file"])
    assert read(paths, table) == 0
    whole = sample.cost_so_far(paths, prices)
    shutil.rmtree(sample.sample_runs(paths))
    capsys.readouterr()
    fake.__init__(answer(CODED))
    monkeypatch.setattr(sample, "LIMIT_USD", round(whole * 0.7, 6))
    assert read(paths, table) in (reporting_cli.EXIT_BUDGET, INPUT)
    spent = sample.cost_so_far(paths, prices)
    assert 0 < spent <= sample.LIMIT_USD
    sent = sum(n for kind, n in (e for e in fake.events if e != "sync"))
    assert 0 < sent < 48
    with pytest.raises(ReportingError):
        sample.sample_codes(paths, sample.STUDY)
    monkeypatch.setattr(sample, "LIMIT_USD", 35.0)
    assert read(paths, table) == 0
    assert sum(n for kind, n in (e for e in fake.events if e != "sync")) == 48
    assert set(sample.sample_codes(paths, sample.STUDY)) == IDS


def test_a_batch_that_was_sent_is_fetched_and_not_sent_again(api, monkeypatch):
    paths, table, fake = api
    real, calls = fake.handler, []

    def cut(request):
        calls.append(request.method)
        if request.method == "GET" and len(fake.batches) == 2:
            raise KeyboardInterrupt
        return real(request)

    monkeypatch.setattr(fake, "handler", cut)
    with pytest.raises(KeyboardInterrupt):
        read(paths, table)
    assert sum(e != "sync" for e in fake.events) == 2
    monkeypatch.setattr(fake, "handler", real)
    assert read(paths, table) == 0
    assert [n for _, n in (e for e in fake.events if e != "sync")] == [10, 10, 4] * 2


def test_codes_of_other_works_are_refused(api):
    paths, table, _ = api
    assert read(paths, table) == 0
    texts = reporting_cli.store(paths)
    row = {"id": "W24", "part": "study", "eligible": 0, "reason": "too_short"}
    texts.add({**texts.rows()["W24"], **row})
    with pytest.raises(ReportingError, match="exactly the works of the sample"):
        sample.sample_codes(paths, sample.STUDY)


# -- the dry run ----------------------------------------------------------------------------------


def test_the_dry_run_sends_nothing_and_says_what_is_missing(api, capsys, monkeypatch):
    paths, table, fake = api
    rates = sample.Rates(5000, 0.4, 600, 4000, 0.4)
    monkeypatch.setattr(sample, "_pilot_ids", lambda _: ["W3"])
    monkeypatch.setattr(sample, "pilot_rates", lambda folder, lengths: rates)
    gold.locks_path(paths).unlink()
    capsys.readouterr()
    assert read(paths, table, "--dry-run") == 0
    out = capsys.readouterr().out
    assert "in the way: coder_1 is not locked" in out and "nothing was sent" in out
    assert not fake.headers and not sample.sample_runs(paths).exists()


def test_the_expected_price_is_that_of_a_reading(api):
    """The rates taken from a reading give that reading's own price."""
    paths, table, _ = api
    assert read(paths, table) == 0
    prices = tagging.load_prices(ROOT / sample.read_freeze(paths)["prices"]["file"])
    lengths = {w: len(t) for w, t in sample.read_texts(paths, table, sorted(IDS))}
    folder = sample.run_dir_of(paths, sample.STUDY, 1)
    model = json.loads((folder / tagging.MANIFEST).read_text())["model"]
    held = {w: lengths[w] for w in sample.model.run_counts(folder)["works"]}
    rates = sample.pilot_rates(folder, held)
    price = sample.expected_price([list(held.values())], rates, prices.price(model))
    # The mock writes the cache at every third request of a batch; the estimate reads it.
    assert price["all"] == pytest.approx(population.ledger_cost(folder, prices), rel=0.25)
    assert price["kept_back_at_most"] > price["works"]
