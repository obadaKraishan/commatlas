"""The second coding of the reporting study's gold set, and the check of the source. Every work,
text and code here is invented."""

from __future__ import annotations

import json
import zipfile
from datetime import timedelta

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from commatlas import coding, reporting_cli
from commatlas import reporting_coding as kit
from commatlas import reporting_gold as gold
from commatlas import reporting_second as second
from commatlas.reporting import COMPUTATIONAL, CONTENT_ANALYSIS, OTHER
from commatlas.usage import utc_now
from test_reporting_coding import CODED, codebook, fill_sheet, names  # noqa: F401
from test_reporting_gold import complete, ready, run, small  # noqa: F401

INPUT, ERROR = reporting_cli.EXIT_INPUT, reporting_cli.EXIT_ERROR
PILOT = ["W3", "W8", "W12"]


@pytest.fixture
def there(ready, monkeypatch):  # noqa: F811
    paths, table = ready
    monkeypatch.setattr(second, "_pilot_ids", lambda _: list(PILOT))
    monkeypatch.setattr(second, "SOURCE", {CONTENT_ANALYSIS: 2, COMPUTATIONAL: 2, OTHER: 1})
    return paths, table


def test_the_sizes_are_the_plans():
    assert second.SOURCE == {CONTENT_ANALYSIS: 15, COMPUTATIONAL: 8, OTHER: 7}
    assert second.WAIT.days == 14


def test_a_second_persons_folders_are_whole_and_hold_nothing_else(there, capsys):
    paths, table = there
    first = gold.gold_dir(paths) / "sheets" / "coder_1.xlsx"
    held = first.read_bytes()
    for part, n in (("training", 3), ("gold", 6)):
        assert run(paths, "second", "kit", part, "--works", table) == 0
        folder = second.handed_over(paths, part)
        sheet = folder / "sheets" / "coder_2.xlsx"
        rows = coding.read_sheet(sheet)
        assert len(rows) == n == len(list(folder.glob("pages/W*.html")))
        assert {r["coder"] for r in rows} == {"coder_2"}
        assert run(paths, "second", "zip", part) == 0
        out = reporting_cli.local(paths) / "for-coder_2" / f"{part}_{n}_works.zip"
        listed = zipfile.ZipFile(out).namelist()
        assert len(listed) == n + 3 and all(x.startswith(f"{part}_{n}_works/") for x in listed)
        assert not any("coder_1" in x for x in listed)
    assert {r["id"] for r in rows} == {w["id"] for w in gold.gold_works(paths) if w["second"]}
    # Nothing goes out with another file in it, or with a sheet that holds a code.
    (folder / "pages" / "W999.html").write_text("x")
    assert run(paths, "second", "zip", "gold") == INPUT
    (folder / "pages" / "W999.html").unlink()
    fill_sheet(sheet, {rows[0]["id"]: {"coders": "two"}})
    assert run(paths, "second", "zip", "gold") == INPUT
    assert "not blank" in capsys.readouterr().err
    assert first.read_bytes() == held
    assert not (reporting_cli.store(paths).root / "pilot").exists()


def test_the_trainings_differences_come_with_the_codebooks_rule(there, capsys, codebook):  # noqa: F811
    paths, table = there
    checks = reporting_cli.pilot_dir(paths) / "checks"
    checks.mkdir(parents=True)
    decided = {w: dict(CODED) for w in PILOT}
    decided["W8"] |= {"coders": "one", "human_coding": "qualitative"}
    path = checks / "setups.decided.codes.json"
    path.write_text(json.dumps(decided))
    before = path.read_bytes()
    assert run(paths, "second", "kit", "training", "--works", table) == 0
    sheet = second.handed_over(paths, "training") / "sheets" / "coder_2.xlsx"
    fill_sheet(sheet, {w: {**CODED, "minutes": 2} for w in PILOT[:2]})
    capsys.readouterr()
    assert run(paths, "second", "training-compare", str(sheet)) == INPUT
    assert "not started: 1" in capsys.readouterr().out
    fill_sheet(sheet, {"W12": {"cannot_code": "other", "notes": "why"}})
    assert run(paths, "second", "training-compare", str(sheet)) == 0
    out = capsys.readouterr().out
    assert "2 works, 1 not codable; 2 differences in 1 works. It is no result" in out
    assert "human_coding: 1" in out and "coders: 1" in out and "qualitative" not in out
    page = (second.training_dir(paths) / "coder_2.differences.html").read_text()
    rule = codebook.variable("coders").definition
    assert "qualitative" in page and kit.html.escape(rule) in page and "no result" in page
    assert path.read_bytes() == before


