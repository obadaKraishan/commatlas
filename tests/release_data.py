"""Invented internal tables for the release tests: every case of the release once.

Every work, title and abstract here is invented. The tag figures come from the tracked
results files (figures only)."""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from commatlas import fields, pack
from commatlas.config import Paths
from commatlas.journals import Journal, write_journals
from commatlas.normalize import SCHEMA

ROOT = Path(__file__).resolve().parents[1]
FLAGS = (
    "method_survey",
    "method_experiment",
    "method_manual_content_analysis",
    "method_computational",
    "method_interviews_focus_groups",
    "method_ethnography_observation",
    "method_case_study",
    "method_rhetorical_critical_textual",
    "method_meta_analysis_review",
    "method_secondary_archival",
    "method_other",
)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def internal_work(wid: str, **changes) -> dict:
    abstract = changes.pop("abstract", f"An invented abstract of work {wid} about invented things.")
    row = {name: None for name in SCHEMA.names}
    row.update(
        id=wid,
        doi=f"10.9999/{wid.lower()}",
        title=f"An invented title for {wid}",
        publication_date=date(2020, 5, 1),
        publication_year=2020,
        type="article",
        language="en",
        tag_language="en",
        language_source="declared",
        source_id="S1",
        source_name="Journal A",
        source_issn_l="0021-9916",
        journal_issn_l="0021-9916",
        journal_key="0021-9916",
        journal_origin="seed",
        journal_sjr_quartile="Q1",
        journal_tag_scope="yes",
        author_count=2,
        author_ids=["A1", "A2"],
        author_names=["Ana Example", "Bo Example"],
        institution_countries=["US"],
        primary_topic_id="T1",
        primary_topic="An OpenAlex topic",
        primary_subfield_id="3315",
        primary_subfield="Communication",
        primary_field_id="33",
        primary_field="Social Sciences",
        cited_by_count=3,
        is_oa=False,
        oa_status="closed",
        best_oa_license=None,
        primary_license=None,
        landing_page_url=f"https://example.org/{wid}",
        license_group="not_open",
        has_abstract=abstract is not None,
        abstract=abstract,
        abstract_sha256=sha(abstract) if abstract else None,
        updated_date="2026-11-01T00:00:00",
        harvest_run_id="20261111T123206Z-harvest",
        excluded=False,
        exclusion_rule=None,
    )
    row.update(changes)
    return row


def tag(wid: str, **codes) -> dict:
    row = {
        "id": wid,
        "slice": 1,
        "run_id": "population-v1-claude-haiku-5-5-s01",
        "model": "claude-haiku-5-5",
        "model_returned": "claude-haiku-5-5",
        "model_license": "Anthropic commercial terms",
        "provenance": "llm_generated_unreviewed",
        "codebook_hash": "sha256:" + "a" * 64,
        "prompt_hash": "sha256:" + "b" * 64,
        "answered_utc": "2026-11-25T20:18:24Z",
        "primary_topic": "political",
        "secondary_topic_1": "journalism",
        "secondary_topic_2": "none",
        "empirical": "empirical",
        "primary_method": "survey",
        **{f: "absent" for f in FLAGS},
        "method_survey": "present",
        "method_existing_data": "absent",
        "missing_variables": [],
        "missing_reason": None,
    }
    row.update(codes)
    return row


def journal(name, issn, source, **changes) -> Journal:
    base = {
        "name": name,
        "issn_l": issn,
        "issns": (issn,),
        "openalex_source_id": source,
        "publisher": "An Invented Press",
        "association": "",
        "include": "yes",
        "reason": "invented",
        "origin": "sjr",
        "sjr_edition": "2025",
        "sjr_quartile": "Q2",
        "sjr_rank": "7",
        "tag_scope": "yes",
    }
    base.update(changes)
    return Journal(**base)


