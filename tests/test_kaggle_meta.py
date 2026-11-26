"""The Kaggle copy, prepared only: its folder, metadata and cover (no call to Kaggle)."""

from __future__ import annotations

import json

from commatlas import card, cover, kaggle_meta, pack


def test_the_cover_is_560_by_280():
    data = cover.png(cover.draw())
    assert cover.png_size(data) == (560, 280)
    assert cover.png_size(b"not a png") is None


def test_the_titles_fit_kaggles_lengths():
    assert 6 <= len(kaggle_meta.TITLE) <= 50
    assert 20 <= len(kaggle_meta.SUBTITLE) <= 80


def test_the_folder_and_its_metadata(mini):
    paths, inputs = mini
    manifest = pack.build(paths, inputs=inputs, log=lambda *_: None)
    pack_dir = pack.release_dir(paths.data)
    out = pack.kaggle_dir(paths.data)
    meta = kaggle_meta.build(pack_dir, out)
    assert not (out / "README.md").exists()
    assert meta["resources"][0]["path"] == "00_start_here_works.csv"
    assert meta["licenses"] == [{"name": "other"}] and meta["isPrivate"] is True
    assert meta["description"].startswith("## Start here")
    assert "/kaggle/input/commatlas/" in meta["description"]
    assert "load_dataset" not in meta["description"]
    assert kaggle_meta.check(out, manifest, card.text_problems) == []
    # a stray file, a changed data file and a long title are all found
    (out / "notes.txt").write_text("x")
    (out / "fields.csv").unlink()
    (out / "fields.csv").write_text("changed\n")
    bad = {**meta, "title": "x" * 60}
    (out / kaggle_meta.METADATA_NAME).write_text(json.dumps(bad))
    text = "\n".join(kaggle_meta.check(out, manifest, card.text_problems))
    assert "notes.txt is not a file" in text
    assert "fields.csv differs" in text
    assert "the title has 60 characters" in text
    # building again removes the stray file and links the pack's files back
    kaggle_meta.build(pack_dir, out)
    assert kaggle_meta.check(out, manifest, card.text_problems) == []


def test_the_metadata_rules():
    meta = {
        "title": kaggle_meta.TITLE,
        "subtitle": kaggle_meta.SUBTITLE,
        "id": "someone/else",
        "licenses": [{"name": "CC-BY-4.0"}],
        "isPrivate": False,
        "description": "## Summary\n<div>x</div>\n",
        "resources": [{"path": "README.md", "description": ""}],
        "keywords": ["tabular", "tabular"],
        "userSpecifiedSources": "",
    }
    text = "\n".join(kaggle_meta.problems(meta))
    for words in (
        "the id is",
        "not other",
        "created private",
        "HTML tag",
        "headings are not",
        "does not open with Start here",
        "not the first file",
        "README.md is among the files",
        "has no description",
        "repeat one",
        "do not cite SCImago",
    ):
        assert words in text, words