def test_the_first_coder_waits_two_weeks_for_the_second_coding(there, monkeypatch, capsys):
    paths, _ = there
    again = ("second", "again-kit")
    assert run(paths, *again) == INPUT  # no lock
    complete(paths, "coder_1")
    assert run(paths, "gold", "lock", "coder_1") == 0
    assert run(paths, *again) == INPUT
    assert "two weeks after" in capsys.readouterr().err
    now = utc_now()
    monkeypatch.setattr(second, "utc_now", lambda: now + timedelta(days=13, hours=23))
    assert run(paths, *again) == INPUT
    monkeypatch.setattr(second, "utc_now", lambda: now + timedelta(days=14, minutes=1))
    assert run(paths, *again) == 0
    sheet = gold.gold_dir(paths) / "sheets" / "coder_1_again.xlsx"
    rows = coding.read_sheet(sheet)
    assert len(rows) == 6 and {r["coder"] for r in rows} == {"coder_1"}
    assert not any(r["coders"] or r["notes"] for r in rows)
    assert run(paths, *again) == INPUT
    complete(paths, "coder_1_again")
    assert run(paths, "gold", "lock", "coder_1_again") == 0
    assert gold.both_locked(paths)[2] == "coder_1_again"


def test_the_check_of_the_source_waits_for_the_lock(there, tmp_path, capsys):
    paths, _ = there
    ids = [w["id"] for w in gold.gold_works(paths)]
    table = tmp_path / "links.parquet"
    links = {
        "id": ids,
        "doi": [None if w == ids[0] else f"10.9999/{w}" for w in ids],
        "landing_page_url": [f"https://example.org/{w}" for w in ids],
    }
    pq.write_table(pa.table(links), table)
    make = ("second", "source-kit", "--works", str(table))
    assert run(paths, *make) == INPUT and not second.source_sheet(paths).exists()
    complete(paths, "coder_1")
    assert run(paths, *make) == INPUT and not second.source_sheet(paths).exists()
    assert run(paths, "gold", "lock", "coder_1") == 0
    assert run(paths, *make) == 0
    rows = coding.read_sheet(second.source_sheet(paths))
    groups = {w["id"]: w["group"] for w in gold.gold_works(paths)}
    chosen = [r["id"] for r in rows]
    assert sorted(groups[w] for w in chosen) == sorted(
        [CONTENT_ANALYSIS] * 2 + [COMPUTATIONAL] * 2 + [OTHER]
    )
    mine = [w for w in ids if groups[w] == CONTENT_ANALYSIS]
    mine.sort(key=lambda w: gold._place("source", w))
    assert set(mine[:2]) <= set(chosen)
    assert run(paths, *make) == INPUT  # never written over
    assert run(paths, "second", "source-check") == ERROR  # blank
    marks = {w: {"opened": "yes"} for w in chosen}
    marks[chosen[0]] = {"opened": "yes", "coders": "missing", "data_sharing": "missing"}
    marks[chosen[1]] = {"opened": "not_available", "coders": "missing"}
    fill_sheet(second.source_sheet(paths), marks)
    assert run(paths, "second", "source-check") == ERROR
    assert f"{chosen[1]}: its marks do not fit" in capsys.readouterr().err
    fill_sheet(second.source_sheet(paths), {chosen[1]: {"opened": "yes"}})
    assert run(paths, "second", "source-check") == 0
    held = json.loads((paths.results / "reporting_source_check_v1.json").read_text())
    assert held["share"] == 0.4 and held["low"] == pytest.approx(0.1176, abs=1e-4)
    assert held["high"] == pytest.approx(0.7693, abs=1e-4)


def test_the_check_of_the_source_in_counts(names):  # noqa: F811
    blank = dict.fromkeys(["id", "opened", *names, "notes"], "")
    ids = ["W1", "W2", "W3"]
    rows = [{**blank, "id": w, "opened": "yes"} for w in ids]
    rows[0] |= {"coders": "missing", "code_sharing": "missing"}
    rows[2]["opened"] = "not_available"
    counts, problems = second.check_source(rows, ids, names)
    assert problems == [] and counts == {
        "works": 3,
        "opened": 2,
        "not_available": 1,
        "something_missing_in_the_text": 1,
        "by_variable": {"coders": 1, "code_sharing": 1},
    }


def test_a_person_who_joins_after_the_lock_of_a_second_coding_is_not_mixed_in(there):
    paths, _ = there
    complete(paths, "coder_1")
    assert run(paths, "gold", "lock", "coder_1") == 0
    with pytest.raises(gold.ReportingError, match="no second coding"):
        gold.both_locked(paths)
    ids = gold.sheet_ids(paths, "coder_2")
    sheet = gold.gold_dir(paths) / "sheets" / "coder_2.xlsx"
    book, label = reporting_cli._study_codebook()
    kit.write_sheet(sheet, ids, book, coder="coder_2", label=label, pages="../pages")
    complete(paths, "coder_2", cannot=ids[:1])
    assert run(paths, "gold", "lock", "coder_2") == 0
    first, other, name = gold.both_locked(paths)
    assert name == "coder_2" and len(first.codes) == 12 and len(other.codes) == 5
    # A third sheet that holds something and is not locked keeps the models waiting.
    more = gold.gold_dir(paths) / "sheets" / "coder_1_again.xlsx"
    kit.write_sheet(more, ids, book, coder="coder_1", label=label, pages="../pages")
    assert gold.both_locked(paths)[2] == "coder_2"
    fill_sheet(more, {ids[0]: {"coders": "two"}})
    with pytest.raises(gold.ReportingError, match="still open: coder_1_again"):
        gold.both_locked(paths)
