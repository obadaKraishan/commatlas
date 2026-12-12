"""The release check: every rule a pack must pass before it can be uploaded.

``check`` returns the failures (empty when the pack passes) and the counts it measured:
- **the files:** every file is in the manifest with its size, SHA-256 and rows, and nothing
  else is in the folder; every table has its catalogued columns (``fields.py``);
- **the ids:** each id appears once in each table, and the ids agree with the internal
  tables: works with the not-excluded works, the tagged works with the population run's table,
  the abstracts with the open-license works that have one, the exclusions with
  ``data/exclusions.csv``, the journals with ``data/journals.csv``, the reliability rows with
  the release list;
- **the tags:** every released code count equals the population summary's, the topic columns
  equal the topic sets of the internal table, an untagged work has every tag cell empty, and a
  tagged one none; ``codes_from_version`` is filled exactly for a tagged work and is no later
  than the version; a tagged work is in the tagging population, or keeps codes of an earlier
  version for exactly its own reasons among ``fields.KEPT_REASONS`` (so no merged, moved or
  deleted record is tagged);
- **no SJR value:** no SJR column in any table, no quartile written out (Q1 to Q4) and no rank
  written out in any text the release writes (cells and files), and no "SJR" beside a quartile
  or a rank in the third-party texts (titles, abstracts, names); the one exception is the SJR
  table (from version 1.2.0 on), whose ``sjr_quartile`` holds the quartile and whose rows equal
  ``data/journals.csv``'s membership and quartile; no table, that one included, holds a rank or
  an SJR value, and its SCImago fields are CC BY-NC 4.0 and nothing else, in ``fields.csv``
  and in ``LICENSES.md``;
- **the abstracts:** only open licenses, each hash equal to its text's and to the works
  table's, and no abstract column elsewhere;
- **the tags not released** are columns of no table and no CSV or workbook;
- **every CSV equals its Parquet table,** row for row, and so does the workbook's data sheet;
- **the texts** (card, licenses, field list, codebook, scripts, manifest) hold no internal
  number, local path or raw HTML tag, and **the card passes** ``card.card_problems``;
- **a monthly version** (from the second on): the changes table is there exactly when there
  is a previous version; every changes row names a work of the works or exclusions table, its
  version and the previous one; a retagged work is tagged and every retagged or untagged row
  carries every old code; the works whose tags are pending are exactly the inputs' list; each
  record status is known, and ``merged_into`` is filled exactly for a merged record;
- **a version that carries another's data** (``carries``): every table, the start-here CSV and
  ``codebook.csv`` equal the carried version's files by SHA-256.

Messages name tables, files, columns and counts only: never an id, a title or an abstract.
"""

from __future__ import annotations

import csv
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import pyarrow.compute as pc
import pyarrow.parquet as pq

from commatlas import access, card, fields
from commatlas.agreement import TOPIC_VARIABLES, topic_set
from commatlas.pack import (
    INTERNAL_NUMBER,
    SCIMAGO_CITATION,
    SJR_EDITION,
    SJR_IN_TEXT,
    START_HERE_CSV,
    Inputs,
    has_sjr,
    read_gold_ids,
    sha256_file,
    sha256_text,
    untagged_reasons,
    writes_out_sjr,
)

OPEN_LICENSES = ("cc-by", "cc-by-sa", "public-domain", "cc0")
SJR_COLUMN = re.compile(r"(?i)sjr|quartile|(?:^|_)rank(?:$|_)")
#: A column that would hold a rank or an SJR value: refused in every table, the SJR table too.
RANK_OR_VALUE_COLUMN = re.compile(r"(?i)(?:^|_)rank(?:$|_|ed)|sjr_?(?:value|score|indicator)")
#: The license row of the SJR table in LICENSES.md.
SJR_LICENSE_ROW = "| `sjr.parquet`, `sjr.csv.gz` | **CC BY-NC 4.0** as a whole"
QUARTILE = re.compile(r"\bQ[1-4]\b")
RANK = re.compile(r"(?i)\brank(?:ed)?\s*(?:#|no\.?\s*)?\d+")
#: Columns of third-party text: checked for "SJR" beside a quartile or rank only.
THIRD_PARTY = {"title", "abstract", "source_name", "authors", "author_names", "name", "publisher"}
TEXT_FILES = (".md", ".csv", ".json", ".py")
MAX_LISTED = 10


