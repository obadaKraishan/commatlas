"""The release pack of a CommAtlas version: its tables, built from the internal ones.

Version 1.0.0 is the frozen tags of tag version v1 on the harvest of 2026-11-11 (two journals
on 2026-11-12). The tables (``fields.py`` holds every column):
- **works** (the default): one row per work of the included journals since 2000, every type,
  the excluded works left out. The OpenAlex fields, and for each tagged work the 30 released
  tags and how they were made. **For an untagged work every tag cell is empty, never 0.**
- **abstracts:** the abstract of every work whose ``license_group`` is ``open``, with what its
  license asks for (id, DOI, title, authors, journal, year, landing page, license).
- **journals:** ``data/journals.csv`` without the SJR quartile, rank and edition, and without
  the ``reason`` text that repeats them; an ``inclusion_reason`` written from ``origin``.
- **exclusions:** the excluded work ids, with their rule and reason.
- **reliability:** one row per tag scored on the gold set, released or not, with the
  repeatability figures beside it.
- **gold** (built, and off unless the maintainer switches it on): the 294 compared gold works
  with the agreed codes of the released tags only; no coder, no cell label, no weight.
- **sjr** (from version 1.2.0 on): one row per row of the journals table, with SCImago's two
  fields under CC BY-NC 4.0 by its permission: whether the journal is in the SJR 2025
  "Communication" category, and its quartile there. No rank and no SJR value.

A version may carry an earlier version's data unchanged (``Inputs.carries``): its tables are
built again from that version's inputs and must equal its files byte for byte.

Each table is written as Parquet and as a gzipped CSV. Nothing here calls the network.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from commatlas import fields
from commatlas.agreement import ABSENT, PRESENT, TOPIC_VARIABLES, topic_set
from commatlas.config import Paths
from commatlas.journals import Journal, load_journals

VERSION = "1.0.0"
TAG_VERSION = "v1"
HARVEST = "2026-11-11 (two journals on 2026-11-12, UTC)"
SJR_EDITION = "2025"
SCIMAGO_CITATION = (
    "SCImago, (n.d.). SJR - SCImago Journal & Country Rank [Portal]. Retrieved November 11, "
    "2026, from https://www.scimagojr.com"
)
#: The first version with the SJR table.
SJR_FROM = "1.2.0"
TAG_TYPES = ("article", "review")
OPEN = "open"
PARQUET_COMPRESSION = "snappy"
START_HERE_CSV = "00_start_here_works.csv"
START_HERE_XLSX = "00_start_here_works.xlsx"
START_HERE_SAMPLE = "00_start_here_works_sample_1000.xlsx"
#: An SJR quartile or rank written out beside SJR or SCImago, in either order: the test for
#: third-party text (titles, abstracts). An open abstract that holds one is left out.
_QR = r"(?:\bQ[1-4]\b|\brank(?:ed)?\s*(?:#|no\.?\s*)?\d+)"
SJR_IN_TEXT = re.compile(
    rf"(?is)\b(?:SJR|SCImago)\b.{{0,40}}?{_QR}|{_QR}.{{0,40}}?\b(?:SJR|SCImago)\b"
)
#: Internal decision or prompt numbers, which no release file may hold.
INTERNAL_NUMBER = re.compile(r"\b(?:[PR]\d{1,3}(?: D\d+)?|D\d{1,2}|S[1-6][a-e]?)\b")


class PackError(ValueError):
    """The internal tables do not give a consistent release."""


#: The tracked code a release is built by: a build refuses to run when it differs from HEAD.
CODE_PATHS = ("src", "pyproject.toml", "uv.lock")


def repo_root() -> Path:
    """The checkout this module runs from."""
    return Path(__file__).resolve().parents[2]


def source_commit(root: Path | None = None) -> str:
    """The commit a build runs from, which its manifest records. Refused unless the tracked
    code equals that commit's: no change to ``src``, ``pyproject.toml`` or ``uv.lock`` against
    HEAD (``git diff --quiet HEAD -- src pyproject.toml uv.lock``), and no file in ``src`` that
    git does not track."""
    import subprocess

    where = Path(root) if root is not None else repo_root()

    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", "-C", str(where), *args], capture_output=True, text=True, check=False
        )

    head = git("rev-parse", "--verify", "HEAD")
    if head.returncode != 0:
        raise PackError(f"{where} is not a git checkout with a commit: a release is built from one")
    diff = git("diff", "--quiet", "HEAD", "--", *CODE_PATHS)
    if diff.returncode == 1:
        raise PackError(
            "the tracked code differs from HEAD (git diff HEAD -- src pyproject.toml uv.lock): "
            "commit it, or build from a clean checkout"
        )
    if diff.returncode != 0:
        raise PackError(f"git diff failed: {diff.stderr.strip()}")
    extra = git("ls-files", "--others", "--exclude-standard", "--", "src")
    if extra.returncode != 0 or extra.stdout.strip():
        raise PackError("src holds files git does not track: commit them, or remove them")
    return head.stdout.strip()


def release_dir(root: Path, version: str = VERSION) -> Path:
    return root / "release" / version


def gold_dir(root: Path, version: str = VERSION) -> Path:
    return root / "release" / f"{version}-gold"


def kaggle_dir(root: Path, version: str = VERSION) -> Path:
    return root / "release" / f"{version}-kaggle"


# -- works ----------------------------------------------------------------------------------------


def harvest_date(run_id: str | None) -> date | None:
    """'20261111T123206Z-harvest' -> 2026-11-11."""
    m = re.match(r"^(\d{4})(\d{2})(\d{2})T", run_id or "")
    return date(int(m[1]), int(m[2]), int(m[3])) if m else None


def untagged_reasons(w: Mapping[str, Any]) -> list[str]:
    """Every reason a work is outside the tagging population, in ``fields.UNTAGGED_REASONS``'s
    order. Empty for a work of the population."""
    out = []
    if w.get("type") not in TAG_TYPES:
        out.append("type_not_article_or_review")
    if w.get("journal_tag_scope") != "yes":
        out.append("journal_out_of_tagging_scope")
    if w.get("tag_language") != "en":
        out.append("not_english")
    if not w.get("has_abstract"):
        out.append("no_abstract")
    if w.get("record_status") in NOT_CURRENT:
        out.append("record_not_current")
    return out


#: The record statuses that take a work out of the tagging population (the maintainer,
#: 2026-12-01): merged into another record, moved to another source, or deleted. A record not
#: looked up yet (not_checked) stays in it.
NOT_CURRENT = ("merged", "moved", "deleted")


def flag(code: str | None) -> int | None:
    if code is None:
        return None
    if code == PRESENT:
        return 1
    if code == ABSENT:
        return 0
    raise PackError(f"a flag's code is {code!r}, not present or absent")


def _bit(value: Any) -> int | None:
    return None if value is None else int(bool(value))


RENAMED = {
    "openalex_topic_id": "primary_topic_id",
    "openalex_topic": "primary_topic",
    "openalex_subfield_id": "primary_subfield_id",
    "openalex_subfield": "primary_subfield",
    "openalex_field_id": "primary_field_id",
    "openalex_field": "primary_field",
}
#: The internal works columns the release reads (never the abstract or the SJR quartile).
WORKS_COLUMNS = [
    "id",
    "doi",
    "title",
    "publication_date",
    "publication_year",
    "type",
    "language",
    "tag_language",
    "language_source",
    "source_id",
    "source_name",
    "source_issn_l",
    "journal_key",
    "journal_issn_l",
    "journal_origin",
    "journal_tag_scope",
    "author_count",
    "author_ids",
    "author_names",
    "institution_countries",
    *RENAMED.values(),
    "cited_by_count",
    "is_oa",
    "oa_status",
    "best_oa_license",
    "primary_license",
    "license_group",
    "landing_page_url",
    "has_abstract",
    "abstract_sha256",
    "updated_date",
    "harvest_run_id",
    "excluded",
]
#: Columns of the internal works table from the monthly updates on; a first version's table
#: has neither, and every record is current.
OPTIONAL_WORKS_COLUMNS = ["record_status", "merged_into"]
TAG_COLUMNS = [
    "id",
    "run_id",
    "model",
    "model_returned",
    "model_license",
    "provenance",
    "codebook_hash",
    "prompt_hash",
    "answered_utc",
    *TOPIC_VARIABLES,
    "empirical",
    "primary_method",
    *fields.RELEASED_FLAGS,
    "missing_variables",
]
#: Columns of a monthly version's codes table: the version that first released the codes, and
#: for codes kept outside the tagging population, why the work left it.
OPTIONAL_TAG_COLUMNS = ["codes_from_version", "codes_kept_reasons"]


def work_row(
    w: Mapping[str, Any],
    tag: Mapping[str, Any] | None,
    gold_ids: set[str],
    pending: bool = False,
    version: str = VERSION,
) -> dict[str, Any]:
    """One release row of the works table, from an internal works row and its tags (or None).

    A work is tagged exactly when it is in the tagging population, unless its tags are
    ``pending`` (a monthly update's cap was reached before it was tagged), or its codes are
    kept: it was tagged before and left the population only for the reasons of
    ``fields.KEPT_REASONS``, which its tag row names (``codes_kept_reasons``). A tag row for
    another work outside it, or a population work without one that is not pending, is an error.
    ``codes_from_version`` is the tag row's, else ``version`` (the first version's codes)."""
    reasons = untagged_reasons(w)
    kept = list(tag.get("codes_kept_reasons") or []) if tag is not None else []
    if tag is None and not reasons:
        if not pending:
            raise PackError("a work of the tagging population has no tags")
        reasons = ["tags_pending"]
    elif pending:
        raise PackError("a work marked pending is tagged, or outside the tagging population")
    if tag is not None and reasons:
        if not kept:
            raise PackError("a work outside the tagging population has tags")
        if kept != reasons or not set(kept) <= set(fields.KEPT_REASONS):
            raise PackError("a work's codes are kept for reasons it does not have")
        reasons = []
    elif kept:
        raise PackError("a work of the tagging population has kept codes")
    row: dict[str, Any] = {}
    for f in fields.CATALOGUE["works"]:
        name = f.name
        if name in RENAMED:
            row[name] = w.get(RENAMED[name])
        elif name in ("is_oa", "has_abstract"):
            row[name] = _bit(w.get(name))
        elif name == "harvest_date":
            row[name] = harvest_date(w.get("harvest_run_id"))
        elif name == "record_status":
            row[name] = w.get(name) or "current"
        elif name == "merged_into":
            row[name] = w.get(name)
        elif name in w and name not in fields.RELEASED_TAGS:
            row[name] = w[name]
    row["tagged"] = 0 if tag is None else 1
    row["untagged_reasons"] = reasons
    row["codes_kept_reasons"] = kept
    row["codes_from_version"] = None if tag is None else (tag.get("codes_from_version") or version)
    if tag is not None and row["codes_from_version"] is None:
        raise PackError("a tagged work has no version its codes come from")
    row["in_gold_set"] = int(w["id"] in gold_ids)
    if tag is None:
        for name in fields.RELEASED_TAGS:
            row[name] = None
        for name in (
            "tag_model",
            "tag_model_license",
            "tag_provenance",
            "codebook_hash",
            "unit_prompt_hash",
            "tag_run_id",
            "tagged_utc",
        ):
            row[name] = None
        return row
    if tag.get("missing_variables"):
        raise PackError("a tagged work has a missing code")
    if tag.get("model_returned") != tag.get("model"):
        raise PackError("a work's answer came from another model than the one asked")
    row.update(release_codes(tag))
    row["tag_model"] = tag["model"]
    row["tag_model_license"] = tag["model_license"]
    row["tag_provenance"] = tag["provenance"]
    row["codebook_hash"] = tag["codebook_hash"]
    row["unit_prompt_hash"] = tag["prompt_hash"]
    row["tag_run_id"] = tag["run_id"]
    row["tagged_utc"] = tag["answered_utc"]
    return row


def release_codes(tag: Mapping[str, Any]) -> dict[str, Any]:
    """The 30 released tags of one row of codes, as the works table holds them: the three
    variables as codes, the flags and topics as 1 or 0."""
    row: dict[str, Any] = {name: tag[name] for name in fields.MAIN}
    for name in fields.RELEASED_FLAGS:
        row[name] = flag(tag[name])
    found = topic_set({v: tag[v] or "" for v in TOPIC_VARIABLES})
    for t in fields.RELEASED_TOPICS:
        row[f"topic_{t}"] = int(t in found)
    return row


def read_gold_ids(path: Path) -> set[str]:
    """The compared gold ids: one id a line; comment lines start with #."""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return {s.strip() for s in lines if s.strip() and not s.startswith("#")}


