"""The release pack: its tables, built from invented internal tables, and the release check.

Every work, title and abstract here is invented. The tag figures come from the tracked
results files (figures only)."""

from __future__ import annotations

import gzip
import json
import re
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from commatlas import access, card, fields, pack, pack_check
from commatlas.pack import source_commit as git_source_commit  # before the fake replaces it
from conftest import FAKE_COMMIT
from release_data import internal_work, journal, tag

# -- unit tests ---------------------------------------------------------------------------------


def test_untagged_reasons_are_every_reason_in_order():
    w = internal_work(
        "W1",
        type="editorial",
        journal_tag_scope="no",
        tag_language="fr",
        has_abstract=False,
        record_status="merged",
    )
    assert pack.untagged_reasons(w) == [
        c for c, _ in fields.UNTAGGED_REASONS if c != "tags_pending"
    ]
    assert pack.untagged_reasons(internal_work("W2")) == []


def test_an_untagged_work_has_every_tag_cell_empty_never_zero():
    row = pack.work_row(internal_work("W3", type="book-review"), None, set())
    assert row["tagged"] == 0 and row["untagged_reasons"] == ["type_not_article_or_review"]
    assert all(row[name] is None for name in fields.RELEASED_TAGS)
    assert row["tag_model"] is None and row["in_gold_set"] == 0
    assert "abstract" not in row and "journal_sjr_quartile" not in row


def test_a_tagged_work_has_flags_and_topics_in_zero_and_one():
    row = pack.work_row(internal_work("W1"), tag("W1"), {"W1"})
    assert row["tagged"] == 1 and row["untagged_reasons"] == [] and row["in_gold_set"] == 1
    assert row["method_survey"] == 1 and row["method_experiment"] == 0
    assert row["topic_political"] == 1 and row["topic_journalism"] == 1
    assert row["topic_health"] == 0
    assert row["openalex_topic"] == "An OpenAlex topic" and row["primary_topic"] == "political"
    assert row["harvest_date"] == date(2026, 11, 11) and row["is_oa"] == 0
    assert set(row) == set(fields.names("works"))


def test_tags_and_the_population_must_agree():
    with pytest.raises(pack.PackError, match="has no tags"):
        pack.work_row(internal_work("W1"), None, set())
    with pytest.raises(pack.PackError, match="outside"):
        pack.work_row(internal_work("W3", type="erratum"), tag("W3"), set())
    with pytest.raises(pack.PackError, match="missing code"):
        pack.work_row(internal_work("W1"), tag("W1", missing_variables=["empirical"]), set())
    with pytest.raises(pack.PackError, match="not present or absent"):
        pack.flag("maybe")


def test_a_work_that_lost_only_its_abstract_or_english_keeps_its_codes():
    kept = tag("W1", codes_kept_reasons=["no_abstract"], codes_from_version="1.0.0")
    gone = internal_work("W1", abstract=None)
    row = pack.work_row(gone, kept, set(), version="1.1.0")
    assert row["tagged"] == 1 and row["untagged_reasons"] == []
    assert row["codes_kept_reasons"] == ["no_abstract"] and row["codes_from_version"] == "1.0.0"
    assert row["primary_topic"] == "political"
    both = tag("W2", codes_kept_reasons=["not_english", "no_abstract"], codes_from_version="1.0.0")
    row = pack.work_row(internal_work("W2", abstract=None, tag_language="fr"), both, set())
    assert row["codes_kept_reasons"] == ["not_english", "no_abstract"]
    # the reasons must be the work's own, and only those two
    with pytest.raises(pack.PackError, match="reasons it does not have"):
        pack.work_row(internal_work("W1", tag_language="fr"), kept, set())
    other = tag("W3", codes_kept_reasons=["type_not_article_or_review"])
    with pytest.raises(pack.PackError, match="reasons it does not have"):
        pack.work_row(internal_work("W3", type="erratum"), other, set())
    with pytest.raises(pack.PackError, match="kept codes"):
        pack.work_row(internal_work("W1"), kept, set())
    # a merged, moved or deleted record has no codes
    for status in pack.NOT_CURRENT:
        with pytest.raises(pack.PackError, match="outside"):
            pack.work_row(internal_work("W4", record_status=status), tag("W4"), set())
    assert pack.untagged_reasons(internal_work("W4", record_status="not_checked")) == []


