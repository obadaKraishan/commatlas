"""Normalize harvested works into one Parquet table: one row per work, de-duplicated by id.

The input is the latest complete run, for one query (the date filter), of every include=yes
journal in ``data/journals.csv``. Each work becomes one flat row with the columns of
``SCHEMA``, and the first occurrence of a work id wins (journals in list order).

Nothing about an author is inferred. Author ids and names are copied as OpenAlex gives them,
and ``institution_countries`` are the countries OpenAlex lists for the authors' institutions
(``authorships[].countries``): places of work, not nationalities.

The abstract is rebuilt from OpenAlex's ``abstract_inverted_index`` (word -> positions). The
license group follows the maintainer's abstract policy (D4): ``open`` when the license is CC BY,
CC BY-SA, CC0 or public domain, ``not_open`` otherwise. Since P15 (D5) the license is the
primary location's: the version of record, whose abstract OpenAlex usually holds. Both license
columns are kept.

``language`` is the language OpenAlex declares. ``tag_language`` is the language the tagging
scope and the gold set use: the declared one, unless the language check
(``commatlas.language``) is sure that the abstract's English status differs from it, as listed
in ``data/language_changes.csv``; ``language_source`` says which (``declared`` or
``detected``). No work leaves the table for its language.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from commatlas.exclusions import Exclusion, ExclusionIndex
from commatlas.harvest import is_complete, iter_works, journal_dir, journal_query, latest_manifest
from commatlas.journals import Journal

#: Licenses under which an abstract may be shipped in the public release (D4).
OPEN_LICENSES = frozenset({"cc-by", "cc-by-sa", "cc0", "public-domain", "pd"})
BATCH_ROWS = 20_000

SCHEMA = pa.schema(
    [
        ("id", pa.string()),
        ("doi", pa.string()),
        ("title", pa.string()),
        ("publication_date", pa.date32()),
        ("publication_year", pa.int16()),
        ("type", pa.string()),
        ("language", pa.string()),
        ("tag_language", pa.string()),
        ("language_source", pa.string()),
        ("source_id", pa.string()),
        ("source_name", pa.string()),
        ("source_issn_l", pa.string()),
        ("journal_issn_l", pa.string()),
        ("journal_key", pa.string()),
        ("journal_origin", pa.string()),
        ("journal_sjr_quartile", pa.string()),
        ("journal_tag_scope", pa.string()),
        ("author_count", pa.int32()),
        ("author_ids", pa.list_(pa.string())),
        ("author_names", pa.list_(pa.string())),
        ("institution_countries", pa.list_(pa.string())),
        ("primary_topic_id", pa.string()),
        ("primary_topic", pa.string()),
        ("primary_subfield_id", pa.string()),
        ("primary_subfield", pa.string()),
        ("primary_field_id", pa.string()),
        ("primary_field", pa.string()),
        ("cited_by_count", pa.int32()),
        ("is_oa", pa.bool_()),
        ("oa_status", pa.string()),
        ("best_oa_license", pa.string()),
        ("primary_license", pa.string()),
        ("landing_page_url", pa.string()),
        ("license_group", pa.string()),
        ("has_abstract", pa.bool_()),
        ("abstract", pa.string()),
        ("abstract_sha256", pa.string()),
        ("updated_date", pa.string()),
        ("harvest_run_id", pa.string()),
        ("excluded", pa.bool_()),
        ("exclusion_rule", pa.string()),
    ]
)


class NormalizeError(RuntimeError):
    """The input is not ready, for example a journal without a complete harvest."""


def short_id(value: Any) -> str | None:
    """'https://openalex.org/W123' -> 'W123'; '.../subfields/3315' -> '3315'."""
    if not value:
        return None
    return str(value).rstrip("/").rsplit("/", 1)[-1]


def bare_doi(value: Any) -> str | None:
    """'https://doi.org/10.1/x' -> '10.1/x'."""
    if not value:
        return None
    text = str(value).strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if text.lower().startswith(prefix):
            return text[len(prefix) :]
    return text


def rebuild_abstract(index: Mapping[str, Sequence[int]] | None) -> str | None:
    """Rebuild an abstract from OpenAlex's inverted index; None when there is none.

    Words are placed at their positions and joined with single spaces. A position that no
    word fills is skipped; if two words claim one position, the later one in the index wins.
    """
    if not isinstance(index, Mapping) or not index:
        return None
    positions: dict[int, str] = {}
    for word, places in index.items():
        for place in places or ():
            positions[int(place)] = str(word)
    if not positions:
        return None
    text = " ".join(positions[i] for i in sorted(positions)).strip()
    return text or None


def license_group(license_value: str | None) -> str:
    return "open" if (license_value or "").lower() in OPEN_LICENSES else "not_open"


def _date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _dict(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def work_row(work: Mapping[str, Any], journal: Journal, run_id: str) -> dict[str, Any]:
    """One flat row for one OpenAlex work (see ``SCHEMA``)."""
    primary = _dict(work.get("primary_location"))
    source = _dict(primary.get("source"))
    best = _dict(work.get("best_oa_location"))
    topic = _dict(work.get("primary_topic"))
    subfield = _dict(topic.get("subfield"))
    topic_field = _dict(topic.get("field"))
    oa = _dict(work.get("open_access"))
    authorships = [a for a in work.get("authorships") or [] if isinstance(a, Mapping)]
    authors = [_dict(a.get("author")) for a in authorships]
    countries: list[str] = []
    for authorship in authorships:
        for code in authorship.get("countries") or []:
            if code and code not in countries:
                countries.append(str(code))
    abstract = rebuild_abstract(work.get("abstract_inverted_index"))
    best_license = best.get("license")
    year = work.get("publication_year")
    return {
        "id": short_id(work.get("id")),
        "doi": bare_doi(work.get("doi")),
        "title": work.get("title") or work.get("display_name"),
        "publication_date": _date(work.get("publication_date")),
        "publication_year": int(year) if isinstance(year, int) else None,
        "type": work.get("type"),
        "language": work.get("language"),
        "tag_language": work.get("language"),
        "language_source": "declared",
        "source_id": short_id(source.get("id")),
        "source_name": source.get("display_name"),
        "source_issn_l": source.get("issn_l"),
        "journal_issn_l": journal.issn_l or None,
        "journal_key": journal.key,
        "journal_origin": journal.origin,
        "journal_sjr_quartile": journal.sjr_quartile or None,
        "journal_tag_scope": journal.tag_scope or None,
        "author_count": len(authorships),
        "author_ids": [short_id(a.get("id")) or "" for a in authors],
        "author_names": [str(a.get("display_name") or "") for a in authors],
        "institution_countries": countries,
        "primary_topic_id": short_id(topic.get("id")),
        "primary_topic": topic.get("display_name"),
        "primary_subfield_id": short_id(subfield.get("id")),
        "primary_subfield": subfield.get("display_name"),
        "primary_field_id": short_id(topic_field.get("id")),
        "primary_field": topic_field.get("display_name"),
        "cited_by_count": work.get("cited_by_count"),
        "is_oa": oa.get("is_oa"),
        "oa_status": oa.get("oa_status"),
        "best_oa_license": best_license,
        "primary_license": primary.get("license"),
        "landing_page_url": primary.get("landing_page_url"),
        "license_group": license_group(primary.get("license")),
        "has_abstract": abstract is not None,
        "abstract": abstract,
        "abstract_sha256": hashlib.sha256(abstract.encode()).hexdigest() if abstract else None,
        "updated_date": work.get("updated_date"),
        "harvest_run_id": run_id,
        "excluded": False,
        "exclusion_rule": None,
    }


@dataclass
class Summary:
    """Counts gathered while normalizing; every value is an aggregate."""

    rows: int = 0
    rows_excluded: int = 0
    excluded_by_rule: Counter[str] = field(default_factory=Counter)
    duplicates: int = 0
    journals_read: int = 0
    journals_missing: list[str] = field(default_factory=list)
    by_type: Counter[str] = field(default_factory=Counter)
    by_year: Counter[str] = field(default_factory=Counter)
    by_origin: Counter[str] = field(default_factory=Counter)
    by_quartile: Counter[str] = field(default_factory=Counter)
    by_language: Counter[str] = field(default_factory=Counter)
    abstract_by_year: defaultdict[str, Counter[str]] = field(
        default_factory=lambda: defaultdict(Counter)
    )
    best_oa_license: Counter[str] = field(default_factory=Counter)
    primary_license: Counter[str] = field(default_factory=Counter)
    license_group: Counter[str] = field(default_factory=Counter)
    license_group_by_best: Counter[str] = field(default_factory=Counter)
    tagging_scope: Counter[str] = field(default_factory=Counter)
    gold_population: Counter[str] = field(default_factory=Counter)
    language_changes: Counter[str] = field(default_factory=Counter)

    def add(self, row: Mapping[str, Any]) -> None:
        """Count one row. An excluded row counts only under its rules."""
        self.rows += 1
        if row["excluded"]:
            self.rows_excluded += 1
            for rule in str(row["exclusion_rule"]).split(";"):
                self.excluded_by_rule[rule] += 1
            return
        year = str(row["publication_year"])
        self.by_type[str(row["type"])] += 1
        self.by_year[year] += 1
        self.by_origin[str(row["journal_origin"])] += 1
        self.by_quartile[str(row["journal_sjr_quartile"] or "none")] += 1
        self.by_language[str(row["language"] or "none")] += 1
        self.abstract_by_year[year]["works"] += 1
        self.abstract_by_year[year]["with_abstract"] += bool(row["has_abstract"])
        self.best_oa_license[str(row["best_oa_license"] or "none")] += 1
        self.primary_license[str(row["primary_license"] or "none")] += 1
        self.license_group[row["license_group"]] += 1
        self.license_group_by_best[license_group(row["best_oa_license"])] += 1
        if row["language_source"] == "detected":
            leaves = row["language"] == "en"
            self.language_changes[
                "declared_en_detected_not_en" if leaves else "declared_other_detected_en"
            ] += 1
        if row["type"] in ("article", "review") and row["journal_tag_scope"] == "yes":
            if row["tag_language"] == "en" and row["has_abstract"]:
                quartile = row["journal_sjr_quartile"] or "none"
                decade = f"{int(row['publication_year']) // 10 * 10}s"
                self.gold_population[f"{quartile}/{decade}"] += 1
            self.tagging_scope["works"] += 1
            self.tagging_scope["with_abstract"] += bool(row["has_abstract"])
            self.tagging_scope[f"license_{row['license_group']}"] += 1
            self.tagging_scope[f"with_abstract_{row['license_group']}"] += bool(row["has_abstract"])

    def to_dict(self) -> dict[str, Any]:
        def ordered(counter: Mapping[str, int]) -> dict[str, int]:
            return dict(sorted(counter.items()))

        return {
            "rows": self.rows,
            "rows_excluded": self.rows_excluded,
            "rows_in_dataset": self.rows - self.rows_excluded,
            "excluded_by_rule": dict(self.excluded_by_rule.most_common()),
            "note": "Every count below is over the works not excluded.",
            "duplicates": self.duplicates,
            "journals_read": self.journals_read,
            "journals_missing": self.journals_missing,
            "by_type": dict(self.by_type.most_common()),
            "by_year": ordered(self.by_year),
            "by_origin": dict(self.by_origin.most_common()),
            "by_sjr_quartile": ordered(self.by_quartile),
            "by_language": dict(self.by_language.most_common()),
            "abstract_coverage_by_year": {
                year: {
                    "works": c["works"],
                    "with_abstract": c["with_abstract"],
                    "share": round(c["with_abstract"] / c["works"], 4) if c["works"] else 0,
                }
                for year, c in sorted(self.abstract_by_year.items())
            },
            "best_oa_license": dict(self.best_oa_license.most_common()),
            "primary_license": dict(self.primary_license.most_common()),
            "license_group": dict(self.license_group.most_common()),
            "license_group_by_best_oa_location": dict(self.license_group_by_best.most_common()),
            "tagging_scope_article_review": dict(sorted(self.tagging_scope.items())),
            "language_check_changes": dict(sorted(self.language_changes.items())),
            "gold_population_by_cell": ordered(self.gold_population),
            "gold_population": sum(self.gold_population.values()),
        }


def runs_for(
    journals: Sequence[Journal], raw: Path, dates: Mapping[str, Any]
) -> tuple[list[tuple[Journal, Path, str]], list[Journal]]:
    """The latest complete run file of each journal for the query, and the journals without one."""
    found, missing = [], []
    for journal in journals:
        out_dir = journal_dir(raw, journal.key)
        manifest = latest_manifest(out_dir, journal_query(journal, **dates).url)
        if manifest is not None and is_complete(manifest, out_dir):
            found.append((journal, out_dir / manifest["jsonl"], str(manifest["run_id"])))
        else:
            missing.append(journal)
    return found, missing


def normalize(
    journals: Iterable[Journal],
    raw: Path,
    out: Path,
    *,
    dates: Mapping[str, Any],
    exclusions: Sequence[Exclusion] = (),
    language_changes: Mapping[str, str] | None = None,
    allow_missing: bool = False,
    batch_rows: int = BATCH_ROWS,
) -> Summary:
    """Write the Parquet table for the include=yes journals and return the summary.

    Raises NormalizeError when a journal has no complete harvest for the query, unless
    ``allow_missing``. The table is written to a temporary file and moved into place at the
    end, so a failed run leaves no half-written table. Works matched by ``exclusions`` (by work
    id, by the work's source id or by the journal's source id) stay in the table, flagged. A
    work in ``language_changes`` (work id -> language) gets that ``tag_language``.
    """
    index = ExclusionIndex(exclusions)
    changes = language_changes or {}
    wanted = [j for j in journals if j.include == "yes"]
    runs, missing = runs_for(wanted, Path(raw), dates)
    if missing and not allow_missing:
        names = ", ".join(f"{j.name} [{j.issn_l}]" for j in missing[:10])
        more = f" and {len(missing) - 10} more" if len(missing) > 10 else ""
        raise NormalizeError(
            f"{len(missing)} include=yes journals have no complete harvest for these dates: "
            f"{names}{more}. Run the harvest (or pass --allow-missing)."
        )
    summary = Summary(journals_missing=[j.issn_l for j in missing])
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    seen: set[str] = set()
    batch: list[dict[str, Any]] = []
    with pq.ParquetWriter(tmp, SCHEMA, compression="zstd") as writer:
        for journal, path, run_id in runs:
            summary.journals_read += 1
            for work in iter_works(path):
                row = work_row(work, journal, run_id)
                rules = index.rules_for(row["id"], row["source_id"], journal.openalex_source_id)
                row["excluded"], row["exclusion_rule"] = bool(rules), ";".join(rules) or None
                if row["id"] in changes:
                    row["tag_language"], row["language_source"] = changes[row["id"]], "detected"
                if not row["id"] or row["id"] in seen:
                    summary.duplicates += 1
                    continue
                seen.add(row["id"])
                summary.add(row)
                batch.append(row)
                if len(batch) >= batch_rows:
                    writer.write_table(pa.Table.from_pylist(batch, schema=SCHEMA))
                    batch = []
        if batch:
            writer.write_table(pa.Table.from_pylist(batch, schema=SCHEMA))
    tmp.replace(out)
    return summary


def write_summary(summary: Summary, path: Path, **extra: Any) -> None:
    Path(path).write_text(
        json.dumps({**extra, **summary.to_dict()}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
