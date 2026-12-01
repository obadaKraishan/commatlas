"""The Kaggle copy, prepared only: its folder, metadata and cover (no call to Kaggle)."""

from __future__ import annotations

import json
import re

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


def test_the_folder_holds_each_gzipped_csv_unpacked_as_kaggle_shows_it(mini):
    import gzip

    paths, inputs = mini
    manifest = pack.build(paths, inputs=inputs, log=lambda *_: None)
    pack_dir = pack.release_dir(paths.data)
    out = pack.kaggle_dir(paths.data)
    out.mkdir(parents=True, exist_ok=True)
    (out / "works.csv.gz").write_bytes(b"a link left by an earlier build")
    meta = kaggle_meta.build(pack_dir, out)
    gzipped = [f["path"] for f in manifest["files"] if f["path"].endswith(".csv.gz")]
    assert "works.csv.gz" in gzipped
    names = [r["path"] for r in meta["resources"]]
    for name in gzipped:
        plain = name.removesuffix(".gz")
        assert not (out / name).exists()
        assert plain in names and name not in names
        assert (out / plain).read_bytes() == gzip.decompress((pack_dir / name).read_bytes())
        assert not re.search(rf"(?<![\w.-]){re.escape(name)}", meta["description"])
    assert (out / "works.csv").read_bytes() == (out / "00_start_here_works.csv").read_bytes()
    described = {r["path"]: r["description"] for r in meta["resources"]}
    assert described["works.csv"].endswith("the same file as 00_start_here_works.csv")
    assert described["journals.csv"].startswith("journals (CSV): ")
    assert "Kaggle unpacks gzipped files" in meta["description"]
    assert "`works.csv`" in meta["description"]
    assert kaggle_meta.check(out, manifest, card.text_problems, pack_dir=pack_dir) == []
    assert kaggle_meta.check(out, manifest, card.text_problems) == []

    # a changed unpacked CSV, a gzipped name in the description and in the file list are found
    (out / "journals.csv").write_text("changed\n")
    bad = {
        **meta,
        "description": meta["description"] + "\nRead `works.csv.gz` with R.\n",
        "resources": [*meta["resources"][:-1], {"path": "works.csv.gz", "description": "x"}],
    }
    (out / kaggle_meta.METADATA_NAME).write_text(json.dumps(bad))
    text = "\n".join(kaggle_meta.check(out, manifest, card.text_problems, pack_dir=pack_dir))
    assert "journals.csv differs from the pack's journals.csv.gz, unpacked" in text
    assert "the description names works.csv.gz; Kaggle shows works.csv" in text
    assert "does not name the files as Kaggle shows them" in text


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


def test_after_the_first_version_works_csv_is_left_out_while_the_start_here_csv_is_whole(mini):
    paths, inputs = mini
    manifest = pack.build(paths, version="1.1.0", inputs=inputs, log=lambda *_: None)
    pack_dir = pack.release_dir(paths.data, "1.1.0")
    out = pack_dir.with_name("1.1.0-kaggle")
    out.mkdir()
    (out / "works.csv").write_text("left by an earlier version's build\n")
    assert kaggle_meta.start_here_is_whole(pack_dir)
    assert kaggle_meta.left_out(manifest, pack_dir) == ("README.md", "works.csv.gz")
    meta = kaggle_meta.build(pack_dir, out)
    names = [r["path"] for r in meta["resources"]]
    assert "works.csv" not in names and not (out / "works.csv").exists()
    assert names[0] == "00_start_here_works.csv" and "works.parquet" in names
    assert not re.search(r"(?<![\w.-])works\.csv", meta["description"])
    assert kaggle_meta.check(out, manifest, card.text_problems, pack_dir=pack_dir) == []
    # a works.csv put back, or named in the description, is found
    (out / "works.csv").write_text("x\n")
    bad = {**meta, "description": meta["description"] + "\nRead `works.csv` with R.\n"}
    (out / kaggle_meta.METADATA_NAME).write_text(json.dumps(bad))
    text = "\n".join(kaggle_meta.check(out, manifest, card.text_problems, pack_dir=pack_dir))
    assert "works.csv is not a file of the Kaggle copy" in text
    assert "the description names works.csv, which is left out" in text
    # version 1.0.0 keeps it, and so does a version whose start-here CSV is not the whole table
    assert kaggle_meta.left_out({**manifest, "version": "1.0.0"}, pack_dir) == ("README.md",)
    (pack_dir / "00_start_here_works.csv").unlink()
    (pack_dir / "00_start_here_works.csv").write_text("a part of the table\n")
    assert kaggle_meta.left_out(manifest, pack_dir) == ("README.md",)


def test_the_changes_table_has_its_words():
    assert kaggle_meta.file_description("changes.parquet").startswith("changes (Parquet): what")
    assert kaggle_meta.file_description("changes.csv").startswith("changes (CSV)")


def test_the_sources_name_the_versions_harvest():
    first = kaggle_meta.sources()
    assert "harvested through its API on 2026-11-11 (two journals on 2026-11-12, UTC).\n" in first
    monthly = kaggle_meta.sources(
        "2026-11-11 (two journals on 2026-11-12, UTC); the works dated 2024-12-01 to 2026-12-01 "
        "again on 2026-12-01 (UTC)"
    )
    assert "to 2026-12-01 again on 2026-12-01 (UTC).\n" in monthly
    assert "scimagojr.com" in monthly and kaggle_meta.UPDATE_FREQUENCY == "monthly"
