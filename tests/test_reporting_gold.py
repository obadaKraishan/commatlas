"""The reporting study's gold set: the draw, the kit, the count after a sitting, the lock. Every
work, text and code here is invented."""

from __future__ import annotations

import hashlib
import json
import random
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from commatlas import coding, content, reporting, reporting_cli, study
from commatlas import reporting_coding as kit
from commatlas import reporting_gold as gold
from commatlas.config import Paths
from commatlas.reporting import COMPUTATIONAL, CONTENT_ANALYSIS, OTHER, ReportingError
from test_reporting_coding import CODED, EMPTY, codebook, fill_sheet, names  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
TERM, NO_TERM = gold.TERM, gold.NO_TERM
SIZES = {CONTENT_ANALYSIS: 5, COMPUTATIONAL: 4, OTHER: 3}


def usable(term: int, without: int, group: str = OTHER, start: int = 1) -> list[gold.Usable]:
    period = reporting.PERIODS[1]
    return [gold.Usable(f"W{start + n}", group, period, n < term) for n in range(term + without)]


# -- the draw -------------------------------------------------------------------------------------


def test_the_studys_sizes_are_those_of_the_plan():
    assert gold.SIZE == {CONTENT_ANALYSIS: 75, COMPUTATIONAL: 38, OTHER: 37}
    works = [
        *usable(100, 100, CONTENT_ANALYSIS),
        *usable(50, 50, COMPUTATIONAL, 1001),
        *usable(60, 60, OTHER, 2001),
    ]
    drawn = gold.draw(works)
    assert gold._table(drawn, "group", "half") == {
        CONTENT_ANALYSIS: {TERM: 38, NO_TERM: 37},
        COMPUTATIONAL: {TERM: 19, NO_TERM: 19},
        OTHER: {TERM: 19, NO_TERM: 18},
    }
    assert sorted(r["second"] for r in drawn if r["second"]) == list(range(1, 51))


def test_the_draw_is_the_seeded_order_whatever_the_order_of_the_works():
    works = usable(9, 9)
    drawn = gold.draw(works, {OTHER: 7})
    shuffled = random.Random(3).sample(works, len(works))
    assert gold.draw(shuffled, {OTHER: 7}) == drawn
    for half, n in ((TERM, 4), (NO_TERM, 3)):
        ids = [w.id for w in works if w.half == half]
        ids.sort(key=lambda w: hashlib.sha256(f"20261225:gold:{w}".encode()).hexdigest())
        assert [r["id"] for r in drawn if r["half"] == half] == ids[:n]
        assert [r["place"] for r in drawn if r["half"] == half] == list(range(1, n + 1))
    second = sorted(
        (r["id"] for r in drawn),
        key=lambda w: hashlib.sha256(f"20261225:second:{w}".encode()).hexdigest(),
    )
    assert [r["id"] for r in sorted(drawn, key=lambda r: r["second"])] == second


@pytest.mark.parametrize(
    ("term", "without", "taken"),
    [(9, 9, (4, 3)), (2, 9, (2, 5)), (9, 1, (6, 1)), (0, 7, (0, 7)), (4, 3, (4, 3))],
)
def test_a_half_with_too_few_works_is_filled_by_the_other(term, without, taken):
    drawn = gold.draw(usable(term, without), {OTHER: 7})
    assert tuple(sum(r["half"] == h for r in drawn) for h in gold.HALVES) == taken


def test_a_group_that_is_too_small_stops_the_draw():
    with pytest.raises(ReportingError, match="6 usable works, and the gold set needs 7"):
        gold.draw(usable(3, 3), {OTHER: 7})


def test_the_draw_waits_for_the_downloader(tmp_path):
    log = tmp_path / "download.log"
    now = datetime(2026, 12, 29, 20, 0, tzinfo=timezone.utc)
    quiet = gold.no_file_is_coming
    assert quiet(log, False, now) and not quiet(log, True, now)
    waits = "2026-12-29 00:58:38Z waiting until {} UTC: the day's limit; 620 works left\n"
    log.write_text("x\n" + waits.format("2026-12-30 00:05"))
    assert quiet(log, True, now)
    log.write_text(waits.format("2026-12-29 20:03"))
    assert not quiet(log, True, now)
    log.write_text(waits.format("2026-12-30 00:05") + "2026-12-30 00:05:40Z W1 other: eligible\n")
    assert not quiet(log, True, now)