def test_codes_from_version_is_the_tag_rows_or_the_version_built():
    assert pack.work_row(internal_work("W1"), tag("W1"), set())["codes_from_version"] == "1.0.0"
    row = pack.work_row(
        internal_work("W1"), tag("W1", codes_from_version="1.0.0"), set(), version="1.1.0"
    )
    assert row["codes_from_version"] == "1.0.0"
    assert (
        pack.work_row(internal_work("W1"), tag("W1"), set(), version="1.1.0")["codes_from_version"]
        == "1.1.0"
    )
    assert (
        pack.work_row(internal_work("W2", type="erratum"), None, set())["codes_from_version"]
        is None
    )


def test_the_check_of_kept_codes():
    base = {name: None for name in ("codes_from_version",)}
    good = [
        {**pack.work_row(internal_work("W1"), tag("W1"), set(), version="1.1.0"), **base,
         "codes_from_version": "1.1.0"},
        pack.work_row(internal_work("W2", abstract=None),
                      tag("W2", codes_kept_reasons=["no_abstract"], codes_from_version="1.0.0"),
                      set(), version="1.1.0"),
        pack.work_row(internal_work("W3", type="erratum"), None, set()),
    ]  # fmt: skip

    def problems(rows, version="1.1.0"):
        measured = {}
        table = pa.Table.from_pylist(rows, schema=fields.schema("works"))
        return pack_check.kept_codes_problems(table, version, measured), measured

    out, measured = problems(good)
    assert out == [] and measured["codes_kept"] == 1
    later = [dict(good[0], codes_from_version="1.2.0"), *good[1:]]
    assert "later than this version" in problems(later)[0][0]
    same = [good[0], dict(good[1], codes_from_version="1.1.0"), good[2]]
    assert "earlier version" in problems(same)[0][0]
    empty = [dict(good[0], codes_from_version=None), *good[1:]]
    assert "filled exactly" in problems(empty)[0][0]
    merged = [dict(good[0], record_status="merged"), *good[1:]]
    assert "not its own reasons" in problems(merged)[0][0]
    wrong = [good[0], dict(good[1], codes_kept_reasons=["not_english"]), good[2]]
    assert "not its own reasons" in problems(wrong)[0][0]
    untagged = [*good[:2], dict(good[2], codes_kept_reasons=["no_abstract"])]
    assert "untagged work has codes_kept_reasons" in problems(untagged)[0][0]


def test_the_journal_reasons_carry_no_internal_number_and_cite_scimago():
    j = journal("Journal B", "0360-3989", "S2")
    assert pack.SCIMAGO_CITATION in pack.inclusion_reason(j)
    row = pack.journal_row(j)
    assert "sjr_rank" not in row and "sjr_quartile" not in row and "reason" not in row
    assert "7" not in json.dumps({k: v for k, v in row.items() if k != "inclusion_reason"})
    text = "speech science (maintainer decision, P15 D1, 2026-11-11)"
    assert pack.scope_reason(text) == "speech science (the maintainer's decision, 2026-11-11)"
    assert "1%" in pack.scope_reason("maintainer review 2026-11-11")
    with pytest.raises(pack.PackError):
        pack.scope_reason("left by P99")


def test_only_open_abstracts_ship_and_their_hash_is_checked():
    assert pack.abstract_row(internal_work("W2")) is None
    w = internal_work("W1", license_group="open", primary_license="cc-by")
    assert pack.abstract_row(w)["license"] == "cc-by"
    with pytest.raises(pack.PackError, match="abstract_sha256"):
        pack.abstract_row({**w, "abstract_sha256": "0" * 64})