def build_works(
    works_path: Path,
    tags_path: Path,
    gold_ids: set[str],
    pending: Iterable[str] = (),
    version: str = VERSION,
) -> pa.Table:
    """The works table, sorted by id: every not-excluded work, its tags if it is tagged, and
    the reason ``tags_pending`` for a population work in ``pending``."""
    names = pq.read_schema(tags_path).names
    columns = TAG_COLUMNS + [c for c in OPTIONAL_TAG_COLUMNS if c in names]
    tags = {r["id"]: r for r in pq.read_table(tags_path, columns=columns).to_pylist()}
    waiting = set(pending)
    seen: set[str] = set()
    rows = []
    f = pq.ParquetFile(works_path)
    columns = WORKS_COLUMNS + [c for c in OPTIONAL_WORKS_COLUMNS if c in f.schema_arrow.names]
    for batch in f.iter_batches(batch_size=50_000, columns=columns):
        for w in batch.to_pylist():
            if w.get("excluded"):
                if w["id"] in tags:
                    raise PackError("an excluded work has tags")
                continue
            if w["id"] in seen:
                raise PackError("a work id appears twice in the works table")
            seen.add(w["id"])
            rows.append(work_row(w, tags.get(w["id"]), gold_ids, w["id"] in waiting, version))
    missing = set(tags) - seen
    if missing:
        raise PackError(f"{len(missing):,} tagged works are not in the works table")
    if not waiting <= seen:
        raise PackError("a work marked pending is not in the works table")
    if not gold_ids <= seen:
        raise PackError("a gold work is not in the works table")
    rows.sort(key=lambda r: r["id"])
    return pa.Table.from_pylist(rows, schema=fields.schema("works"))