# -- a small study on a made-up drive -------------------------------------------------------------


def xml(term: bool) -> bytes:
    said = "The data are available in a public repository." if term else "Two people read posters."
    return (
        '<TEI xmlns="http://www.tei-c.org/ns/1.0"><teiHeader/><text><body><div><head>Method</head>'
        f"<p>{said}</p></div></body></text></TEI>"
    ).encode()


@pytest.fixture
def small(tmp_path, monkeypatch):
    """24 usable works in three groups, two of another language and one pilot work."""
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(gold, "SIZE", SIZES)
    monkeypatch.setattr(gold.draw, "__defaults__", (SIZES,))
    monkeypatch.setattr(gold, "SECOND", 6)
    monkeypatch.setattr(gold, "MIN_TEXTS", 20)
    monkeypatch.setattr(gold, "pushed", lambda path: path.is_file())
    paths = Paths(tmp_path / "data")
    root = tmp_path / "drive" / "study"
    root.parent.mkdir()
    content.make_store(root)
    reporting_cli.local(paths).mkdir(parents=True)
    reporting_cli.store_link(paths).symlink_to(root)
    folder = reporting_cli.tracked(paths)
    folder.mkdir(parents=True)
    (folder / "terms_v1.csv").write_text((ROOT / "data/reporting/terms_v1.csv").read_text())
    works_table = tmp_path / "works.parquet"
    works_table.write_text("invented")
    works, orders, texts = [], [], reporting_cli.store(paths)
    for n in range(1, 28):
        group = reporting.GROUPS[n % 3]
        part = "pilot" if n == 27 else "study"
        reason = reporting.NOT_ENGLISH if n in (25, 26) else ""
        works.append(reporting.Work(f"W{n}", group, "2020-2022", 2021, "S1", f"Title of {n}"))
        use = reporting.IN_PILOT if part == "pilot" else reporting.IN_SAMPLE
        row = {"id": f"W{n}", "group": group, "period": "2020-2022", "rank": n}
        orders.append({**row, "position": n / 100, "use": use})
        texts.save(f"W{n}", xml(term=n % 2 == 0))
        texts.add({**row, "part": part, "eligible": int(not reason), "reason": reason})
    digest = reporting.write_orders(reporting_cli.orders_path(paths), orders)
    frame = {
        "version": "1.2.0",
        "orders_sha256": digest,
        "works_table_sha256": reporting_cli._sha(works_table),
    }
    (folder / "frame_v1.json").write_text(json.dumps(frame))
    monkeypatch.setattr(reporting, "frame", lambda _: works)
    return paths, str(works_table)


def run(paths, *args):
    return study.main(["--data-dir", str(paths.data), *args])


def test_the_draw_is_written_once_and_can_be_drawn_again(small, capsys):
    paths, table = small
    assert run(paths, "gold", "halves", "--works", table) == 0
    out = capsys.readouterr().out
    assert "24 usable texts" in out and not gold.gold_path(paths).exists()
    assert run(paths, "gold", "draw", "--works", table) == 0
    held = json.loads(gold.gold_path(paths).read_text())
    assert [len([w for w in held["works"] if w["group"] == g]) for g in SIZES] == [5, 4, 3]
    assert held["index_rows"] == 27 and held["usable_texts"] == 24
    assert held["usable_texts_by_half"][OTHER] == {TERM: 4, NO_TERM: 4}
    assert not {"W25", "W26", "W27"} & {w["id"] for w in held["works"]}
    text = gold.gold_path(paths).read_text()
    assert "Title of" not in text and "posters" not in text
    assert run(paths, "gold", "draw", "--works", table) == reporting_cli.EXIT_INPUT
    # Later texts don't change the draw of that day.
    texts = reporting_cli.store(paths)
    texts.save("W99", xml(term=True))
    texts.add({"id": "W99", "group": OTHER, "period": "2020-2022", "part": "study", "eligible": 1})
    assert run(paths, "gold", "draw", "--works", table, "--check") == 0
    held["works"][0]["id"] = "W1000"
    gold.gold_path(paths).write_text(json.dumps(held))
    assert run(paths, "gold", "draw", "--works", table, "--check") == reporting_cli.EXIT_ERROR


