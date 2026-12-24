"""A monthly version whose draft pull request was closed without a merge: taking it back, what
the state then says, and the way to its second delivery. Every store is invented and in a
temporary folder; no network, no model."""

from __future__ import annotations

import json
import re
from datetime import date

import pyarrow.parquet as pq
import pytest
import responses

import test_monthly
from commatlas import citation, hfpage, monthly
from commatlas.cli import main
from commatlas.codestore import SEED
from test_monthly import TEXT, FakeTagger, run_month, work_json, world  # noqa: F401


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


# -- the public version ---------------------------------------------------------------------------

SHA = "a1" * 20
API = "https://huggingface.co/api/datasets/obadakr/commatlas"
MANIFEST_URL = f"https://huggingface.co/datasets/obadakr/commatlas/resolve/{SHA}/manifest.json"


def ask(store, mocked, manifest=None, **answer):
    """``monthly public`` with the dataset's main answering ``manifest`` (or as told)."""
    mocked.add(responses.GET, API, json={"sha": SHA, "private": False})
    if manifest is not None:
        answer = {"body": manifest}
    mocked.add(responses.GET, MANIFEST_URL, **answer)
    before, files = store.state_path.read_bytes(), listing(store)
    code = main(["monthly", "public", "--store", str(store.root)])
    assert store.state_path.read_bytes() == before and listing(store) == files
    for call in mocked.calls:
        sent = {h.lower() for h in call.request.headers}
        assert not sent & set(hfpage.CREDENTIAL_HEADERS), sent
    return code


def test_the_public_version_is_the_base(tmp_path, mocked, capsys, monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "invented")  # as in the monthly job, and never sent
    store = invented_store(tmp_path / "store")
    manifest = store.path("release/1.2.0/manifest.json").read_bytes()
    assert ask(store, mocked, manifest) == 0
    out = capsys.readouterr()
    assert out.out == (
        "the public version is the store's base (1.2.0); its manifest equals the pack's\n"
    )
    assert out.err == f"obadakr/commatlas: main is at {SHA}\n"


def test_another_manifest_of_the_same_version_is_said_and_does_not_stop(tmp_path, mocked, capsys):
    store = invented_store(tmp_path / "store")
    assert ask(store, mocked, b'{"version": "1.2.0", "files": [], "card": "changed"}') == 0
    assert capsys.readouterr().out == (
        "the public version is the store's base (1.2.0); its manifest differs from the pack's in "
        "the store, as after a change of the card on main; only the version decides\n"
    )


def test_an_older_public_version_names_the_pull_request(tmp_path, mocked, capsys):
    store = invented_store(tmp_path / "store")
    assert ask(store, mocked, b'{"version": "1.1.1"}') == 3
    assert capsys.readouterr().out == (
        "Version 1.2.0 went out as pull request #3 and is not public (the dataset's main holds "
        "1.1.1): merge it, or, if it was closed without a merge, take it back (commatlas monthly "
        "withdraw).\n"
    )


def test_a_newer_public_version_is_a_stop_of_its_own(tmp_path, mocked, capsys):
    store = invented_store(tmp_path / "store")
    monthly.withdraw(store, version="1.2.0", pr=3, reason="a mistake: it was merged")
    assert ask(store, mocked, b'{"version": "1.2.0"}') == 4
    assert capsys.readouterr().out == (
        "The dataset's main holds 1.2.0, newer than 1.1.1, the last version the store holds as "
        "delivered: if 1.2.0 was taken back although it had been merged, put it back first.\n"
    )


@pytest.mark.parametrize(
    "answer",
    [
        {"status": 503},
        {"status": 404},
        {"body": "<html>"},
        {"body": "[]"},
        {"body": '{"files": []}'},
        {"body": '{"version": "1.2"}'},
        {"body": '{"version": null}'},
        {"body": b"\xff\xfe"},
    ],
    ids=str,
)
def test_a_main_that_cannot_be_read_is_never_taken_for_the_base(answer, tmp_path, mocked, capsys):
    assert ask(invented_store(tmp_path / "store"), mocked, **answer) == 5
    assert capsys.readouterr().out == monthly.UNREAD_SENTENCE + "\n"


@pytest.mark.parametrize("answer", [{"status": 500}, {"body": "no"}, {"json": {}}, {"json": []}])
def test_a_dataset_that_names_no_commit_is_not_read_further(answer, tmp_path, mocked, capsys):
    store = invented_store(tmp_path / "store")
    mocked.add(responses.GET, API, **answer)
    assert main(["monthly", "public", "--store", str(store.root)]) == 5
    out = capsys.readouterr()
    assert out.out == monthly.UNREAD_SENTENCE + "\n"
    assert out.err.startswith("SIGNED-OUT CHECK FAILED") and len(mocked.calls) == 1


