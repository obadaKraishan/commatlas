"""Every hash column's description, followed to the letter, gives the hash CommAtlas stores.

Each hash is recomputed here by an implementation written from the description in
``fields.py`` alone (the text a user reads in fields.csv and on the card), on invented rows,
and compared with what the code stores. A description that leaves a step out fails here."""

from __future__ import annotations

import hashlib
import itertools
import json
import unicodedata

import pytest

from commatlas import codestore, fields, monthly, normalize, pack
from commatlas.codebook import DEFAULT_CODEBOOK, load
from commatlas.journals import Journal
from release_data import ROOT

ROWS = [
    ("An Invented Title: Its Subtitle", "ABSTRACT. We invent — a study; of “invented” things."),
    (
        "Ünïcödé \ufb01elds",
        "Summary: résumé of the \ufb01rst \uff37\uff2f\uff32\uff2b, with  spaces\tand\nbreaks.",
    ),
    ("", "Abstract abstract stays once."),
    ("A title with no abstract", None),
    ("  Spaces around  ", "Background: a heading word that is not dropped."),
]


def by_description(title, abstract):
    """fields.TEXT_KEY, step by step."""

    def normalize_(text):
        # NFKC, then lower case, then punctuation (category P) to a space, then white space
        # collapsed to one space and the ends trimmed
        text = unicodedata.normalize("NFKC", text).lower()
        text = "".join(" " if unicodedata.category(c).startswith("P") else c for c in text)
        return " ".join(text.split())

    a = normalize_(abstract or "")  # (1)
    words = a.split(" ")
    if words[0] in ("abstract", "summary"):  # (2)
        a = " ".join(words[1:])
    t = (title or "").strip()  # (3)
    text = f"Title: {t}\n\nAbstract: {a}" if t else f"Abstract: {a}"
    return hashlib.sha256(normalize_(text).encode("utf-8")).hexdigest()  # (4)


def test_the_text_key_description_gives_the_stored_key():
    phrases = ["NFKC", "lower case", "Unicode category P", "abstract or summary", "'Title: '"]
    phrases += ["two line breaks", "'Abstract: '", "UTF-8", fields.HEX]
    for phrase in phrases:
        assert phrase in fields.TEXT_KEY
    assert set(codestore.HEADINGS) == {"abstract", "summary"}
    for title, abstract in ROWS:
        assert by_description(title, abstract) == codestore.input_key(title, abstract)
    assert "The SHA-256" not in fields.TEXT_KEY[:4]  # it reads after "old_value and new_value:"
    retagged = dict(fields.CHANGE_KINDS)["retagged"]
    assert fields.TEXT_KEY in retagged


def test_the_abstract_hash_description_gives_the_stored_hash():
    for phrase in ("each word at its position", "single spaces", "ends trimmed", "UTF-8",
                   "no other normalization", fields.HEX):  # fmt: skip
        assert phrase in fields.ABSTRACT_HASH
    journal = Journal(**{f: "" for f in Journal.__dataclass_fields__})
    for title, abstract in ROWS:
        index: dict[str, list[int]] = {}
        for i, word in enumerate((abstract or "").split(" ")):
            index.setdefault(word, []).append(i)
        work = {"id": "https://openalex.org/W1", "title": title,
                "abstract_inverted_index": index if abstract else None}  # fmt: skip
        row = normalize.work_row(work, journal, "20261201T000000Z-test")
        if abstract is None:
            assert row["abstract_sha256"] is None
            continue
        # by the description: each word at its position, joined by single spaces, the ends
        # trimmed, UTF-8, nothing else
        placed = {p: w for w, ps in index.items() for p in ps}
        text = " ".join(placed[p] for p in sorted(placed)).strip()
        assert row["abstract_sha256"] == hashlib.sha256(text.encode("utf-8")).hexdigest()
        assert row["abstract"] == text  # the abstracts table's text, hashed as it is
        assert pack.sha256_text(row["abstract"]) == row["abstract_sha256"]


def test_the_title_hash_description_gives_the_changes_rows_values():
    assert "exactly as the works table's title holds it" in fields.TITLE_HASH
    for (old, _), (new, _) in itertools.pairwise(ROWS):
        row = monthly.text_change("1.1.0", "1.0.0", "W1", "title", old or None, new)
        assert row["old_value"] == (
            hashlib.sha256(old.encode("utf-8")).hexdigest() if old else None
        )
        assert row["new_value"] == hashlib.sha256(new.encode("utf-8")).hexdigest()


def test_the_codebook_and_prompt_hash_descriptions_give_the_frozen_hashes():
    from reliacode.coding import UNIT_PROMPT_VERSION

    from commatlas import tagging

    freeze = json.loads((ROOT / "data" / "gold" / "freeze_2026-11-25.json").read_text("utf-8"))

    def canonical(obj):
        # sorted keys, no spaces, non-ASCII kept, UTF-8
        text = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()

    book = load(DEFAULT_CODEBOOK)
    wrapped = {
        "codebook": book.model_dump(mode="json", exclude_defaults=True),
        "reliacode_codebook_hash": 1,
    }
    assert canonical(wrapped) == book.content_hash() == freeze["codebook"]["hash"]
    prompt = tagging.unit_prompt(book, [v.name for v in book.variables])
    payload = {
        "reliacode_prompt": UNIT_PROMPT_VERSION,
        "recipe": "per_unit",
        "system": prompt.system,
        "user": prompt.user_template,
        "retry": prompt.retry_template,
        "json_schema": prompt.json_schema,
        "rules": [[text, list(variables)] for text, variables in prompt.rules.items()],
    }
    assert canonical(payload) == prompt.hash == freeze["unit_prompt"]["hash"]
    for key in ("reliacode_prompt", "recipe", "system", "user", "retry", "json_schema", "rules"):
        assert f'"{key}"' in fields.PROMPT_HASH
    assert '"reliacode_codebook_hash": 1' in fields.CODEBOOK_HASH


@pytest.mark.parametrize("table,column", [("works", "abstract_sha256"),
                                          ("abstracts", "abstract_sha256"),
                                          ("works", "codebook_hash"),
                                          ("works", "unit_prompt_hash")])  # fmt: skip
def test_every_hash_column_says_what_it_hashes(table, column):
    meaning = next(f.meaning for f in fields.CATALOGUE[table] if f.name == column)
    assert "SHA-256" in meaning and "UTF-8" in meaning and "hexadecimal" in meaning