def _ids(path: Path, column: str = "id") -> list[str]:
    return pq.read_table(path, columns=[column]).column(column).to_pylist()


def _once(name: str, ids: list[Any], fail: list[str]) -> None:
    dup = sum(n - 1 for n in Counter(ids).values() if n > 1)
    if dup:
        fail.append(f"{name}: {dup:,} repeated ids")


def _cells(table: Any, columns: Iterable[str]) -> Iterable[tuple[str, str]]:
    for column in columns:
        for v in table.column(column).to_pylist():
            if v is None:
                continue
            for s in v if isinstance(v, list) else [v]:
                if isinstance(s, str):
                    yield column, s


def sjr_cell_problems(table_name: str, table: Any) -> list[str]:
    """Quartiles or ranks written out in a table's cells (the SCImago citation aside). In the
    SJR table only ``sjr_quartile`` may hold a quartile, and its SCImago columns are allowed;
    no table, that one included, has a rank or an SJR value."""
    out = []
    sjr = table_name == card.SJR
    names = [
        f.name
        for f in table.schema
        if str(f.type) in ("string", "list<item: string>", "list<element: string>")
    ]
    ours = [n for n in names if n not in THIRD_PARTY]
    theirs = [n for n in names if n in THIRD_PARTY]
    hits: Counter[str] = Counter()
    for column, s in _cells(table, ours):
        s = s.replace(SCIMAGO_CITATION, "")
        quartile = QUARTILE.search(s) and not (sjr and column == "sjr_quartile")
        if quartile or RANK.search(s) or card.SJR_VALUE.search(s):
            hits[column] += 1
    for column, s in _cells(table, theirs):
        if SJR_IN_TEXT.search(s):
            hits[column] += 1
    for column, n in sorted(hits.items()):
        out.append(f"{table_name}.{column}: {n:,} cells write out an SJR quartile or rank")
    for f in table.schema:
        if RANK_OR_VALUE_COLUMN.search(f.name):
            out.append(f"{table_name}: a rank or SJR value column, {f.name}")
        elif SJR_COLUMN.search(f.name) and not (sjr and f.name in fields.names(card.SJR)):
            out.append(f"{table_name}: an SJR column, {f.name}")
    return out


def sjr_table_problems(journals_csv: Path, table: Any, journals: Any) -> list[str]:
    """The SJR table against ``data/journals.csv`` and the released journals table: one row per
    journal, in order, with the same identifiers, its membership and quartile, the edition;
    a quartile only for a member, and only Q1 to Q4."""
    with Path(journals_csv).open(newline="", encoding="utf-8") as handle:
        internal = list(csv.DictReader(handle))
    rows, released = table.to_pylist(), journals.to_pylist()
    if len(rows) != len(internal) or len(rows) != len(released):
        return [f"sjr: {len(rows):,} rows; the journals table has {len(released):,}"]
    out: Counter[str] = Counter()
    for mine, theirs, rel in zip(rows, internal, released, strict=True):
        for k in ("name", "journal_key", "openalex_source_id", "issn_l"):
            if mine[k] != rel[k]:
                out[f"sjr: its {k} differs from the journals table's"] += 1
        member = 1 if theirs.get("sjr_edition") else 0
        if mine["in_sjr_communication"] != member:
            out["sjr: in_sjr_communication differs from data/journals.csv"] += 1
        if mine["sjr_quartile"] != (theirs.get("sjr_quartile") or None):
            out["sjr: sjr_quartile differs from data/journals.csv"] += 1
        if mine["sjr_quartile"] is not None and (
            not member or mine["sjr_quartile"] not in fields.SJR_QUARTILES
        ):
            out["sjr: a quartile outside Q1 to Q4, or for a journal not in the category"] += 1
        if mine["sjr_edition"] != SJR_EDITION:
            out[f"sjr: an edition other than {SJR_EDITION}"] += 1
    return [f"{k} ({n:,} rows)" for k, n in sorted(out.items())]