def test_no_network_is_unread_and_no_store_asks_nobody(tmp_path, mocked, capsys):
    store = invented_store(tmp_path / "store")
    assert main(["monthly", "public", "--store", str(store.root)]) == 5  # no answer is mocked
    assert "ConnectionError" in capsys.readouterr().err
    calls = len(mocked.calls)
    assert main(["monthly", "public", "--store", str(tmp_path / "nowhere")]) == 2
    assert len(mocked.calls) == calls and "no state in" in capsys.readouterr().err


def test_versions_are_compared_as_numbers_and_a_first_version_has_no_pack(tmp_path):
    store = invented_store(tmp_path / "store")
    assert monthly.compare_public(store, b'{"version": "1.10.0"}')[0] == monthly.PUBLIC_NEWER
    state = store.state()
    store.save({**state, "versions": state["versions"][:1]})
    code, sentence = monthly.compare_public(store, b'{"version": "1.0.0"}')
    assert code == 0 and sentence.endswith("the store holds no pack of it, so its manifest was not "
                                           "compared")  # fmt: skip
    code, sentence = monthly.compare_public(store, b'{"version": "0.9.0"}')
    assert code == 3 and "was delivered by hand and is not public" in sentence


# -- from a closed draft to the second delivery, with every stage of the runs ----------------------


def deliver(store, pr):
    """The state as the monthly job marks it once the draft is open."""
    state = store.state()
    state["versions"][-1].update(delivered=True, pr=pr, hub_commit="c" * 40)
    store.save(state)


def move_aside(store, stamp):
    """What the monthly job's next start does with the packs that are not delivered."""
    state = store.state()
    for v in state["versions"]:
        if v.get("delivered") or v.get("moved_aside"):
            continue
        name = f"{v['version']}-{'withdrawn' if v.get('withdrawn') else 'undelivered'}-{stamp}"
        for suffix in ("-gold", "-inputs.json", ""):
            (store.releases / f"{v['version']}{suffix}").rename(store.releases / f"{name}{suffix}")
        v["moved_aside"] = name
    store.save(state)


def on_the_hub(pack):
    """A commit that holds a pack, as the Hub lists it: large files by their LFS hash."""
    manifest = (pack / "manifest.json").read_bytes()
    files = [
        {"path": f["path"], "sha256": f["sha256"], "blob_id": "f" * 40}
        for f in json.loads(manifest)["files"]
    ]
    blob = hfpage.git_blob_id(manifest)
    return {"files": [*files, {"path": "manifest.json", "sha256": None, "blob_id": blob}]}


def history(store, tmp_path, refs, commits):
    """The history check as the publish script asks it: the versions from the state."""
    path = tmp_path / "listing.json"
    path.write_text(
        json.dumps(
            {
                "refs": {r: {"kind": "any", "target": c[0], "commits": c} for r, c in refs.items()},
                "commits": commits,
            }
        )
    )
    args = ["page", "history", "--dataset", "x/y", "--listing", str(path)]
    for version in store.released()[1:]:  # the first version's pack is not in this store
        args += ["--pack", str(store.releases / version)]
    for w in store.withdrawn():
        args += ["--withdrawn", f"{w['pr']}={w['pack']}"]
    return main(args)


def pull(monkeypatch, *works):
    """What OpenAlex holds from now on (the first five are the harvest's of the other tests)."""
    monkeypatch.setattr(test_monthly, "PULL", [*BEFORE[:1], *works, *BEFORE[1:]])


BEFORE = [w for w in test_monthly.PULL if not w["id"].endswith("/W2")]


