"""A monthly version whose draft pull request was closed without a merge: taking it back, what
the state then says, and the way to its second delivery. Every store is invented and in a
temporary folder; no network, no model."""

from __future__ import annotations

import json

import pytest

from commatlas import monthly
from commatlas.cli import main
from commatlas.codestore import SEED


def entry(version, run, pr, **more):
    return {
        "version": version,
        "works": f"runs/{run}/works.parquet",
        "exclusions": f"runs/{run}/exclusions.csv",
        "codes": f"runs/{run}/codes.parquet",
        "changes": True,
        "delivered": True,
        "run": run,
        "pack": f"release/{version}",
        "added_utc": f"{run}T15:00:00Z",
        "pr": pr,
        "hub_commit": f"{pr}" * 40,
        "delivered_utc": f"{run}T15:57:00Z",
        **more,
    }


def invented_store(root):
    """A store of the real one's shape: a first version without a pull request or a pack, a
    version built twice (the first time moved aside, never delivered), and three deliveries."""
    first = {
        "version": "1.0.0",
        "works": "base/1.0.0/works.parquet",
        "exclusions": "base/1.0.0/exclusions.csv",
        "changes": False,
        "delivered": True,
        "added_utc": "2026-11-26T10:00:00Z",
    }
    aside = entry("1.1.0", "2026-11-26", 0, delivered=False, moved_aside="1.1.0-undelivered-x")
    for name in ("pr", "hub_commit", "delivered_utc", "codes"):
        del aside[name]
    versions = [
        first,
        aside,
        entry("1.1.0", "2026-12-01", 1),
        entry("1.1.1", "2026-12-12", 2),
        entry("1.2.0", "2026-12-12", 3, carries="1.1.1"),
    ]
    store = monthly.Store(root)
    for v in versions:
        names = [v["works"], v["exclusions"], v.get("codes") or f"codes/{SEED}"]
        if v.get("pack") and v["delivered"]:
            names.append(f"{v['pack']}/manifest.json")
        for name in names:
            path = store.path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"version": v["version"], "files": []}))
        if v.get("run"):
            stages = {"estimate": {}, "build": {}}
            record = {"base_version": "1.0.0", "version": v["version"], "stages": stages}
            (store.root / "runs" / v["run"] / "run.json").write_text(json.dumps(record))
    # as the job writes it: another indent than the package's
    store.state_path.write_text(json.dumps({"what": "invented", "versions": versions}, indent=1))
    return store


def add_run(store, day, base, stages):
    folder = store.root / "runs" / day
    folder.mkdir(parents=True)
    record = {"base_version": base, "version": "1.2.1", "stages": {s: {} for s in stages}}
    (folder / "run.json").write_text(json.dumps(record))


def take_back(store, version="1.2.0", pr="3", reason="an invented reason"):
    return main(["monthly", "withdraw", "--store", str(store.root), "--version", version,
                 "--pr", pr, "--reason", reason])  # fmt: skip


def listing(store):
    return sorted(str(p.relative_to(store.root)) for p in store.root.rglob("*"))


REFUSALS = {
    "an empty reason": ({"reason": "  "}, None, "a withdrawal needs a reason."),
    "an earlier version": (
        {"version": "1.1.1", "pr": "2"},
        None,
        "1.1.1 is not the last delivered version, which is 1.2.0.",
    ),
    "a version nobody built": (
        {"version": "1.2.1", "pr": "4"},
        None,
        "1.2.1 is not the last delivered version, which is 1.2.0.",
    ),
    "another pull request's number": (
        {"pr": "4"},
        None,
        "1.2.0 went out as pull request #3, not #4.",
    ),
    "delivered by hand": (
        {},
        lambda store, state: state["versions"][-1].pop("pr"),
        "1.2.0 was delivered by hand: the state holds no pull request's number for it.",
    ),
    "an unfinished run on it": (
        {},
        lambda store, state: add_run(store, "2027-01-12", "1.2.0", ["estimate", "harvest"]),
        "the run of 2027-01-12 is unfinished and compares with 1.2.0: finish it, or move its "
        "folder out of runs/, first.",
    ),
    "no version before it": (
        {},
        lambda store, state: state.update(versions=state["versions"][-1:]),
        "no version was delivered before 1.2.0, so there is none to compare with.",
    ),
    "the works before it missing": (
        {},
        lambda store, state: store.path("runs/2026-12-12/works.parquet").rename(
            store.root / "elsewhere.parquet"
        ),
        "files of 1.1.1, which the next run would compare with, are missing: "
        "runs/2026-12-12/works.parquet.",
    ),
    "the pack before it missing": (
        {},
        lambda store, state: store.path("release/1.1.1").rename(store.root / "release/away"),
        "files of 1.1.1, which the next run would compare with, are missing: "
        "release/1.1.1/manifest.json.",
    ),
}


