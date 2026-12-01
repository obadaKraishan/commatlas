"""The codes store's key (the normalized text key, since 2026-12-01) and the re-key from the
plain key. Invented texts only."""

from __future__ import annotations

import hashlib

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from commatlas import codestore, tagging
from commatlas.codestore import CodeStore, StoreError, input_key, plain_key
from commatlas.normalize import SCHEMA
from release_data import internal_work, tag

NAMES = ["primary_topic", "empirical", "primary_method", "method_survey"]
TITLE = "An invented title: on invented things"
TEXT = "We invent a study of invented journals, and report invented results."


def test_a_heading_word_at_the_start_keeps_the_key():
    key = input_key(TITLE, TEXT)
    assert input_key(TITLE, "Abstract " + TEXT) == key
    assert input_key(TITLE, "ABSTRACT: " + TEXT) == key
    assert input_key(TITLE, "Summary. " + TEXT) == key
    # the plain key, the rule until 2026-12-01, saw a change
    assert plain_key(TITLE, "Abstract " + TEXT) != plain_key(TITLE, TEXT)


def test_a_heading_word_elsewhere_is_kept():
    key = input_key(TITLE, TEXT)
    assert input_key(TITLE, TEXT + " Abstract") != key
    assert input_key(TITLE, "We invent an abstract study of invented journals.") != key
    # only one word, and only the abstract's: a title starting with one keeps it
    assert input_key("Abstract " + TITLE, TEXT) != key
    assert input_key(TITLE, "Abstract abstract " + TEXT) != key


def test_formatting_only_keeps_the_key_and_a_change_of_words_does_not():
    key = input_key(TITLE, TEXT)
    assert input_key(TITLE.upper(), TEXT.replace(", ", " ,  ")) == key
    assert input_key(" " + TITLE + ".", "\n" + TEXT.replace(".", "!")) == key
    assert input_key(TITLE, "\uff37e invent" + TEXT[len("We invent") :]) == key  # NFKC
    assert input_key(TITLE, TEXT.replace("invented results", "new results")) != key
    assert input_key(TITLE + " and more", TEXT) != key
    assert input_key(TITLE, TEXT.replace("invent a study", "a study invent")) != key


def test_the_key_text_follows_the_model_text():
    assert codestore.key_text(TITLE, "Abstract: " + TEXT) == (
        "title an invented title on invented things abstract we invent a study of invented "
        "journals and report invented results"
    )
    assert codestore.key_text(None, TEXT).startswith("abstract we invent")
    assert codestore.key_text("", None) == "abstract"
    want = hashlib.sha256(tagging.unit_text(TITLE, TEXT).encode("utf-8")).hexdigest()
    assert plain_key(TITLE, TEXT) == want


def _store(tmp_path, rows, *, seeded_with_plain=True):
    """A store of the plain-key era: parts whose input_key is the plain key, no plain_key."""
    works = tmp_path / "works.parquet"
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), works)
    folder = tmp_path / "codes"
    folder.mkdir()
    old = pa.schema([f for f in codestore.schema(NAMES) if f.name != "plain_key"])
    seed_rows = []
    for r in rows:
        key = plain_key(r["title"], r["abstract"]) if seeded_with_plain else "0" * 64
        seed_rows.append({**tag(r["id"]), "input_key": key, "added_utc": "2026-11-27T00:24:24Z"})
    pq.write_table(
        pa.Table.from_pylist([{k: x.get(k) for k in old.names} for x in seed_rows], schema=old),
        folder / codestore.SEED,
    )
    return CodeStore(folder, NAMES), works


def test_the_rekey_keeps_every_row_and_checks_the_plain_keys(tmp_path):
    rows = [internal_work("W1", abstract="Abstract " + TEXT), internal_work("W2")]
    store, works = _store(tmp_path, rows)
    later = tmp_path / "later.parquet"
    moved = [internal_work("W1", abstract=TEXT)]  # the heading word gone, nothing else
    pq.write_table(pa.Table.from_pylist(moved, schema=SCHEMA), later)
    old = pa.schema([f for f in codestore.schema(NAMES) if f.name != "plain_key"])
    part = store.folder / "part-monthly-20261126-claude-haiku-5-5-s01.parquet"
    again = {
        **tag("W1", run_id="monthly-20261126-claude-haiku-5-5-s01", primary_topic="health"),
        "input_key": plain_key(moved[0]["title"], moved[0]["abstract"]),
        "added_utc": "2026-11-27T03:00:00Z",
    }
    pq.write_table(pa.Table.from_pylist([{k: again.get(k) for k in old.names}], schema=old), part)

    def source(p):
        return works if p.name == codestore.SEED else later

    aside = tmp_path / "codes-plain"
    dry = codestore.rekey(store, source, aside=aside, dry_run=True)
    assert dry["written"] is False and not aside.exists()
    assert dry["rows_before"] == dry["rows_after"] == 3
    out = codestore.rekey(store, source, aside=aside)
    assert out["written"] is True and out["rows_before"] == out["rows_after"] == 3
    assert out["rows_repeating_an_earlier_part"] == 1  # W1's second answer, same normalized text
    assert out["works_and_keys"] == 2 and out["rows_whose_key_changed"] == 3
    assert sorted(p.name for p in aside.iterdir()) == sorted(p.name for p in store.parts())
    assert sum(pq.read_metadata(p).num_rows for p in store.parts()) == 3
    t = store.read()
    assert set(t["plain_key"].to_pylist()) == {
        plain_key(r["title"], r["abstract"]) for r in [*rows, *moved]
    }
    # the earliest part's codes are the ones used
    found = store.lookup({"W1": input_key(rows[0]["title"], TEXT)})
    assert found["W1"]["run_id"] == "population-v1-claude-haiku-5-5-s01"
    with pytest.raises(StoreError, match=r"exists already|re-keyed"):
        codestore.rekey(store, source, aside=tmp_path / "again")


def test_a_wrong_plain_key_stops_the_rekey_before_any_write(tmp_path):
    store, works = _store(tmp_path, [internal_work("W1")], seeded_with_plain=False)
    with pytest.raises(StoreError, match="not the plain key"):
        codestore.rekey(store, lambda p: works, aside=tmp_path / "codes-plain")
    assert not (tmp_path / "codes-plain").exists()
    assert not (tmp_path / "codes.rekey-tmp").exists()
    assert "plain_key" not in pq.read_schema(store.parts()[0]).names


def test_the_part_run_date():
    assert codestore.part_run_date(
        codestore.Path("part-monthly-20261126-claude-haiku-5-5-s01.parquet")
    ) == ("2026-11-26")
    assert codestore.part_run_date(codestore.Path(codestore.SEED)) is None