def test_from_a_closed_draft_to_the_second_delivery(world, mocked, monkeypatch, tmp_path, capsys):  # noqa: F811
    monkeypatch.delitem(citation.VERSION_DOIS, "1.1.0", raising=False)
    monkeypatch.delitem(citation.VERSION_DOIS, "1.1.1", raising=False)
    paths, store, codes = world
    mocked.add_callback(
        responses.GET,
        re.compile(r"https://api\.openalex\.org/.*"),
        callback=lambda request: test_monthly.answer(request),
    )
    # 1.1.0: delivered as pull request 1 and merged
    run_month(paths, store, codes, FakeTagger())
    deliver(store, 1)
    # 1.1.1: W2's abstract changed and W13 is new; delivered as pull request 2, then closed
    w2 = work_json("W2", "An invented title for W2", TEXT.format("W2") + " Rewritten in part.")
    w13 = work_json("W13", "A title of January", TEXT.format("W13"), day="2027-01-05")
    pull(monkeypatch, w2, w13)
    january = FakeTagger()
    closed = run_month(paths, store, codes, january, day=date(2027, 1, 12))
    assert (closed.record["base_version"], closed.record["version"]) == ("1.1.0", "1.1.1")
    assert sorted(w for ids in january.ids.values() for w in ids) == ["W13", "W2"]
    deliver(store, 2)
    first_pack = json.loads((store.releases / "1.1.0" / "manifest.json").read_text())
    closed_pack = on_the_hub(store.releases / "1.1.1")

    # the job stops: main still holds 1.1.0
    main_110 = json.dumps(first_pack).encode()
    code, sentence = monthly.compare_public(store, main_110)
    assert code == monthly.PUBLIC_OLDER and "Version 1.1.1 went out as pull request #2" in sentence
    # and without the withdrawal, the next run would have compared with the closed version
    assert monthly.next_run(store) == {"base": "1.1.1", "next": "1.1.2"}

    assert take_back(store, version="1.1.1", pr="2") == 0
    assert "the last delivered version: 1.1.0; the next run builds 1.1.1" in capsys.readouterr().out
    assert monthly.compare_public(store, main_110)[0] == monthly.PUBLIC_SAME
    move_aside(store, "2027-01-13T1537Z")
    aside = store.releases / "1.1.1-withdrawn-2027-01-13T1537Z"
    assert store.withdrawn() == [{"version": "1.1.1", "pr": 2, "pack": aside}]
    assert (aside / "manifest.json").is_file() and not (store.releases / "1.1.1").exists()

    # the new run, a day later: W14 is new since the closed one
    w14 = work_json("W14", "A later title", TEXT.format("W14"), day="2027-01-12")
    pull(monkeypatch, w2, w13, w14)
    again = FakeTagger()
    run = run_month(paths, store, codes, again, day=date(2027, 1, 13))
    assert (run.record["base_version"], run.record["version"]) == ("1.1.0", "1.1.1")
    # only the work that the closed version did not have is tagged
    assert [w for ids in again.ids.values() for w in ids] == ["W14"]
    assert run.record["stages"]["select"]["selected"] == 1
    assert run.record["stages"]["build"]["release_check"] == "passes"
    pack = store.releases / "1.1.1"
    works = {r["id"]: r for r in pq.read_table(pack / "works.parquet").to_pylist()}
    held = {w: (works[w]["codes_from_version"], works[w]["tag_run_id"][:16]) for w in works
            if works[w]["tagged"]}  # fmt: skip
    assert held["W13"] == held["W2"] == ("1.1.1", "monthly-20270112")
    assert held["W14"] == ("1.1.1", "monthly-20270113")
    assert held["W1"] == ("1.1.0", "monthly-20261212") and held["W5"][0] == "1.0.0"
    # the changes since 1.1.0: those the closed version had, and the new one
    changes = pq.read_table(pack / "changes.parquet").to_pylist()
    assert {(r["version"], r["previous_version"]) for r in changes} == {("1.1.1", "1.1.0")}
    kinds = {(r["id"], r["kind"]) for r in changes}
    was = {(r["id"], r["kind"])
           for r in pq.read_table(aside / "changes.parquet").to_pylist()}  # fmt: skip
    assert {("W2", "abstract"), ("W2", "retagged"), ("W13", "new")} <= was
    assert kinds == was | {("W14", "new")}
    retagged = next(r for r in changes if r["kind"] == "retagged")
    assert retagged["old_primary_topic"] == "political"  # the codes 1.1.0 had
    card = (pack / "README.md").read_text()
    assert "Version 1.1.1** updates version 1.1.0" in card
    assert "2 from the monthly run of 2027-01-12 and 1 from the monthly run of 2027-01-13" in card

    # the history: the closed pull request is still listed, and its files count there only
    commits = {
        "a" * 40: on_the_hub(store.releases / "1.1.0"),
        "b" * 40: closed_pack,
        "d" * 40: on_the_hub(pack),
    }
    refs = {"refs/heads/main": ["a" * 40], "refs/pr/2": ["b" * 40, "a" * 40]}
    assert history(store, tmp_path, refs, {k: commits[k] for k in ("a" * 40, "b" * 40)}) == 0
    assert "taken back: 1.1.1, whose files count in refs/pr/2 only" in capsys.readouterr().out
    assert history(store, tmp_path, {**refs, "refs/tags/v1.1.1": ["b" * 40]}, commits) == 1
    assert "reached from refs/tags/v1.1.1)" in capsys.readouterr().out

    # the second delivery, as pull request 3; then its merge
    deliver(store, 3)
    assert monthly.compare_public(store, main_110)[1].startswith(
        "Version 1.1.1 went out as pull request #3 and is not public"
    )
    refs["refs/pr/3"] = ["d" * 40, "a" * 40]
    assert history(store, tmp_path, refs, commits) == 0
    refs["refs/heads/main"] = ["d" * 40, "a" * 40]
    assert history(store, tmp_path, refs, commits) == 0
    code, sentence = monthly.compare_public(store, (pack / "manifest.json").read_bytes())
    assert code == monthly.PUBLIC_SAME and sentence.endswith("its manifest equals the pack's")
    assert store.released() == ["1.0.0", "1.1.0", "1.1.1"]
    assert monthly.next_run(store) == {"base": "1.1.1", "next": "1.1.2"}
    # and the month after compares with the second one
    assert store.base()["run"] == "2027-01-13"