@pytest.mark.parametrize("case", REFUSALS)
def test_a_refusal_writes_nothing(case, tmp_path, capsys):
    arguments, change, words = REFUSALS[case]
    store = invented_store(tmp_path / "store")
    if change:
        state = store.state()
        change(store, state)
        store.state_path.write_text(json.dumps(state, indent=1))
    before, files = store.state_path.read_bytes(), listing(store)
    assert take_back(store, **arguments) == 2
    out = capsys.readouterr()
    assert out.err == f"refused: {words} Nothing was written.\n" and out.out == ""
    assert store.state_path.read_bytes() == before and listing(store) == files


def test_the_last_version_is_taken_back(tmp_path, capsys):
    store = invented_store(tmp_path / "store")
    before, files = store.state(), listing(store)
    assert take_back(store, reason=" the card named\na wrong date ") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("taken back: 1.2.0 (pull request #3, the run of 2026-12-12).")
    assert out[1] == "the last delivered version: 1.1.1; the next run builds 1.1.2"
    assert out[2].startswith(
        "WARNING: only for a pull request that was closed without a merge. If #3 was merged"
    )
    assert len(out) == 3
    after = store.state()
    # nothing but the entry changed, and the entry keeps all it said
    assert after["versions"][:-1] == before["versions"][:-1] and after["what"] == before["what"]
    old, new = before["versions"][-1], after["versions"][-1]
    mark = new.pop("withdrawn")
    assert mark["pr"] == 3 and mark["reason"] == "the card named a wrong date"
    assert mark["utc"].endswith("Z") and set(mark) == {"pr", "reason", "utc"}
    assert new == {**old, "delivered": False}
    # no file moved, none left behind
    assert listing(store) == files
    assert main(["monthly", "next", "--store", str(store.root)]) == 0
    assert capsys.readouterr().out.strip() == out[1]
    # a second time: refused, and the state stays
    written = store.state_path.read_bytes()
    assert take_back(store) == 2
    assert "1.2.0 (pull request #3) is taken back already (" in capsys.readouterr().err
    assert store.state_path.read_bytes() == written


def test_a_finished_run_on_it_that_was_never_delivered_does_not_hold_it(tmp_path):
    store = invented_store(tmp_path / "store")
    add_run(store, "2027-01-12", "1.2.0", ["estimate", "build"])
    add_run(store, "2027-01-13", "1.1.1", ["estimate"])  # unfinished, on another base
    assert take_back(store) == 0


def test_the_first_versions_codes_are_the_stores_first_part(tmp_path, capsys):
    store = invented_store(tmp_path / "store")
    state = store.state()
    store.save({**state, "versions": state["versions"][:3]})  # 1.1.0 right after 1.0.0
    seed = store.codes_dir / SEED
    away = seed.rename(seed.with_name("away.parquet"))
    assert take_back(store, version="1.1.0", pr="1") == 2
    assert f"files of 1.0.0, which the next run would compare with, are missing: codes/{SEED}." in (
        capsys.readouterr().err
    )
    away.rename(seed)
    assert take_back(store, version="1.1.0", pr="1") == 0
    assert "the next run builds 1.1.0" in capsys.readouterr().out


def test_a_state_that_cannot_be_written_stays_as_it_was(tmp_path, monkeypatch, capsys):
    store = invented_store(tmp_path / "store")
    before = store.state_path.read_bytes()

    def refuse(self, target):
        raise OSError("an invented full disk")

    monkeypatch.setattr("pathlib.Path.replace", refuse)
    assert take_back(store) == 1
    assert "could not be read or written: OSError" in capsys.readouterr().err
    assert store.state_path.read_bytes() == before


def test_what_the_state_says_of_its_versions(tmp_path):
    store = invented_store(tmp_path / "store")
    assert store.released() == ["1.0.0", "1.1.0", "1.1.1", "1.2.0"]  # 1.1.0 once
    assert store.withdrawn() == []
    monthly.withdraw(store, version="1.2.0", pr=3, reason="invented")
    assert store.released() == ["1.0.0", "1.1.0", "1.1.1"]
    pack = store.root / "release"
    assert store.withdrawn() == [{"version": "1.2.0", "pr": 3, "pack": pack / "1.2.0"}]
    # moved aside: found under its new name
    state = store.state()
    state["versions"][-1]["moved_aside"] = "1.2.0-withdrawn-x"
    store.save(state)
    assert store.withdrawn()[0]["pack"] == pack / "1.2.0-withdrawn-x"


def test_the_versions_command_lists_the_state(tmp_path, capsys):
    store = invented_store(tmp_path / "store")
    before = store.state_path.read_bytes()
    command = ["monthly", "versions", "--store", str(store.root)]
    assert main(command) == 0
    delivered = "".join(f"delivered\t{v}\n" for v in ("1.0.0", "1.1.0", "1.1.1", "1.2.0"))
    assert capsys.readouterr().out == delivered
    assert store.state_path.read_bytes() == before
    monthly.withdraw(store, version="1.2.0", pr=3, reason="invented")
    assert main(command) == 0
    assert capsys.readouterr().out == delivered.replace(
        "delivered\t1.2.0\n", f"withdrawn\t1.2.0\t3\t{store.root / 'release/1.2.0'}\n"
    )
    assert main(["monthly", "versions", "--store", str(tmp_path / "nowhere")]) == 2