def test_the_gold_rows_hold_released_tags_only_and_empty_where_coders_differ():
    cells = {("W2", "primary_topic"): "health", ("W2", "method_survey"): None}
    (row,) = pack.gold_rows(["W2"], cells)
    assert row["primary_topic"] == "health" and row["method_survey"] is None
    assert set(row) == set(fields.names("gold"))
    assert not set(row) & set(fields.NOT_RELEASED)


def test_the_flat_form_and_the_csv_round_trip(tmp_path: Path):
    assert access.flat(None) == "" and access.flat([]) == "" and access.flat(["a", "b"]) == "a; b"
    assert access.flat(date(2020, 1, 2)) == "2020-01-02" and access.flat(0) == "0"
    t = pa.table({"id": ["W1", "W2"], "n": pa.array([1, None], pa.int8())})
    pq.write_table(t, tmp_path / "t.parquet")
    access.write_csv(tmp_path / "t.parquet", tmp_path / "t.csv.gz", gz=True)
    assert access.csv_problems(tmp_path / "t.parquet", tmp_path / "t.csv.gz") == []
    with gzip.open(tmp_path / "t.csv.gz", "rt") as handle:
        assert handle.read() == "id,n\nW1,1\nW2,\n"
    (tmp_path / "bad.csv").write_text("id,n\nW1,1\nW2,0\n")
    assert access.csv_problems(tmp_path / "t.parquet", tmp_path / "bad.csv")
    assert access.excel_problems(2_000_000, 40_000) and not access.excel_problems(10, 10)


def test_sjr_values_in_cells_are_found():
    t = pa.table({"reason": ["in the category, Q2, rank 14 of 499", None], "title": ["Q1", "x"]})
    problems = pack_check.sjr_cell_problems("journals", t)
    assert any("reason" in p for p in problems) and not any("title" in p for p in problems)
    t2 = pa.table({"title": ["the SJR quartile Q3 of a journal"]})
    assert pack_check.sjr_cell_problems("works", t2)
    assert pack_check.sjr_cell_problems("x", pa.table({"sjr_rank": ["1"]}))


# -- end to end ---------------------------------------------------------------------------------


def _git(root: Path, *args: str) -> str:
    import subprocess

    done = subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", *args],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    return done.stdout.strip()