def test_the_draw_refuses_other_inputs_and_a_coming_file(small, capsys, monkeypatch):
    paths, table = small
    monkeypatch.setattr(content.Lock, "holder", lambda self: "1")
    assert run(paths, "gold", "draw", "--works", table) == reporting_cli.EXIT_INPUT
    assert "a file may be coming in" in capsys.readouterr().err
    monkeypatch.setattr(content.Lock, "holder", lambda self: None)
    monkeypatch.setattr(gold, "MIN_TEXTS", 25)
    assert run(paths, "gold", "draw", "--works", table) == reporting_cli.EXIT_STOP
    Path(table).write_text("another table")
    assert run(paths, "gold", "draw", "--works", table) == reporting_cli.EXIT_INPUT
    orders = reporting_cli.orders_path(paths)
    orders.write_text(orders.read_text() + "W1,other,2020-2022,1,0.1,sample\n")
    assert run(paths, "gold", "draw", "--works", table) == reporting_cli.EXIT_INPUT
    assert not gold.gold_path(paths).exists()


def test_a_pilot_work_among_the_texts_stops_the_draw(small, capsys):
    paths, table = small
    index = reporting_cli.store(paths).index
    index.write_text(index.read_text().replace(",pilot,", ",study,"))
    assert run(paths, "gold", "draw", "--works", table) == reporting_cli.EXIT_INPUT
    assert "W27 is a work of the pilot" in capsys.readouterr().err


def test_a_file_that_comes_in_during_the_draw_stops_it(small, monkeypatch):
    paths, table = small
    real = gold.usable_works

    def slow(*args):
        found = real(*args)
        reporting_cli.store(paths).add({"id": "W99", "part": "study", "eligible": 1})
        return found

    monkeypatch.setattr(gold, "usable_works", slow)
    assert run(paths, "gold", "draw", "--works", table) == reporting_cli.EXIT_INPUT
    assert not gold.gold_path(paths).exists()


# -- the kit --------------------------------------------------------------------------------------


@pytest.fixture
def ready(small):
    paths, table = small
    assert run(paths, "gold", "draw", "--works", table) == 0
    assert run(paths, "gold", "kit", "--works", table) == 0
    return paths, table


def test_no_page_before_the_draw_is_public(small, monkeypatch, capsys):
    paths, table = small
    kit_ = ("gold", "kit", "--works", table)
    assert run(paths, *kit_) == reporting_cli.EXIT_INPUT  # no draw
    assert run(paths, "gold", "draw", "--works", table) == 0
    monkeypatch.setattr(gold, "pushed", lambda path: False)
    assert run(paths, *kit_) == reporting_cli.EXIT_INPUT
    assert "not public yet" in capsys.readouterr().err
    assert not gold.gold_dir(paths).exists()


def test_the_kit_shows_no_group_and_never_replaces_a_sheet(ready, capsys):
    paths, table = ready
    folder = gold.gold_dir(paths)
    works = gold.gold_works(paths)
    pages = sorted(folder.glob("pages/W*.html"))
    assert {p.stem for p in pages} == {w["id"] for w in works} and len(pages) == 12
    for page in (*pages, folder / "pages" / "index.html"):
        text = page.read_text()
        assert not any(g in text for g in (CONTENT_ANALYSIS, COMPUTATIONAL)), page.name
    sheet = folder / "sheets" / "coder_1.xlsx"
    ids = [r["id"] for r in coding.read_sheet(sheet)]
    assert ids == gold.sheet_ids(paths, gold.FIRST) and ids != [w["id"] for w in works]
    held = sheet.read_bytes()
    assert run(paths, "gold", "kit", "--works", table) == reporting_cli.EXIT_INPUT
    assert "never written over" in capsys.readouterr().err and sheet.read_bytes() == held


# -- after a sitting ------------------------------------------------------------------------------

NOTE = "a doubt that nobody else reads"