def sjr_license_problems(pack_dir: Path) -> list[str]:
    """The SJR table's SCImago fields are CC BY-NC 4.0 and its identifiers CC0 1.0, in the
    catalogue and in the pack's ``fields.csv``; ``LICENSES.md`` gives the table CC BY-NC 4.0."""
    out = []
    want = {
        f.name: fields.CC_BY_NC if f.name in fields.SJR_FIELDS else fields.CC0
        for f in fields.CATALOGUE[card.SJR]
    }
    if {f.name: f.license for f in fields.CATALOGUE[card.SJR]} != want:
        out.append("sjr: the catalogue gives its columns another license")
    with (pack_dir / "fields.csv").open(newline="", encoding="utf-8") as handle:
        shipped = {r["column"]: r["license"] for r in csv.DictReader(handle) if r["table"] == "sjr"}
    if shipped != want:
        out.append("fields.csv: the sjr rows give another license than CC BY-NC 4.0 (and CC0 ids)")
    licenses = (pack_dir / "LICENSES.md").read_text(encoding="utf-8")
    rows = [line for line in licenses.splitlines() if "`sjr." in line and line.startswith("|")]
    if len(rows) != 1 or not rows[0].startswith(SJR_LICENSE_ROW):
        out.append("LICENSES.md: the sjr table's row is not one row under CC BY-NC 4.0")
    return out


def carried_problems(pack_dir: Path, manifest: Mapping[str, Any]) -> list[str]:
    """A version that carries another's data: every table, the start-here CSV and
    ``codebook.csv`` equal the carried version's (its pack beside this one) by SHA-256."""
    carried = pack_dir.parent / manifest["carries"]
    path = carried / "manifest.json"
    if not path.exists():
        return [f"the carried version's pack ({manifest['carries']}) is not beside this one"]
    theirs = json.loads(path.read_text(encoding="utf-8"))
    mine = {f["path"]: f["sha256"] for f in manifest["files"]}
    old = {f["path"]: f["sha256"] for f in theirs["files"]}
    names = [f"{c}.{x}" for c in theirs["configs"] for x in ("parquet", "csv.gz")]
    names += [START_HERE_CSV, "codebook.csv"]
    out = [
        f"{n}: differs from version {manifest['carries']}'s"
        for n in names
        if mine.get(n) != old.get(n)
    ]
    if theirs["configs"] != [c for c in manifest["configs"] if c != card.SJR]:
        out.append(f"the configurations differ from version {manifest['carries']}'s but for sjr")
    if theirs.get("previous_version") != manifest.get("previous_version"):
        out.append(f"the previous version differs from version {manifest['carries']}'s")
    return out


def journal_value_problems(journals_csv: Path, table: Any) -> list[str]:
    """Each released journal row against its own quartile and rank in data/journals.csv: no
    cell of the row holds its quartile, or its rank after the word rank or as a whole cell."""
    with Path(journals_csv).open(newline="", encoding="utf-8") as handle:
        internal = list(csv.DictReader(handle))
    rows = table.to_pylist()
    if len(rows) != len(internal):
        return [f"journals: {len(rows):,} rows, data/journals.csv has {len(internal):,}"]
    hits = 0
    for mine, theirs in zip(rows, internal, strict=True):
        if mine["name"] != theirs["name"]:
            return ["journals: the rows are not data/journals.csv's, in order"]
        q, r = theirs.get("sjr_quartile", ""), theirs.get("sjr_rank", "")
        for v in mine.values():
            values = v if isinstance(v, list) else [v]
            for s in (str(x).replace(SCIMAGO_CITATION, "") for x in values if x is not None):
                if (q and re.search(rf"\b{q}\b", s)) or (
                    r and (s == r or re.search(rf"(?i)\brank\D{{0,3}}{r}\b", s))
                ):
                    hits += 1
    return [f"journals: {hits:,} cells hold their journal's own quartile or rank"] if hits else []


def text_file_problems(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    if path.name == "README.md":
        return []  # card_problems checks it, with the same rules
    if path.suffix == ".csv" or path.suffix == ".json":
        text = text.replace(SCIMAGO_CITATION, "")
    if path.name == "fields.csv":
        # the one text where a quartile is written out: sjr_quartile's allowed values
        cell = f'"{fields.SJR_QUARTILES_ALLOWED}"'
        text = text.replace(cell, "", 1)
    return card.text_problems(path.name, text)


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(x) for x in text.split("."))