def make_mini(tmp_path: Path) -> tuple[Paths, pack.Inputs]:
    """A tiny, invented set of internal tables, every case of the release once."""
    data = tmp_path / "data"
    (data / "interim" / "gold").mkdir(parents=True)
    results = tmp_path / "results"
    results.mkdir()
    works = [
        internal_work("W1", license_group="open", primary_license="cc-by", is_oa=True),
        internal_work("W2"),
        internal_work("W3", type="book-review"),
        internal_work("W4", tag_language="es", language="es"),
        internal_work("W5", abstract=None),
        internal_work(
            "W6",
            journal_key="1050-3293",
            journal_issn_l="1050-3293",
            journal_tag_scope="no",
            journal_origin="sjr",
        ),
        internal_work("W7", excluded=True, exclusion_rule="jmle_before_2009"),
        internal_work("W8", type="editorial", license_group="open", primary_license="cc-by-sa"),
        internal_work("W9", license_group="open", primary_license="public-domain", abstract=None),
        internal_work(
            "W10",
            type="editorial",
            license_group="open",
            primary_license="cc-by",
            abstract="An invented note on the journals ranked Q1 in the SJR category.",
        ),
    ]
    pq.write_table(pa.Table.from_pylist(works, schema=SCHEMA), data / "interim" / "works.parquet")
    tags = [
        tag("W1"),
        tag(
            "W2",
            primary_topic="health",
            secondary_topic_1="none",
            method_survey="absent",
            method_computational="present",
            method_existing_data="present",
            primary_method="computational",
        ),
    ]
    tags_dir = data / "interim" / "tags" / "population-v1"
    tags_dir.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(tags), tags_dir / "population_v1_tags.parquet")
    write_journals(
        data / "journals.csv",
        [
            journal(
                "Journal A",
                "0021-9916",
                "S1",
                origin="seed",
                association="ICA",
                sjr_quartile="Q1",
                sjr_rank="19",
            ),
            journal("Journal B", "0360-3989", "S2"),
            journal(
                "Journal C",
                "1050-3293",
                "S3",
                tag_scope="no",
                tag_scope_reason="maintainer review 2026-11-11",
            ),
            journal(
                "Journal D",
                "",
                "",
                include="no",
                origin="topic_share",
                tag_scope="",
                sjr_edition="",
                sjr_quartile="",
                sjr_rank="",
                issns=(),
            ),
        ],
    )
    with (data / "exclusions.csv").open("w", newline="", encoding="utf-8") as handle:
        w = csv.writer(handle)
        w.writerow(["work_id", "source_id", "rule", "reason"])
        w.writerow(["W7", "", "jmle_before_2009", "dated before the journal began"])
    summary = {"codes": {}}
    for name in (*fields.MAIN, *fields.RELEASED_FLAGS):
        c: dict[str, int] = {}
        for t in tags:
            c[t[name]] = c.get(t[name], 0) + 1
        summary["codes"][name] = c
    (results / "population_v1_summary.json").write_text(json.dumps(summary))
    for name in ("release_tags_v1.json", "population_v1_repeatability.json"):
        (results / name).write_text((ROOT / "results" / name).read_text(encoding="utf-8"))
    gold = data / "interim" / "gold"
    (gold / "gold_v2_compared_ids.txt").write_text("# invented\nW2\n")
    long = [("primary_topic", "health"), ("empirical", "empirical"), ("primary_method", "")]
    long += [(f, "absent") for f in fields.RELEASED_FLAGS if f != "method_existing_data"]
    rows = [{"unit": "W2", "coder": "gold", "variable": v, "value": x} for v, x in long]
    _write_long(gold / "gold_v2_agreed.csv", rows)
    _write_long(
        gold / "gold_v2_agreed_topics.csv",
        [
            {
                "unit": "W2",
                "coder": "gold",
                "variable": t,
                "value": "present" if t == "topic_health" else "absent",
            }
            for t in fields.TOPIC_COLUMNS
        ],
    )
    _write_long(
        gold / "gold_v2_agreed_method_existing_data.csv",
        [{"unit": "W2", "coder": "gold", "variable": "method_existing_data", "value": "present"}],
    )
    paths = Paths(data)
    inputs = pack.Inputs.default(paths, ROOT)
    inputs = pack.Inputs(
        **{
            **inputs.__dict__,
            "summary": results / "population_v1_summary.json",
            "release_tags": results / "release_tags_v1.json",
            "repeatability": results / "population_v1_repeatability.json",
        }
    )
    return paths, inputs


def _write_long(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        w = csv.DictWriter(handle, fieldnames=["unit", "coder", "variable", "value"])
        w.writeheader()
        w.writerows(rows)