def test_a_sitting_names_cells_and_never_a_code_or_a_note(ready, capsys):
    paths, _ = ready
    sheet = gold.gold_dir(paths) / "sheets" / "coder_1.xlsx"
    ids = gold.sheet_ids(paths, gold.FIRST)
    rows = {
        ids[0]: {**CODED, "minutes": 3, "notes": NOTE},
        ids[1]: {"cannot_code": "unusable_text"},
        ids[2]: {**CODED, "coders": None, "reliability_sample": None, "notes": NOTE},
        ids[3]: {**EMPTY, "coders": "three_or_more", "minutes": 2},
        ids[4]: {"cannot_code": "other", "minutes": 1},
        ids[5]: {**EMPTY, "minutes": "long", "data_sharing": "a sentence"},
    }
    fill_sheet(sheet, rows)
    before = (sheet.read_bytes(), sheet.stat().st_mtime_ns)
    capsys.readouterr()
    assert run(paths, "gold", "sitting") == 0
    out = capsys.readouterr().out
    assert "2 of 12 works are done, 10 to go" in out and "not started: 6" in out
    assert f"{ids[2]} still needs: coders, reliability_sample, minutes" in out
    assert f"{ids[3]} does not fit: coders" in out
    assert f"{ids[4]} still needs: notes" in out
    assert f"{ids[5]} does not fit: data_sharing, minutes" in out
    assert "1 of the done ones are marked cannot_code" in out
    book, _ = reporting_cli._study_codebook()
    held = {c for v in book.variables for c in v.codes} | set(kit.CANNOT_CODE_VALUES)
    words = set(out.replace(",", " ").replace(":", " ").split())
    assert not words & held - {"other"} and NOTE not in out and "a sentence" not in out
    assert before == (sheet.read_bytes(), sheet.stat().st_mtime_ns)
    copies = list(gold.copies_dir(paths).glob("*.xlsx"))
    assert len(copies) == 1 and copies[0].read_bytes() == sheet.read_bytes()
    assert run(paths, "gold", "sitting") == 0
    assert "nothing changed since the copy" in capsys.readouterr().out
    assert len(list(gold.copies_dir(paths).glob("*.xlsx"))) == 1


def test_a_sheet_that_excel_has_open_is_said_so(ready, capsys):
    paths, _ = ready
    owner = gold.gold_dir(paths) / "sheets" / "~$coder_1.xlsx"
    run(paths, "gold", "sitting")
    assert "EXCEL" not in capsys.readouterr().out
    owner.write_bytes(b"")
    assert run(paths, "gold", "sitting") == 0
    assert "EXCEL STILL HAS THE SHEET OPEN" in capsys.readouterr().out
    sheet = gold.gold_dir(paths) / "sheets" / "coder_1.xlsx"
    sheet.write_bytes(b"half a file")
    assert run(paths, "gold", "sitting") == reporting_cli.EXIT_INPUT
    assert "cannot be read just now" in capsys.readouterr().err


def test_a_sitting_calls_done_what_the_full_check_calls_done(codebook, names):  # noqa: F811
    """On random rows, a work is done exactly when the sheet's own check has nothing against it."""
    rng = random.Random(20261225)
    ids = [f"W{n}" for n in range(1, 401)]
    rows = []
    for w in ids:
        base = dict(rng.choice((CODED, EMPTY, {})))
        for v in codebook.variables:
            if rng.random() < 0.08:
                base[v.name] = rng.choice([*v.codes, "", "nonsense"])
        base["minutes"] = rng.choice(("3", "3", "3", "", "x"))
        if rng.random() < 0.1:
            base = {"cannot_code": rng.choice((*kit.CANNOT_CODE_VALUES, "x"))}
            base["notes"] = rng.choice(("", "why"))
        blank = dict.fromkeys(kit.sheet_columns(names), "")
        fixed = {"coder": "coder_1", "provenance": coding.PROVENANCE, "codebook": "x"}
        rows.append({**blank, **base, **fixed, "id": w})
    found = gold.sitting(rows, ids, codebook)
    against = {p.split(":")[0] for p in kit.check_sheet(rows, ids, codebook).problems}
    unfinished = set(found.missing) | set(found.wrong)
    empty = {r["id"] for r in rows if not any(r[n] for n in (*names, "minutes", "cannot_code"))}
    empty -= {r["id"] for r in rows if r["notes"]}
    assert unfinished | empty == against and found.not_started == len(empty)
    assert 50 < found.done == len(ids) - len(against)


def test_rows_that_are_gone_or_changed_are_named(codebook, names):  # noqa: F811
    blank = dict.fromkeys(kit.sheet_columns(names), "")
    rows = [{**blank, "id": w} for w in ("W1", "W1", "a title")]
    problems = gold.sitting(rows, ["W1", "W2"], codebook).problems
    assert problems == [
        "1 rows have an id that is not in this set",
        "W1: its row is there 2 times",
        "W2: its row is gone",
    ]
    assert gold.sitting([{"id": "W1"}], ["W1"], codebook).problems