# -- abstracts ------------------------------------------------------------------------------------

ABSTRACT_COLUMNS = [
    "id",
    "doi",
    "title",
    "author_names",
    "source_name",
    "publication_year",
    "landing_page_url",
    "primary_license",
    "license_group",
    "abstract",
    "abstract_sha256",
    "excluded",
]


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def shippable(w: Mapping[str, Any]) -> bool:
    """A work whose abstract may ship: not excluded, its license open, an abstract."""
    return not w.get("excluded") and w.get("license_group") == OPEN and bool(w.get("abstract"))


def writes_out_sjr(w: Mapping[str, Any]) -> bool:
    """The work's abstract or title writes out an SJR quartile or rank (``SJR_IN_TEXT``)."""
    return any(SJR_IN_TEXT.search(w.get(k) or "") for k in ("abstract", "title"))


def abstract_row(w: Mapping[str, Any]) -> dict[str, Any] | None:
    """The abstracts row of a work whose license is open and that has an abstract, else None.
    Its hash is checked against the work's ``abstract_sha256``. An abstract whose text (or
    title) writes out an SJR quartile or rank is left out: the release carries no SJR value,
    third-party text included, and ``rebuild_abstracts.py`` rebuilds it."""
    if not shippable(w) or writes_out_sjr(w):
        return None
    if sha256_text(w["abstract"]) != w.get("abstract_sha256"):
        raise PackError("an abstract does not match its abstract_sha256")
    return {
        "id": w["id"],
        "doi": w.get("doi"),
        "title": w.get("title"),
        "authors": list(w.get("author_names") or []),
        "source_name": w.get("source_name"),
        "publication_year": w.get("publication_year"),
        "landing_page_url": w.get("landing_page_url"),
        "license": w.get("primary_license"),
        "abstract": w["abstract"],
        "abstract_sha256": w["abstract_sha256"],
    }