def test_a_build_runs_only_from_committed_code(tmp_path: Path):
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    with pytest.raises(pack.PackError, match="not a git checkout"):
        git_source_commit(repo)
    _git(repo, "init", "-q")
    for name, text in (("src/a.py", "x = 1\n"), ("pyproject.toml", "[p]\n"), ("uv.lock", "")):
        (repo / name).write_text(text)
    (repo / "notes.md").write_text("free to change\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "one")
    head = _git(repo, "rev-parse", "HEAD")
    assert git_source_commit(repo) == head
    (repo / "notes.md").write_text("changed, outside the code\n")
    assert git_source_commit(repo) == head
    for name in ("src/a.py", "pyproject.toml", "uv.lock"):
        before = (repo / name).read_text()
        (repo / name).write_text(before + "# changed\n")
        with pytest.raises(pack.PackError, match="differs from HEAD"):
            git_source_commit(repo)
        (repo / name).write_text(before)
    (repo / "src" / "b.py").write_text("y = 2\n")
    with pytest.raises(pack.PackError, match="does not track"):
        git_source_commit(repo)


def test_a_build_refuses_uncommitted_code_before_it_writes(mini, monkeypatch):
    paths, inputs = mini

    def dirty(root=None):
        raise pack.PackError("the tracked code differs from HEAD")

    monkeypatch.setattr(pack, "source_commit", dirty)
    with pytest.raises(pack.PackError, match="differs from HEAD"):
        pack.build(paths, inputs=inputs, log=lambda *_: None)
    assert not pack.release_dir(paths.data, pack.VERSION).exists()


def test_build_then_check_passes_and_the_workbook_becomes_a_sample(mini, capsys):
    paths, inputs = mini
    manifest = pack.build(paths, inputs=inputs, xlsx_limit=10**9, log=lambda *_: None)
    out = pack.release_dir(paths.data)
    assert manifest["xlsx"]["whole"] and (out / pack.START_HERE_XLSX).exists()
    works = pq.read_table(out / "works.parquet")
    ids = works.column("id").to_pylist()
    assert ids == ["W1", "W10", "W2", "W3", "W4", "W5", "W6", "W8", "W9"]
    assert works.column("tagged").to_pylist() == [1, 0, 1, 0, 0, 0, 0, 0, 0]
    assert pq.read_table(out / "abstracts.parquet").column("id").to_pylist() == ["W1", "W8"]
    assert manifest["facts"]["abstracts_left_out_for_sjr"] == 1
    assert not (out / "gold.parquet").exists()
    assert (pack.gold_dir(paths.data) / "gold.parquet").exists()
    assert manifest["files"][0]["path"] == pack.START_HERE_CSV
    assert manifest["commit"] == FAKE_COMMIT
    failures, measured = pack_check.check(out, inputs)
    assert failures == [], failures
    assert measured["tagged"] == 2
    card_text = (out / "README.md").read_text(encoding="utf-8")
    assert card_text.count("## Start here") == 1 and not card._PLACEHOLDER.search(card_text)

    # past the limit, the workbook is a sample named so, and the pack still passes
    manifest = pack.build(paths, inputs=inputs, xlsx_limit=1, log=lambda *_: None)
    assert not manifest["xlsx"]["whole"] and (out / pack.START_HERE_SAMPLE).exists()
    assert not (out / pack.START_HERE_XLSX).exists()
    assert pack_check.check(out, inputs)[0] == []


def test_every_version_after_the_first_names_its_commit(mini):
    paths, inputs = mini
    pack.build(paths, inputs=inputs, log=lambda *_: None)
    out = pack.release_dir(paths.data)
    path = out / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    no_commit = "the manifest names no commit the pack was built from"
    del manifest["commit"]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert no_commit not in pack_check.check(out, inputs)[0]  # 1.0.0's manifest has none
    manifest["version"] = "1.1.0"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert no_commit in pack_check.check(out, inputs)[0]


def test_the_check_finds_what_breaks_the_rules(mini):
    paths, inputs = mini
    pack.build(paths, inputs=inputs, log=lambda *_: None)
    out = pack.release_dir(paths.data)
    (out / "stray.txt").write_text("x")
    readme = out / "README.md"
    readme.write_text(readme.read_text() + "\n**DRAFT.** <b>final</b>\n")
    failures, _ = pack_check.check(out, inputs)
    text = "\n".join(failures)
    assert "stray.txt: in the folder but not in the manifest" in text
    assert "README.md: its size or SHA-256 differs" in text
    assert "DRAFT mark is still there" in text and "HTML tag" in text


def test_the_card_rules(mini):
    paths, inputs = mini
    manifest = pack.build(paths, inputs=inputs, log=lambda *_: None)
    out = pack.release_dir(paths.data)
    text = (out / "README.md").read_text(encoding="utf-8")
    files = [f["path"] for f in manifest["files"]]
    assert card.card_problems(text, manifest, files) == []
    link = card.front_matter(text)["license_link"]
    assert link == "https://huggingface.co/datasets/obadakr/commatlas/blob/main/LICENSES.md"
    relative = text.replace(f"license_link: {link}", "license_link: LICENSES.md")
    assert any("https address" in p for p in card.card_problems(relative, manifest, files))
    unlisted = [f for f in files if f != "LICENSES.md"]
    assert any("not in the pack" in p for p in card.card_problems(text, manifest, unlisted))
    bad = text.replace("path: works.parquet", "path: works.csv.gz")
    assert any("not Parquet" in p for p in card.card_problems(bad, manifest, files))
    assert any(
        "internal number" in p for p in card.card_problems(text + "\nSee P100.\n", manifest, files)
    )
    assert any("quartile" in p for p in card.card_problems(text + "\nIt is Q1.\n", manifest, files))
    with pytest.raises(KeyError):
        card.fill("{{nothing}}", {})


def test_the_card_and_licenses_follow_the_gold_switch(mini):
    paths, inputs = mini
    out = pack.release_dir(paths.data)

    pack.build(paths, inputs=inputs, log=lambda *_: None)
    text = (out / "README.md").read_text(encoding="utf-8")
    licenses = (out / "LICENSES.md").read_text(encoding="utf-8")
    assert "**The gold codes** are not part of this release." in text
    assert "gold.parquet" not in text and "gold.parquet" not in licenses
    assert "on request" not in text
    assert "`exclusions` and `reliability` are its other configurations" in text

    manifest = pack.build(paths, inputs=inputs, with_gold=True, log=lambda *_: None)
    text = (out / "README.md").read_text(encoding="utf-8")
    licenses = (out / "LICENSES.md").read_text(encoding="utf-8")
    files = [f["path"] for f in manifest["files"]]
    assert manifest["configs"][-1] == "gold" and "gold.parquet" in files
    assert card.card_problems(text, manifest, files) == []
    assert pack_check.check(out, inputs)[0] == []
    assert "**The gold table.**" in text and "on request" not in text
    assert "`reliability` and `gold` are its other configurations" in text
    assert "`reliability.parquet`, `gold.parquet` |" in text
    # each optional row sits inside its table: no blank line before it
    assert re.search(r"released or not \| \d+ \|\n\| \*\*gold\*\*: ", text)
    assert re.search(r"\| R, Python, Excel \|\n\| The gold set's agreed codes", text)
    assert re.search(
        r"\n\| `reliability.parquet`[^\n]*\|\n\| `gold.parquet`, `gold.csv.gz` \|", licenses
    )
    assert "| The reliability and gold tables, `fields.csv`" in text


def test_the_card_says_what_a_removal_reaches_and_that_abstracts_change(mini):
    paths, inputs = mini
    pack.build(paths, inputs=inputs, log=lambda *_: None)
    text = (pack.release_dir(paths.data) / "README.md").read_text(encoding="utf-8")
    corrections = " ".join(text.split("## Contact and corrections", 1)[1].split())
    assert (
        "For 30 days after publication, the record's files can still be corrected; after that, "
        "Zenodo changes them only in justified cases, such as copyright infringement or exposure "
        "of personal data, through its support." in corrections
    )
    assert "permanent" not in corrections
    assert "Hugging Face, to its copy on Kaggle and to every later version" in corrections
    abstracts = text.split("## Abstracts and the rebuild scripts", 1)[1].split("\n## ", 1)[0]
    assert 'can report some works as "changed"' in abstracts
    assert "The DOI is that of version 1.0.0's Zenodo record." in text


def test_the_card_names_both_routes_for_questions_and_calls_no_repository_private(mini):
    paths, inputs = mini
    pack.build(paths, inputs=inputs, log=lambda *_: None)
    text = (pack.release_dir(paths.data) / "README.md").read_text(encoding="utf-8")
    contact = " ".join(text.split("## Contact and corrections", 1)[1].split())
    assert contact.startswith(
        "Questions, corrections and removal requests go to the **Community** tab of this dataset "
        "on Hugging Face, or to the issues of the code repository, which is public: "
        "[github.com/obadaKraishan/commatlas/issues]"
        "(https://github.com/obadaKraishan/commatlas/issues)."
    )
    assert not re.search(r"(?i)(?:code )?repository is private|repository stays private", text)


def test_the_workbook_has_one_fixed_time_so_the_same_table_gives_the_same_bytes(mini, tmp_path):
    import zipfile

    paths, inputs = mini
    pack.build(paths, inputs=inputs, xlsx_limit=10**9, log=lambda *_: None)
    works = pack.release_dir(paths.data) / "works.parquet"
    rows = fields.rows(("works",))
    first, second = tmp_path / "a.xlsx", tmp_path / "b.xlsx"
    access.write_xlsx(works, first, ["Read me"], rows)
    access.write_xlsx(works, second, ["Read me"], rows, stamp=access.XLSX_STAMP)
    assert first.read_bytes() == second.read_bytes()
    with zipfile.ZipFile(first) as z:
        assert {i.date_time for i in z.infolist()} == {(2026, 11, 11, 0, 0, 0)}
        core = z.read("docProps/core.xml").decode()
        assert core.count("2026-11-11T00:00:00Z") == 2
        assert z.testzip() is None
    other = tmp_path / "c.xlsx"
    access.write_xlsx(works, other, ["Read me"], rows, stamp=access.datetime(2027, 1, 2))
    assert other.read_bytes() != first.read_bytes()
    assert access.xlsx_data_problems(first, works, None) == []


def test_the_final_card_carries_the_doi_and_no_draft_mark(mini, monkeypatch):
    from commatlas import citation

    paths, inputs = mini
    manifest = pack.build(paths, inputs=inputs, log=lambda *_: None)
    out = pack.release_dir(paths.data)
    text = (out / "README.md").read_text(encoding="utf-8")
    files = [f["path"] for f in manifest["files"]]
    assert not citation.doi_is_placeholder()
    assert citation.DOI.startswith("10.5281/zenodo.")
    assert citation.PUBLISHER == "Zenodo"
    assert "**DRAFT.**" not in text and citation.DOI_PLACEHOLDER not in text
    assert citation.doi_url() in text and "[Data set]. Zenodo. https://doi.org/" in text
    assert f"monthly updates are on Hugging Face: {citation.URL}." in text
    assert citation.CONCEPT_DOI.startswith("10.5281/zenodo.")
    assert citation.CONCEPT_DOI != citation.DOI
    flat = " ".join(text.split())
    assert (
        f"Cite the version you used. Version 1.0.0: https://doi.org/{citation.DOI}. "
        f"All versions: https://doi.org/{citation.CONCEPT_DOI}." in flat
    )
    assert flat.endswith(
        "The Zenodo record, which holds no abstracts, is corrected too during its first 30 days; "
        "after that, a request about copyright or personal data is passed to Zenodo's support, "
        "and the record otherwise stays as published."
    )
    assert "Earlier versions on Hugging Face keep what they held." in flat
    assert card.card_problems(text, manifest, files) == []
    no_versions = text.replace(citation.versions_line("1.0.0"), "")
    assert any("all versions" in p for p in card.card_problems(no_versions, manifest, files))
    drafted = text + "\n**DRAFT.**\n"
    assert any("DRAFT mark" in p for p in card.card_problems(drafted, manifest, files))

    monkeypatch.setattr(citation, "DOI", citation.DOI_PLACEHOLDER)
    placeholder = card.render(manifest, card.read_reliability(out))
    assert any("placeholder" in p for p in card.card_problems(placeholder, manifest, files))


def test_the_versions_line_appears_once_the_concept_doi_is_known(mini, monkeypatch):
    from commatlas import citation

    paths, inputs = mini
    manifest = pack.build(paths, inputs=inputs, log=lambda *_: None)
    out = pack.release_dir(paths.data)
    if citation.CONCEPT_DOI is None:
        assert citation.versions_line("1.0.0") == ""
    monkeypatch.setattr(citation, "CONCEPT_DOI", "10.5281/zenodo.1")
    text = card.render(manifest, card.read_reliability(out))
    line = (
        f"Cite the version you used. Version 1.0.0: {citation.doi_url()}. "
        "All versions: https://doi.org/10.5281/zenodo.1."
    )
    assert line in text
    files = [f["path"] for f in manifest["files"]]
    assert card.card_problems(text, manifest, files) == []