def kept_codes_problems(works: Any, version: str, measured: dict[str, Any]) -> list[str]:
    """The rules of ``codes_from_version`` and ``codes_kept_reasons``: the version is filled
    exactly for a tagged work, and is this one or an earlier one; a work whose codes are kept
    has exactly the reasons of ``fields.KEPT_REASONS`` that its own fields give, and codes of an
    earlier version; every other tagged work is in the tagging population (so no merged, moved
    or deleted record is tagged)."""
    out: list[str] = []
    columns = ["tagged", "codes_from_version", "codes_kept_reasons", "type",
               "journal_tag_scope", "tag_language", "has_abstract", "record_status"]  # fmt: skip
    allowed = set(fields.KEPT_REASONS)
    kept = 0
    for r in works.select(columns).to_pylist():
        since, reasons = r["codes_from_version"], r["codes_kept_reasons"] or []
        if (r["tagged"] == 1) != (since is not None):
            out.append("works: codes_from_version is not filled exactly for the tagged works")
            break
        if since is not None and _version(since) > _version(version):
            out.append("works: a codes_from_version later than this version")
            break
        if reasons and r["tagged"] != 1:
            out.append("works: an untagged work has codes_kept_reasons")
            break
        if r["tagged"] != 1:
            continue
        own = untagged_reasons(r)
        if own != reasons:
            out.append("works: a tagged work's codes_kept_reasons are not its own reasons")
            break
        if reasons:
            kept += 1
            if not set(reasons) <= allowed:
                out.append("works: codes kept for a reason other than " + ", ".join(allowed))
                break
            if _version(since) >= _version(version):
                out.append("works: kept codes that do not come from an earlier version")
                break
    measured["codes_kept"] = kept
    return out