def build_abstracts(works_path: Path) -> tuple[pa.Table, int]:
    """The abstracts table, and how many open abstracts were left out for an SJR value."""
    rows = []
    withheld = 0
    f = pq.ParquetFile(works_path)
    for batch in f.iter_batches(batch_size=50_000, columns=ABSTRACT_COLUMNS):
        for w in batch.to_pylist():
            r = abstract_row(w)
            if r is not None:
                rows.append(r)
            elif shippable(w):
                withheld += 1
    rows.sort(key=lambda r: r["id"])
    return pa.Table.from_pylist(rows, schema=fields.schema("abstracts")), withheld


# -- journals -------------------------------------------------------------------------------------

_DECISION = re.compile(r"\(maintainer decision, P\d+ D\d+, (\d{4}-\d{2}-\d{2})\)")
LOW_SHARE_REVIEW = "maintainer review 2026-11-11"


def scope_reason(text: str) -> str:
    """A journal's ``tag_scope_reason`` without internal decision numbers."""
    if text == LOW_SHARE_REVIEW:
        return (
            "the maintainer's review of in-scope journals with under 1% of their works in "
            "OpenAlex's Communication subfield (2026-11-11)"
        )
    out = _DECISION.sub(r"(the maintainer's decision, \1)", text)
    if INTERNAL_NUMBER.search(out):
        raise PackError("a tag_scope_reason still holds an internal number")
    return out


def inclusion_reason(j: Journal) -> str:
    """Why a journal is on the list, from its origin and include, citing SCImago for SJR."""
    included = j.include == "yes"
    if j.origin == "seed":
        return (
            f"published by {j.association}: one of the 22 journals of ICA, NCA and AEJMC, the "
            "list's seeds"
        )
    if j.origin == "aejmc_division":
        if included:
            return "the journal of an AEJMC division or interest group, found in OpenAlex"
        return (
            "the journal of an AEJMC division or interest group with no ISSN or OpenAlex source "
            "that could be found; not included"
        )
    if j.origin == "former_title":
        return (
            "a former title of a seed journal, included so that the seed's run is complete "
            "from 2000"
        )
    if j.origin == "sjr":
        base = f"in the SJR {SJR_EDITION} Communication category ({SCIMAGO_CITATION})"
        if included:
            return base
        return base + "; no OpenAlex source could be matched to it, so it is not included"
    if j.origin == "topic_share":
        return (
            "proposed by a rule on OpenAlex topic shares that was replaced by the SJR rule; "
            "not included"
        )
    raise PackError(f"unknown origin {j.origin!r}")


def journal_row(j: Journal) -> dict[str, Any]:
    return {
        "name": j.name,
        "journal_key": j.key or None,
        "issn_l": j.issn_l or None,
        "issns": list(j.issns),
        "openalex_source_id": j.openalex_source_id or None,
        "publisher": j.publisher or None,
        "association": j.association or None,
        "origin": j.origin,
        "include": j.include,
        "tag_scope": j.tag_scope or None,
        "tag_scope_reason": scope_reason(j.tag_scope_reason) if j.tag_scope_reason else None,
        "harvest_by": j.harvest_by or None,
        "inclusion_reason": inclusion_reason(j),
    }


def build_journals(journals_path: Path) -> pa.Table:
    rows = [journal_row(j) for j in load_journals(journals_path)]
    return pa.Table.from_pylist(rows, schema=fields.schema("journals"))


# -- exclusions -----------------------------------------------------------------------------------


def version_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in str(version).split("."))


def has_sjr(version: str) -> bool:
    """Whether a version carries the SJR table (every version from ``SJR_FROM`` on)."""
    return version_tuple(version) >= version_tuple(SJR_FROM)


def sjr_row(j: Journal) -> dict[str, Any]:
    if j.sjr_edition not in ("", SJR_EDITION):
        raise PackError(
            f"a journal's SJR edition is {j.sjr_edition}: SCImago's permission covers the "
            f"{SJR_EDITION} edition only"
        )
    if j.sjr_quartile and not j.sjr_edition:
        raise PackError("a journal has a quartile but no SJR edition")
    return {
        "name": j.name,
        "journal_key": j.key or None,
        "openalex_source_id": j.openalex_source_id or None,
        "issn_l": j.issn_l or None,
        "in_sjr_communication": 1 if j.sjr_edition else 0,
        "sjr_quartile": j.sjr_quartile or None,
        "sjr_edition": SJR_EDITION,
    }


def build_sjr(journals_path: Path) -> pa.Table:
    """The SJR table: one row per row of the journals table, in its order, with SCImago's two
    fields (membership and quartile) and the edition; never the rank or the SJR value."""
    rows = [sjr_row(j) for j in load_journals(journals_path)]
    return pa.Table.from_pylist(rows, schema=fields.schema("sjr"))