# -- the lock -------------------------------------------------------------------------------------


def complete(paths, name, change=None, cannot=()):
    """Fill a whole sheet with invented codes."""
    sheet = gold.gold_dir(paths) / "sheets" / f"{name}.xlsx"
    rows = {w: {**CODED, "minutes": 3} for w in gold.sheet_ids(paths, name)}
    rows |= {w: {"cannot_code": "unusable_text"} for w in cannot}
    for w, codes in (change or {}).items():
        rows[w] = {**rows[w], **codes}
    fill_sheet(sheet, rows)
    return sheet


def test_the_lock_takes_a_complete_sheet_once(ready, capsys):
    paths, _ = ready
    lock = ("gold", "lock", "coder_1")
    assert run(paths, *lock) == reporting_cli.EXIT_INPUT  # blank
    sheet = complete(
        paths, "coder_1", cannot=["W1"] if "W1" in gold.sheet_ids(paths, "coder_1") else []
    )
    owner = sheet.with_name("~$coder_1.xlsx")
    owner.write_bytes(b"")
    assert run(paths, *lock) == reporting_cli.EXIT_INPUT
    owner.unlink()
    assert run(paths, *lock) == 0
    held = json.loads(gold.locks_path(paths).read_text())["sheets"]["coder_1"]
    copy = gold.locked_path(paths, "coder_1")
    assert held["sheet_sha256"] == reporting_cli._sha(copy) == reporting_cli._sha(sheet)
    assert copy.stat().st_mode & 0o777 == 0o444
    assert "quantitative" not in gold.locks_path(paths).read_text()
    assert run(paths, *lock) == reporting_cli.EXIT_INPUT
    assert "locked already" in capsys.readouterr().err


def test_a_change_after_the_lock_is_seen_and_a_plain_save_is_not(ready):
    paths, _ = ready
    sheet = complete(paths, "coder_1")
    assert run(paths, "gold", "lock", "coder_1") == 0
    first = gold.locked_sheet(paths, "coder_1")
    assert len(first.codes) == 12
    ids = list(first.codes)
    fill_sheet(sheet, {ids[0]: {"notes": "later"}})  # saved again, no code changed
    assert gold.locked_sheet(paths, "coder_1").codes == first.codes
    fill_sheet(sheet, {ids[0]: {"coders": "one"}})
    with pytest.raises(ReportingError, match="changed after its lock"):
        gold.locked_sheet(paths, "coder_1")
    fill_sheet(sheet, {ids[0]: {"coders": "two"}})
    copy = gold.locked_path(paths, "coder_1")
    copy.chmod(0o644)
    copy.write_bytes(sheet.read_bytes())
    with pytest.raises(ReportingError, match="gone or was changed"):
        gold.locked_sheet(paths, "coder_1")


def test_too_many_works_that_cannot_be_coded_stop_the_lock(ready, monkeypatch):
    paths, _ = ready
    monkeypatch.setattr(gold, "MAX_CANNOT_CODE", 2)
    complete(paths, "coder_1", cannot=gold.sheet_ids(paths, "coder_1")[:3])
    assert run(paths, "gold", "lock", "coder_1") == reporting_cli.EXIT_STOP
    assert not gold.locks_path(paths).exists()


def test_pushed_asks_git_only(tmp_path):
    def git(*args, cwd):
        subprocess.run(
            ["git", "-c", "user.name=x", "-c", "user.email=x@example.org", *args],
            cwd=cwd,
            check=True,
            capture_output=True,
        )

    there, here = tmp_path / "there", tmp_path / "here"
    there.mkdir()
    here.mkdir()
    git("init", "--bare", "-q", ".", cwd=there)
    git("init", "-q", ".", cwd=here)
    git("remote", "add", "origin", str(there), cwd=here)
    path = here / "gold.json"
    path.write_text("1")
    assert not gold.pushed(path)
    git("add", "gold.json", cwd=here)
    git("commit", "-qm", "x", cwd=here)
    assert not gold.pushed(path)
    git("push", "-q", "origin", "HEAD:refs/heads/work", cwd=here)
    assert gold.pushed(path)
    path.write_text("2")
    assert not gold.pushed(path)