def check(pack_dir: Path, inputs: Inputs) -> tuple[list[str], dict[str, Any]]:
    pack_dir = Path(pack_dir)
    fail: list[str] = []
    measured: dict[str, Any] = {}
    manifest_path = pack_dir / "manifest.json"
    if not manifest_path.exists():
        return [f"{manifest_path} is missing; build the pack first"], measured
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    configs = list(manifest["configs"])
    # every version after 1.0.0 (whose published manifest has none) names its commit
    if manifest.get("version") != "1.0.0" and not re.fullmatch(
        r"[0-9a-f]{40}", str(manifest.get("commit") or "")
    ):
        fail.append("the manifest names no commit the pack was built from")

    # -- the files
    listed = {f["path"]: f for f in manifest["files"]}
    present = sorted(p.name for p in pack_dir.iterdir() if p.is_file())
    for name in present:
        if name != "manifest.json" and name not in listed:
            fail.append(f"{name}: in the folder but not in the manifest")
    for name, f in listed.items():
        path = pack_dir / name
        if not path.exists():
            fail.append(f"{name}: in the manifest but missing")
            continue
        if path.stat().st_size != f["bytes"] or sha256_file(path) != f["sha256"]:
            fail.append(f"{name}: its size or SHA-256 differs from the manifest's")
        if name.endswith(".parquet") and pq.read_metadata(path).num_rows != f["rows"]:
            fail.append(f"{name}: its rows differ from the manifest's")
    if any(p.is_dir() for p in pack_dir.iterdir()):
        fail.append("the pack holds a folder; every file sits at its root")
    tables: dict[str, Any] = {}
    for name in configs:
        path = pack_dir / f"{name}.parquet"
        if not path.exists():
            fail.append(f"{name}.parquet is missing")
            continue
        if not pq.read_schema(path).equals(fields.schema(name), check_metadata=False):
            fail.append(f"{name}.parquet: its columns are not the catalogue's")
        tables[name] = pq.read_table(path)
    if "gold" not in configs and (pack_dir / "gold.parquet").exists():
        fail.append("gold.parquet is in the pack, but the gold table is switched off")
    if set(configs) - {"gold", card.CHANGES, card.SJR} != set(card.CONFIGS):
        fail.append(f"the configurations are {configs}")
    if (card.SJR in configs) != has_sjr(manifest["version"]):
        fail.append("the SJR table must be there exactly from version 1.2.0 on")
    if (card.CHANGES in configs) != (manifest.get("previous_version") is not None):
        fail.append("the changes table must be there exactly when there is a previous version")
    if fail and not tables:
        return fail, measured

    works = tables["works"]
    # -- the ids, against the internal tables
    for name, column in (
        ("works", "id"),
        ("abstracts", "id"),
        ("exclusions", "id"),
        ("gold", "id"),
        ("reliability", "tag"),
    ):
        if name in tables:
            _once(name, tables[name].column(column).to_pylist(), fail)
    keys = [k for k in tables["journals"].column("journal_key").to_pylist() if k]
    _once("journals.journal_key", keys, fail)
    internal = pq.read_table(
        inputs.works,
        columns=["id", "excluded", "license_group", "has_abstract", "abstract", "title"],
    )
    kept = internal.filter(pc.invert(pc.fill_null(internal["excluded"], False)))
    excluded = set(internal.filter(pc.fill_null(internal["excluded"], False))["id"].to_pylist())
    work_ids = works.column("id").to_pylist()
    if set(work_ids) != set(kept["id"].to_pylist()) or len(work_ids) != kept.num_rows:
        fail.append("works: its ids are not the internal table's not-excluded works")
    with Path(inputs.exclusions).open(newline="", encoding="utf-8") as handle:
        listed_out = {r["work_id"] for r in csv.DictReader(handle)}
    released_out = set(tables["exclusions"].column("id").to_pylist())
    if not (released_out == listed_out == excluded):
        fail.append("exclusions: its ids differ from data/exclusions.csv or the excluded works")
    if released_out & set(work_ids):
        fail.append("an excluded work is in the works table")
    tag_table = pq.read_table(inputs.tags)
    tagged = works.filter(pc.equal(works["tagged"], 1))
    if set(tagged.column("id").to_pylist()) != set(tag_table.column("id").to_pylist()):
        fail.append("works: the tagged works are not the population run's works")
    open_works = kept.filter(
        pc.and_(pc.equal(kept["license_group"], "open"), pc.fill_null(kept["has_abstract"], False))
    ).select(["id", "abstract", "title"])
    left_out = {w["id"] for w in open_works.to_pylist() if writes_out_sjr(w)}
    open_ids = set(open_works["id"].to_pylist()) - left_out
    abstracts = tables["abstracts"]
    if set(abstracts.column("id").to_pylist()) != open_ids:
        fail.append(
            "abstracts: its ids are not the open-license works with an abstract (less those "
            "whose text writes out an SJR quartile or rank)"
        )
    if len(left_out) != manifest["facts"].get("abstracts_left_out_for_sjr"):
        fail.append("abstracts: the count left out for an SJR value differs from the manifest's")
    measured["abstracts_left_out_for_sjr"] = len(left_out)
    del internal, kept, open_works
    release_list = json.loads(Path(inputs.release_tags).read_text(encoding="utf-8"))
    if tables["reliability"].column("tag").to_pylist() != [t["tag"] for t in release_list["tags"]]:
        fail.append("reliability: its tags are not the release list's")
    if "gold" in tables and set(tables["gold"].column("id").to_pylist()) != read_gold_ids(
        inputs.gold_ids
    ):
        fail.append("gold: its ids are not the compared gold works")
    gold_marked = set(works.filter(pc.equal(works["in_gold_set"], 1))["id"].to_pylist())
    if gold_marked != read_gold_ids(inputs.gold_ids):
        fail.append("works: in_gold_set is not the compared gold works")

    # -- the tags
    summary = json.loads(Path(inputs.summary).read_text(encoding="utf-8"))
    for name in (*fields.MAIN, *fields.RELEASED_FLAGS):
        got = Counter(tagged.column(name).to_pylist())
        want = summary["codes"][name]
        if name in fields.RELEASED_FLAGS:
            want = {1: want.get("present", 0), 0: want.get("absent", 0)}
        if {k: v for k, v in got.items() if v} != {k: v for k, v in want.items() if v}:
            fail.append(f"works.{name}: its code counts differ from the population summary")
    topics: Counter[str] = Counter()
    for r in tag_table.select(list(TOPIC_VARIABLES)).to_pylist():
        topics.update(topic_set({v: r[v] or "" for v in TOPIC_VARIABLES}))
    for t in fields.RELEASED_TOPICS:
        n = int(pc.sum(tagged[f"topic_{t}"]).as_py() or 0)
        if n != topics[t]:
            fail.append(
                f"works.topic_{t}: {n:,} present, the internal topic sets give {topics[t]:,}"
            )
    tag_cells = [
        *fields.RELEASED_TAGS,
        "tag_model",
        "tag_model_license",
        "tag_provenance",
        "codebook_hash",
        "unit_prompt_hash",
        "tag_run_id",
        "tagged_utc",
    ]
    untagged = works.filter(pc.equal(works["tagged"], 0))
    for name in tag_cells:
        if untagged.column(name).null_count != untagged.num_rows:
            fail.append(f"works.{name}: an untagged work has a value")
        if tagged.column(name).null_count:
            fail.append(f"works.{name}: a tagged work has no value")
    reasons = works.column("untagged_reasons").to_pylist()
    marks = works.column("tagged").to_pylist()
    if any((m == 1) == bool(r) for m, r in zip(marks, reasons, strict=True)):
        fail.append("works: tagged and untagged_reasons disagree")
    fail += kept_codes_problems(works, manifest["version"], measured)
    measured["works"] = works.num_rows
    measured["tagged"] = tagged.num_rows
    measured["topics_present"] = {t: topics[t] for t in fields.RELEASED_TOPICS}

    # -- a monthly version: pending tags, record status, the changes table
    pending = {
        i
        for i, r in zip(works.column("id").to_pylist(), reasons, strict=True)
        if "tags_pending" in (r or [])
    }
    if pending != inputs.pending_ids():
        fail.append("works: the works whose tags are pending are not the inputs' list")
    measured["tags_pending"] = len(pending)
    statuses = {code for code, _ in fields.RECORD_STATUSES}
    status = works.column("record_status").to_pylist()
    if set(status) - statuses:
        fail.append("works: a record_status that is not known")
    merged_into = works.column("merged_into").to_pylist()
    if any((s == "merged") != (m is not None) for s, m in zip(status, merged_into, strict=True)):
        fail.append("works: merged_into must be filled exactly for a merged record")
    measured["record_status"] = dict(Counter(status))
    if card.CHANGES in tables:
        changes = tables[card.CHANGES]
        known = set(work_ids) | released_out
        if set(changes.column("id").to_pylist()) - known:
            fail.append("changes: a row names a work that is in neither works nor exclusions")
        if set(changes.column("version").to_pylist()) - {
            manifest.get("carries") or manifest["version"]
        }:
            fail.append("changes: a row of another version")
        if set(changes.column("previous_version").to_pylist()) - {manifest["previous_version"]}:
            fail.append("changes: a row compared with another version")
        kinds = changes.column("kind").to_pylist()
        old = [f"old_{t}" for t in fields.RELEASED_TAGS]
        for i, k in enumerate(kinds):
            if k in ("retagged", "untagged"):
                if any(changes[c][i].as_py() is None for c in old):
                    fail.append(f"changes: a {k} row lacks an old code")
                    break
            elif any(changes[c][i].as_py() is not None for c in old):
                fail.append(f"changes: a {k} row carries old codes")
                break
        retagged = {
            i
            for i, k in zip(changes.column("id").to_pylist(), kinds, strict=True)
            if k == "retagged"
        }
        if not retagged <= set(tagged.column("id").to_pylist()):
            fail.append("changes: a retagged work is not tagged")
        measured["changes"] = dict(Counter(kinds))

    # -- no SJR value
    for name, table in tables.items():
        fail += sjr_cell_problems(name, table)
    fail += journal_value_problems(inputs.journals, tables["journals"])
    if card.SJR in tables:
        fail += sjr_table_problems(inputs.journals, tables[card.SJR], tables["journals"])
        fail += sjr_license_problems(pack_dir)
    if manifest.get("carries"):
        fail += carried_problems(pack_dir, manifest)

    # -- the abstracts
    lic = set(abstracts.column("license").to_pylist())
    if not lic <= set(OPEN_LICENSES):
        fail.append(f"abstracts: a license that is not open: {sorted(lic - set(OPEN_LICENSES))}")
    released_hash = dict(
        zip(
            works.column("id").to_pylist(), works.column("abstract_sha256").to_pylist(), strict=True
        )
    )
    bad = 0
    for i, text, sha in zip(
        abstracts.column("id").to_pylist(),
        abstracts.column("abstract").to_pylist(),
        abstracts.column("abstract_sha256").to_pylist(),
        strict=True,
    ):
        if sha256_text(text) != sha or released_hash.get(i) != sha:
            bad += 1
    if bad:
        fail.append(f"abstracts: {bad:,} texts do not match their abstract_sha256")
    groups = dict(
        zip(works.column("id").to_pylist(), works.column("license_group").to_pylist(), strict=True)
    )
    if any(groups.get(i) != "open" for i in abstracts.column("id").to_pylist()):
        fail.append("abstracts: a work that is not open has an abstract")
    for name, table in tables.items():
        if name != "abstracts" and "abstract" in table.schema.names:
            fail.append(f"{name}: has an abstract column")
    measured["abstracts"] = abstracts.num_rows

    # -- the tags not released
    for name, table in tables.items():
        left = sorted(set(table.schema.names) & set(fields.NOT_RELEASED))
        if left:
            fail.append(f"{name}: holds tags not released: {left}")
    rel = {r["tag"]: r for r in tables["reliability"].to_pylist()}
    for t in fields.NOT_RELEASED:
        if t not in rel or rel[t]["released"] != 0:
            fail.append(f"reliability: {t} is not marked not released")
    with (pack_dir / "fields.csv").open(newline="", encoding="utf-8") as handle:
        catalogued = {r["column"] for r in csv.DictReader(handle)}
    with (pack_dir / "codebook.csv").open(newline="", encoding="utf-8") as handle:
        coded = {r["column"] for r in csv.DictReader(handle)}
    if (catalogued | coded) & set(fields.NOT_RELEASED):
        fail.append("fields.csv or codebook.csv lists a tag not released")
    if coded != set(fields.RELEASED_TAGS):
        fail.append("codebook.csv does not list exactly the 30 released tags")

    # -- the CSV files and the workbook
    for name in configs:
        fail += access.csv_problems(pack_dir / f"{name}.parquet", pack_dir / f"{name}.csv.gz")
    fail += access.csv_problems(pack_dir / "works.parquet", pack_dir / START_HERE_CSV)
    longest = rows = 0
    for i, row in enumerate(access.read_csv(pack_dir / START_HERE_CSV)):
        rows = i
        longest = max(longest, max((len(c) for c in row), default=0))
    fail += access.excel_problems(rows, longest)
    measured["start_here"] = {"rows": rows, "longest_cell": longest}
    xlsx = manifest["xlsx"]
    indices = None if xlsx["whole"] else access.sample_indices(works.num_rows, seed=xlsx["seed"])
    fail += access.xlsx_data_problems(pack_dir / xlsx["file"], pack_dir / "works.parquet", indices)
    from openpyxl import load_workbook

    wb = load_workbook(pack_dir / xlsx["file"], read_only=True)
    if wb.sheetnames != ["Read me", "works", "Fields"]:
        fail.append(f"{xlsx['file']}: its sheets are {wb.sheetnames}")
    if not xlsx["whole"]:
        first = [c for (c,) in wb["Read me"].iter_rows(values_only=True, max_col=1) if c]
        if "sample" not in xlsx["file"] or not any("SAMPLE" in str(c) for c in first):
            fail.append(
                f"{xlsx['file']}: a sample that its name or Read me sheet does not call one"
            )

    # -- the texts and the card
    for path in sorted(pack_dir.iterdir()):
        if path.suffix in TEXT_FILES and path.name != START_HERE_CSV:
            fail += text_file_problems(path)
    readme = pack_dir / "README.md"
    if readme.exists():
        fail += card.card_problems(readme.read_text(encoding="utf-8"), manifest, list(listed))
    else:
        fail.append("README.md (the card) is missing")
    if INTERNAL_NUMBER.search(json.dumps(manifest)):
        fail.append("manifest.json: holds an internal number")
    return fail, measured


def short(failures: list[str]) -> list[str]:
    return failures[:MAX_LISTED] + (
        [f"… and {len(failures) - MAX_LISTED} more"] if len(failures) > MAX_LISTED else []
    )


def summary_lines(manifest: Mapping[str, Any]) -> list[str]:
    out = [f"CommAtlas {manifest['version']}: configurations {', '.join(manifest['configs'])}"]
    for f in manifest["files"]:
        rows = "" if f["rows"] is None else f"{f['rows']:>9,} rows"
        out.append(f"  {f['bytes'] / 1e6:>9.1f} MB {rows:>14}  {f['path']}")
    return out