def build_exclusions(exclusions_path: Path) -> pa.Table:
    with Path(exclusions_path).open(newline="", encoding="utf-8") as handle:
        rows = [
            {"id": r["work_id"], "rule": r["rule"], "reason": r["reason"]}
            for r in csv.DictReader(handle)
        ]
    if len({r["id"] for r in rows}) != len(rows):
        raise PackError("a work id appears twice in the exclusions")
    rows.sort(key=lambda r: r["id"])
    return pa.Table.from_pylist(rows, schema=fields.schema("exclusions"))


# -- reliability ----------------------------------------------------------------------------------


def _round(value: Any, digits: int) -> float | None:
    return None if value is None else round(float(value), digits)


def reliability_rows(
    release_tags: Mapping[str, Any], repeatability: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """One row per tag of the release list (``results/release_tags_v1.json``), with its
    repeatability (``results/population_v1_repeatability.json``). Rounded for reading: alpha
    and kappa to 4 places, percentages to 2."""
    again = {t["tag"]: t for t in repeatability["tags"]}
    out = []
    for t in release_tags["tags"]:
        r = again.get(t["tag"])
        if r is None:
            raise PackError(f"{t['tag']} has no repeatability figures")
        present = t.get("present_gold_model") or [None, None]
        out.append(
            {
                "tag": t["tag"],
                "kind": t["kind"],
                "released": int(bool(t["released"])),
                "works": t["works"],
                "percent_agreement": _round(t["percent"], 2),
                "alpha": _round(t["alpha"], 4),
                "alpha_low": _round(t["alpha_low"], 4),
                "alpha_high": _round(t["alpha_high"], 4),
                "kappa": _round(t["kappa"], 4),
                "present_gold": present[0],
                "present_model": present[1],
                "verdict": t["verdict_by_the_plan"],
                "reason": t["reason"],
                "repeat_percent_same": _round(r["percent"], 2),
                "repeat_alpha": _round(r["alpha"], 4),
                "repeat_alpha_low": _round(r["alpha_low"], 4),
                "repeat_alpha_high": _round(r["alpha_high"], 4),
            }
        )
    released = {r["tag"] for r in out if r["released"]}
    if released != set(fields.RELEASED_TAGS):
        raise PackError("the release list's tags differ from the 30 tags of version 1")
    return out


def build_reliability(release_tags_path: Path, repeatability_path: Path) -> pa.Table:
    rows = reliability_rows(
        json.loads(Path(release_tags_path).read_text(encoding="utf-8")),
        json.loads(Path(repeatability_path).read_text(encoding="utf-8")),
    )
    return pa.Table.from_pylist(rows, schema=fields.schema("reliability"))


# -- gold -----------------------------------------------------------------------------------------


def _long(path: Path) -> dict[tuple[str, str], str | None]:
    with Path(path).open(newline="", encoding="utf-8") as handle:
        return {(r["unit"], r["variable"]): (r["value"] or None) for r in csv.DictReader(handle)}


def gold_rows(ids: Iterable[str], cells: Mapping[tuple[str, str], str | None]) -> list[dict]:
    """The gold table: each compared work with the agreed codes of the released tags only.
    A cell on which the two coders differ is empty."""
    out = []
    for w in sorted(ids):
        row: dict[str, Any] = {"id": w}
        for name in fields.MAIN:
            row[name] = cells.get((w, name))
        for name in (*fields.RELEASED_FLAGS, *fields.TOPIC_COLUMNS):
            row[name] = flag(cells.get((w, name)))
        out.append(row)
    return out


def build_gold(ids: set[str], agreed: Sequence[Path]) -> pa.Table:
    cells: dict[tuple[str, str], str | None] = {}
    for path in agreed:
        cells.update(_long(path))
    if {w for w, _ in cells} != ids:
        raise PackError("the agreed cells' works differ from the compared gold works")
    return pa.Table.from_pylist(gold_rows(ids, cells), schema=fields.schema("gold"))


# -- changes --------------------------------------------------------------------------------------


def build_changes(path: Path, version: str, previous: str | None) -> pa.Table:
    """The changes table of a monthly version (made by ``monthly``), checked against the
    catalogue: its columns, one version and one previous version, known kinds, sorted rows."""
    if previous is None:
        raise PackError("a changes table needs the version it was compared with")
    table = pq.read_table(path)
    if not table.schema.equals(fields.schema("changes"), check_metadata=False):
        raise PackError("the changes table's columns are not the catalogue's")
    if set(table.column("version").to_pylist()) - {version}:
        raise PackError(f"a changes row belongs to another version than {version}")
    if set(table.column("previous_version").to_pylist()) - {previous}:
        raise PackError(f"a changes row was compared with another version than {previous}")
    kinds = {code for code, _ in fields.CHANGE_KINDS}
    if set(table.column("kind").to_pylist()) - kinds:
        raise PackError("the changes table holds an unknown kind")
    order = sorted(
        range(table.num_rows),
        key=lambda i: (
            table["id"][i].as_py(),
            table["kind"][i].as_py(),
            table["detail"][i].as_py() or "",
        ),
    )
    return table.take(pa.array(order, type=pa.int64()))


# -- writing --------------------------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def write_parquet(table: pa.Table, path: Path) -> None:
    pq.write_table(table, path, compression=PARQUET_COMPRESSION)


def counts(table: pa.Table, column: str) -> dict[str, int]:
    """Value counts of a column, None as "" (empty)."""
    c = Counter("" if v is None else str(v) for v in table.column(column).to_pylist())
    return dict(sorted(c.items(), key=lambda kv: (-kv[1], kv[0])))


def works_facts(works: pa.Table) -> dict[str, Any]:
    reasons = Counter(r for rs in works.column("untagged_reasons").to_pylist() for r in rs)
    tagged = works.filter(pc.equal(works["tagged"], 1))
    kept = [rs for rs in tagged.column("codes_kept_reasons").to_pylist() if rs]
    kept_by = Counter(r for rs in kept for r in rs)
    return {
        "works": works.num_rows,
        "tagged": tagged.num_rows,
        "untagged": works.num_rows - tagged.num_rows,
        "untagged_by_reason": {code: reasons.get(code, 0) for code, _ in fields.UNTAGGED_REASONS},
        "codes_kept": len(kept),
        "codes_kept_by_reason": {code: kept_by.get(code, 0) for code in fields.KEPT_REASONS},
        "codes_from_version": counts(tagged, "codes_from_version"),
        "by_type": counts(works, "type"),
        "by_origin": counts(works, "journal_origin"),
        "in_gold_set": int(pc.sum(works["in_gold_set"]).as_py()),
        "with_abstract": int(pc.sum(works["has_abstract"]).as_py()),
        "license_group": counts(works, "license_group"),
        "tag_codes": {name: counts(tagged, name) for name in fields.RELEASED_TAGS},
    }


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# -- the build ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Inputs:
    """The internal files a release is built from."""

    works: Path
    tags: Path
    journals: Path
    exclusions: Path
    release_tags: Path
    repeatability: Path
    summary: Path
    gold_ids: Path
    gold_agreed: tuple[Path, ...]
    codebook: Path
    scripts: tuple[Path, ...]
    #: From the second version on (a monthly update): the changes table, the ids whose tags
    #: are pending, the version compared with, the harvest's description and the update's
    #: counts for the card (``monthly.update_record``).
    changes: Path | None = None
    pending: Path | None = None
    previous_version: str | None = None
    harvest: str | None = None
    update: Path | None = None
    #: A version whose data this one carries unchanged (its tables built again from the same
    #: inputs, byte-equal to its files): for a minor release that adds a table, not data.
    carries: str | None = None

    def to_json(self) -> dict[str, Any]:
        """The inputs as a JSON object (paths as strings): the file beside a monthly pack."""
        out: dict[str, Any] = {}
        for k, v in self.__dict__.items():
            if isinstance(v, tuple):
                out[k] = [str(x) for x in v]
            elif isinstance(v, Path):
                out[k] = str(v)
            else:
                out[k] = v
        return out

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> Inputs:
        values: dict[str, Any] = {}
        for k, v in data.items():
            if k in ("gold_agreed", "scripts"):
                values[k] = tuple(Path(x) for x in v)
            elif k in ("previous_version", "harvest", "carries") or v is None:
                values[k] = v
            else:
                values[k] = Path(v)
        return cls(**values)

    def pending_ids(self) -> set[str]:
        if self.pending is None:
            return set()
        lines = Path(self.pending).read_text(encoding="utf-8").splitlines()
        return {s.strip() for s in lines if s.strip() and not s.startswith("#")}

    @classmethod
    def default(cls, paths: Paths, root: Path = Path(".")) -> Inputs:
        gold = paths.interim / "gold"
        return cls(
            works=paths.interim / "works.parquet",
            tags=paths.interim / "tags" / "population-v1" / "population_v1_tags.parquet",
            journals=paths.journals,
            exclusions=paths.exclusions,
            release_tags=paths.results / "release_tags_v1.json",
            repeatability=paths.results / "population_v1_repeatability.json",
            summary=paths.results / "population_v1_summary.json",
            gold_ids=gold / "gold_v2_compared_ids.txt",
            gold_agreed=(
                gold / "gold_v2_agreed.csv",
                gold / "gold_v2_agreed_topics.csv",
                gold / "gold_v2_agreed_method_existing_data.csv",
            ),
            codebook=root / "codebooks" / "commatlas_v0.yaml",
            scripts=(
                root / "scripts" / "rebuild_abstracts.py",
                root / "scripts" / "rebuild_sjr.py",
            ),
        )

    def tracked(self) -> dict[str, Path]:
        """The inputs whose SHA-256 the manifest records (tracked files and the gitignored
        internal tables; names only, never their contents)."""
        out = {
            "works": self.works,
            "tags": self.tags,
            "journals": self.journals,
            "exclusions": self.exclusions,
            "release_tags": self.release_tags,
            "repeatability": self.repeatability,
            "summary": self.summary,
            "codebook": self.codebook,
        }
        for name in ("changes", "pending", "update"):
            if getattr(self, name) is not None:
                out[name] = getattr(self, name)
        return out


def table_facts(tables: Mapping[str, pa.Table]) -> dict[str, Any]:
    j = tables["journals"]
    included = j.filter(pc.equal(j["include"], "yes"))
    a = tables["abstracts"]
    sjr = (
        {
            "sjr": {
                "rows": tables["sjr"].num_rows,
                "in_category": int(pc.sum(tables["sjr"]["in_sjr_communication"]).as_py() or 0),
                "with_quartile": tables["sjr"].num_rows - tables["sjr"]["sjr_quartile"].null_count,
                "edition": SJR_EDITION,
            }
        }
        if "sjr" in tables
        else {}
    )
    return {
        **sjr,
        "works": works_facts(tables["works"]),
        "abstracts": {"rows": a.num_rows, "by_license": counts(a, "license")},
        "journals": {
            "rows": j.num_rows,
            "included": included.num_rows,
            "in_scope": included.filter(pc.equal(included["tag_scope"], "yes")).num_rows,
            "by_origin": counts(included, "origin"),
        },
        "exclusions": {
            "rows": tables["exclusions"].num_rows,
            "by_rule": counts(tables["exclusions"], "rule"),
        },
        "reliability": {
            "rows": tables["reliability"].num_rows,
            "released": int(pc.sum(tables["reliability"]["released"]).as_py()),
        },
    }


def readme_sheet(version: str, sample: int | None) -> list[str]:
    from commatlas import citation

    what = (
        f"A SAMPLE: {sample:,} works drawn at random (seed {SAMPLE_SEED}) from the works table. "
        "The whole table is too large for a workbook: use 00_start_here_works.csv or "
        "works.parquet for every work."
        if sample
        else "Every work of the works table, one row each."
    )
    return [
        f"CommAtlas {version}: works in communication journals from OpenAlex, with topic and "
        "method tags",
        what,
        "1 = present or yes, 0 = absent or no. An empty cell has no value: in a tag column it "
        "means the work is not tagged (tagged = 0; untagged_reasons says why), never absent.",
        "Lists (authors, author ids, countries, reasons) are joined with '; '.",
        "The Fields sheet gives every column's meaning, allowed values and license; the codes "
        "are in codebook.csv.",
        "License: CC BY 4.0 for the table, its OpenAlex fields CC0 1.0 (marked in the Fields "
        "sheet). See LICENSES.md.",
        "How to cite: " + citation.apa(version, markdown=False),
        "The DOI is a placeholder until the dataset is published."
        if citation.doi_is_placeholder()
        else f"The DOI is that of this version's Zenodo record. The working copy and the monthly "
        f"updates are on Hugging Face: {citation.URL}"
        if citation.version_doi(version) is not None
        else f"This version's own Zenodo record follows its release; until then the DOI is that "
        f"of all versions. The working copy and the monthly updates are on Hugging Face: "
        f"{citation.URL}"
        if citation.is_minor(version)
        else f"This version has no Zenodo record of its own, so the DOI is that of all versions. "
        f"The working copy and the monthly updates are on Hugging Face: {citation.URL}",
    ]


SAMPLE_SEED = 20261125


def build(
    paths: Paths,
    *,
    version: str = VERSION,
    with_gold: bool = False,
    xlsx_limit: int = 100_000_000,
    root: Path = Path("."),
    inputs: Inputs | None = None,
    log: Any = print,
    out: Path | None = None,
) -> dict[str, Any]:
    """Build the pack in ``data/release/VERSION/``, or in ``out`` (a monthly update's pack, on
    the data drive), with the gold table beside it; returns the manifest, which is also
    written as ``manifest.json``. A monthly version's inputs add the changes table. The build
    runs only from committed code (``source_commit``), and the manifest records the commit."""
    import shutil

    from commatlas import access, card
    from commatlas import codebook as cb
    from commatlas.release import MERGED_DEFINITION

    commit = source_commit()
    inputs = inputs or Inputs.default(paths, root)
    out = Path(out) if out is not None else release_dir(paths.data, version)
    out.mkdir(parents=True, exist_ok=True)
    side = out.parent / f"{version}-gold"
    side.mkdir(parents=True, exist_ok=True)
    gold_ids = read_gold_ids(inputs.gold_ids)

    log("building the tables")
    abstracts, withheld = build_abstracts(inputs.works)
    tables = {
        "works": build_works(
            inputs.works, inputs.tags, gold_ids, inputs.pending_ids(), version=version
        ),
        "abstracts": abstracts,
        "journals": build_journals(inputs.journals),
        "exclusions": build_exclusions(inputs.exclusions),
        "reliability": build_reliability(inputs.release_tags, inputs.repeatability),
    }
    if inputs.changes is not None:
        tables["changes"] = build_changes(
            inputs.changes, inputs.carries or version, inputs.previous_version
        )
    if has_sjr(version):
        tables["sjr"] = build_sjr(inputs.journals)
    gold = build_gold(gold_ids, inputs.gold_agreed)
    configs = list(card.CONFIGS) + [c for c in (card.CHANGES, card.SJR) if c in tables]
    configs += ["gold"] if with_gold else []
    excel: dict[str, Any] = {}
    for name, table in [*tables.items(), ("gold", gold)]:
        folder = out if name != "gold" or with_gold else side
        log(f"writing {name}: {table.num_rows:,} rows")
        write_parquet(table, folder / f"{name}.parquet")
        access.write_csv(folder / f"{name}.parquet", folder / f"{name}.csv.gz", gz=True)
    if not with_gold:
        for stale in ("gold.parquet", "gold.csv.gz"):
            (out / stale).unlink(missing_ok=True)

    log("writing the start-here files")
    works_parquet = out / "works.parquet"
    excel = access.write_csv(works_parquet, out / START_HERE_CSV, gz=False)
    excel["problems"] = access.excel_problems(excel["rows"], excel["longest_cell"])
    shown = tuple(configs)
    access.write_dict_csv(out / "fields.csv", fields.FIELDS_COLUMNS, fields.rows(shown))
    access.write_dict_csv(
        out / "codebook.csv",
        access.CODEBOOK_COLUMNS,
        access.codebook_rows(cb.load(inputs.codebook), MERGED_DEFINITION),
    )
    for script in inputs.scripts:
        shutil.copyfile(script, out / script.name)

    field_rows = fields.rows(("works",))
    rows = tables["works"].num_rows
    whole = out / START_HERE_XLSX
    sample = out / START_HERE_SAMPLE
    log("writing the workbook (the whole table)")
    access.write_xlsx(works_parquet, whole, readme_sheet(version, None), field_rows)
    xlsx: dict[str, Any] = {"whole_bytes": whole.stat().st_size, "limit_bytes": xlsx_limit}
    if xlsx["whole_bytes"] > xlsx_limit:
        whole.unlink()
        indices = access.sample_indices(rows, seed=SAMPLE_SEED)
        log(f"the whole workbook is {xlsx['whole_bytes'] / 1e6:,.1f} MB: writing the sample")
        n = access.write_xlsx(
            works_parquet, sample, readme_sheet(version, len(indices)), field_rows, indices=indices
        )
        xlsx.update(file=sample.name, whole=False, rows=n, seed=SAMPLE_SEED)
    else:
        sample.unlink(missing_ok=True)
        xlsx.update(file=whole.name, whole=True, rows=rows)

    manifest: dict[str, Any] = {
        "name": "CommAtlas",
        "version": version,
        "tag_version": TAG_VERSION,
        "harvest": inputs.harvest or HARVEST,
        "previous_version": inputs.previous_version,
        **({"carries": inputs.carries} if inputs.carries else {}),
        "built_utc": utc_now(),
        "commit": commit,
        "configs": configs,
        "gold": "on" if with_gold else "off (built beside the pack, in " + side.name + ")",
        "codebook_hash": cb.load(inputs.codebook).content_hash(),
        "facts": {
            **table_facts(tables),
            "gold": {"rows": gold.num_rows},
            "abstracts_left_out_for_sjr": withheld,
            **(
                {
                    "changes": {
                        "rows": tables["changes"].num_rows,
                        "by_kind": counts(tables["changes"], "kind"),
                    }
                }
                if "changes" in tables
                else {}
            ),
        },
        "update": (
            json.loads(Path(inputs.update).read_text(encoding="utf-8"))
            if inputs.update is not None
            else None
        ),
        "excel": excel,
        "xlsx": xlsx,
        "inputs_sha256": {k: sha256_file(p) for k, p in inputs.tracked().items()},
        "files": [],
    }
    card.write_licenses(out, manifest)
    manifest["files"] = file_list(out, configs, xlsx["file"])
    card.write_card(out, manifest)
    manifest["files"] = file_list(out, configs, xlsx["file"])
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def recard(pack_dir: Path) -> dict[str, Any]:
    """A card-only change to a built pack: ``README.md`` rendered again from the manifest by the
    committed code (for example once a version's own DOI is known), and the manifest's entry for
    it updated, with the commit and time of the change. No other file is touched. Returns the
    old and new SHA-256 of the card."""
    from commatlas import card

    pack_dir = Path(pack_dir)
    path = pack_dir / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    commit = source_commit()
    before = sha256_file(pack_dir / "README.md")
    others = {f["path"]: f for f in manifest["files"] if f["path"] != "README.md"}
    card.write_card(pack_dir, manifest)
    files = file_list(pack_dir, manifest["configs"], manifest["xlsx"]["file"])
    if {f["path"]: f for f in files if f["path"] != "README.md"} != others:
        raise PackError("a file other than the card differs from the manifest")
    manifest["files"] = files
    manifest.setdefault("card_changes", []).append({"commit": commit, "utc": utc_now()})
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return {"before": before, "after": sha256_file(pack_dir / "README.md"), "commit": commit}


def pack_order(configs: Sequence[str], xlsx_file: str) -> list[str]:
    """The pack's files in their order: the start-here files first."""
    names = [START_HERE_CSV, xlsx_file, "fields.csv", "codebook.csv", "LICENSES.md", "README.md"]
    for c in configs:
        names += [f"{c}.parquet", f"{c}.csv.gz"]
    return [*names, "rebuild_abstracts.py", "rebuild_sjr.py"]


def file_list(out: Path, configs: Sequence[str], xlsx_file: str) -> list[dict[str, Any]]:
    from commatlas.hfpage import git_blob_id

    files = []
    for name in pack_order(configs, xlsx_file):
        path = out / name
        if not path.exists():
            continue
        rows = pq.read_metadata(path).num_rows if name.endswith(".parquet") else None
        data = path.read_bytes() if path.stat().st_size < 50_000_000 else None
        files.append(
            {
                "path": name,
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
                "blob_id": git_blob_id(data) if data is not None else None,
                "rows": rows,
            }
        )
    return files
