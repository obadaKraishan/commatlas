"""Data-quality checks on the normalized works: review lists, and rule-based exclusions.

``commatlas quality`` reads ``data/interim/works.parquet`` and writes three things:

- ``results/low_share_review.csv`` (decision D1 of prompt P15). It lists the included journals
  with the lowest share of works in OpenAlex's Communication subfield (3315), with their top
  three subfields and an empty decision column for the maintainer. A journal with a typed
  decision stays on the list after the decision is applied (S3c).
- ``results/quality_review.csv`` (D2). For each journal it gives the signals that can point to
  works attributed to the wrong source:
  - works dated before the journal's SJR coverage starts
  - yearly volume outliers
  - a mix of DOI prefixes
  - DOI-less copies on repository hosts

  These are for review only. In S3, works before the SJR coverage start were mostly genuine,
  because Scopus coverage often starts years after a journal's founding. So none of these
  signals excludes a work on its own.
- The rule-based exclusions in ``data/exclusions.csv``: the JMLE rule (D2), regenerated on each
  run. Rows added by hand are kept.

Both review files keep the decisions and notes already typed into them when they are written
again. No titles or abstracts are written anywhere.
"""

from __future__ import annotations

import csv
import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pyarrow.parquet as pq

from commatlas.exclusions import Exclusion, ExclusionIndex, replace_rules
from commatlas.journals import Journal

COMMUNICATION_SUBFIELD = "3315"
JMLE_SOURCE = "S2764761010"
JMLE_DOI_PREFIX = "10.23860/"
JMLE_FIRST_YEAR = 2009
JMLE_RULES = ("jmle_before_2009", "jmle_not_journal_item")
JMLE_REASONS = {
    "jmle_before_2009": (
        "dated before JMLE began (2009); OpenAlex attributes other repository items to the source"
    ),
    "jmle_not_journal_item": (
        "no JMLE DOI (10.23860) and not on the journal's pages; a repository item attributed "
        "to the source"
    ),
}
REPOSITORY_HOST = re.compile(
    r"(digitalcommons|repository|scholarworks|eprints|dspace|handle\.net|scholarship\.|"
    r"(^|\.)ir\.|commons\.)",
    re.IGNORECASE,
)
COLUMNS_READ = [
    "id",
    "journal_issn_l",
    "journal_key",
    "source_id",
    "publication_year",
    "type",
    "doi",
    "landing_page_url",
    "primary_subfield_id",
    "primary_subfield",
    "primary_field",
    "language",
    "has_abstract",
    "journal_tag_scope",
]
LOW_SHARE_COLUMNS = [
    "issn_l",
    "name",
    "origin",
    "sjr_quartile",
    "tag_scope",
    "publisher",
    "top_field",
    "sjr_categories",
    "sjr_areas",
    "works",
    "articles_reviews",
    "first_year",
    "last_year",
    "works_with_topic",
    "communication_share",
    "subfield_1",
    "share_1",
    "subfield_2",
    "share_2",
    "subfield_3",
    "share_3",
    "gold_population",
    "decision",
    "note",
]
REVIEW_DECISIONS = ("keep", "out_of_scope", "exclude")
QUALITY_COLUMNS = [
    "issn_l",
    "name",
    "origin",
    "tag_scope",
    "works",
    "excluded_works",
    "first_year",
    "sjr_coverage_start",
    "works_before_coverage",
    "before_coverage_without_main_prefix",
    "main_doi_prefix",
    "main_prefix_share",
    "doi_prefixes",
    "minor_prefix_works",
    "outlier_years",
    "repository_copies",
    "flags",
    "decision",
    "note",
]
KEPT_COLUMNS = ("decision", "note")


class QualityError(RuntimeError):
    """The input is not ready, for example a table written before landing pages were kept."""


def read_rows(table: Path) -> list[dict[str, Any]]:
    schema = pq.read_schema(table)
    missing = [c for c in COLUMNS_READ if c not in schema.names]
    if missing:
        raise QualityError(f"{table} lacks {missing}; run `commatlas normalize` again first")
    extra = ["tag_language"] if "tag_language" in schema.names else []
    return pq.read_table(table, columns=[*COLUMNS_READ, *extra]).to_pylist()


def coverage_start(coverage: str) -> int | None:
    """SJR's '1997-2004, 2006-2022' -> 1997; None when there is no year."""
    years = [int(y) for y in re.findall(r"(?<!\d)(\d{4})(?!\d)", coverage or "")]
    return min(years) if years else None


def doi_prefix(doi: str | None) -> str | None:
    return doi.split("/", 1)[0].lower() if doi and "/" in doi else None


def is_jmle_site(url: str | None) -> bool:
    parts = urlsplit(url or "")
    host, path = parts.netloc.lower(), parts.path.lower()
    return "jmle" in host or (host == "digitalcommons.uri.edu" and path.startswith("/jmle"))


def jmle_exclusions(rows: Iterable[Mapping[str, Any]]) -> list[Exclusion]:
    """The JMLE rule (P15 D2): of the works OpenAlex attributes to JMLE's source, keep those
    dated 2009 or later whose DOI starts with 10.23860 or whose landing page is on the
    journal's own pages; flag the rest."""
    out: list[Exclusion] = []
    for r in rows:
        if r["source_id"] != JMLE_SOURCE:
            continue
        year = r["publication_year"] or 0
        doi = (r["doi"] or "").lower()
        if year < JMLE_FIRST_YEAR:
            rule = "jmle_before_2009"
        elif doi.startswith(JMLE_DOI_PREFIX) or is_jmle_site(r["landing_page_url"]):
            continue
        else:
            rule = "jmle_not_journal_item"
        out.append(Exclusion(r["id"], "", rule, JMLE_REASONS[rule]))
    return out


def _excluded(
    rows: Iterable[Mapping[str, Any]], index: ExclusionIndex, journals: Mapping[str, Journal]
) -> set[str]:
    out = set()
    for r in rows:
        journal = journals.get(r["journal_key"])
        sid = journal.openalex_source_id if journal else None
        if index.rules_for(r["id"], r["source_id"], sid):
            out.add(r["id"])
    return out


def in_gold_population(r: Mapping[str, Any]) -> bool:
    """The gold-set population: articles and reviews, English, with an abstract, in a journal
    in the tagging scope. English is ``tag_language`` (the declared language, corrected by the
    language check) when the table has it. Exclusions are checked separately."""
    language = r["tag_language"] if "tag_language" in r else r.get("language")
    return (
        r.get("type") in ("article", "review")
        and language == "en"
        and bool(r.get("has_abstract"))
        and r.get("journal_tag_scope") == "yes"
    )


def communication_shares(
    rows: Iterable[Mapping[str, Any]], excluded: set[str]
) -> dict[str, dict[str, Any]]:
    """Per journal (its key: the ISSN-L, or the source id): works, years, subfield and field
    counts, and the gold-population size, over works not excluded."""
    per: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "works": 0,
            "articles_reviews": 0,
            "gold_population": 0,
            "years": [],
            "subfields": Counter(),
        }
    )
    names: dict[str, str] = {}
    fields: dict[str, str] = {}
    for r in rows:
        if r["id"] in excluded:
            continue
        s = per[r["journal_key"]]
        s["works"] += 1
        s["articles_reviews"] += r["type"] in ("article", "review")
        s["gold_population"] += in_gold_population(r)
        if r["publication_year"]:
            s["years"].append(r["publication_year"])
        if r["primary_subfield_id"]:
            s["subfields"][r["primary_subfield_id"]] += 1
            names[r["primary_subfield_id"]] = r["primary_subfield"] or r["primary_subfield_id"]
            if r.get("primary_field"):
                fields[r["primary_subfield_id"]] = r["primary_field"]
    for s in per.values():
        total = sum(s["subfields"].values())
        s["works_with_topic"] = total
        s["share"] = s["subfields"][COMMUNICATION_SUBFIELD] / total if total else None
        common = s["subfields"].most_common(3)
        s["top"] = [(names[k], n / total) for k, n in common] if total else []
        s["top_field"] = fields.get(common[0][0], "") if common else ""
    return per


def low_share_columns(samples: Iterable[str] = ()) -> list[str]:
    """The low-share review's columns: ``in_<sample>`` for each drawn sample (``gold_v0`` …),
    placed before the decision and the note."""
    return [*LOW_SHARE_COLUMNS[:-2], *(f"in_{s}" for s in samples), *LOW_SHARE_COLUMNS[-2:]]


#: The numbers of a journal with no works left to count (for example, all excluded).
NO_WORKS: dict[str, Any] = {
    "works": 0,
    "articles_reviews": 0,
    "gold_population": 0,
    "years": [],
    "works_with_topic": 0,
    "share": None,
    "top": [],
    "top_field": "",
}


def low_share_rows(
    journals: Sequence[Journal],
    shares: Mapping[str, Mapping[str, Any]],
    *,
    top: int | None = 60,
    below: float | None = None,
    sjr: Mapping[str, Any] | None = None,
    drawn: Mapping[str, Counter[str]] | None = None,
    decided: Collection[str] = (),
) -> tuple[list[dict[str, Any]], list[Journal]]:
    """The journals to review for a low Communication share, and the in-scope journals with no
    works to compute a share from.

    With ``below``, every in-scope journal whose share is under it; otherwise the ``top`` with
    the lowest share (ties: the larger journals first). Every included journal whose key is in
    ``decided`` (a decision or a note is typed for it) is listed too, whatever its share or
    scope is now, so that applying a decision never drops it from the file. Rows are then
    sorted by the OpenAlex field of the journal's top subfield, and by size within a field.
    ``sjr`` maps an SJR rank to its SJR entry (categories, areas); ``drawn`` maps a sample name
    to works per journal."""
    in_scope = [j for j in journals if j.include == "yes" and j.tag_scope == "yes"]
    scored = [j for j in in_scope if shares.get(j.key, {}).get("share") is not None]
    no_works = [j for j in in_scope if j not in scored]
    scored.sort(key=lambda j: (shares[j.key]["share"], -shares[j.key]["works"], j.name))
    if below is not None:
        chosen = [j for j in scored if shares[j.key]["share"] < below]
    else:
        chosen = scored[: top if top is not None else len(scored)]
    extra = set(decided) - {j.key for j in chosen}
    chosen += [j for j in journals if j.include == "yes" and j.key in extra]
    stats = {j.key: shares.get(j.key) or NO_WORKS for j in chosen}
    chosen.sort(key=lambda j: (stats[j.key]["top_field"] or "~", -stats[j.key]["works"]))
    sjr = sjr or {}
    drawn = drawn or {}
    out = []
    for j in chosen:
        s = stats[j.key]
        entry = sjr.get(j.sjr_rank) if j.sjr_rank else None
        row: dict[str, Any] = {
            "issn_l": j.key,
            "name": j.name,
            "origin": j.origin,
            "sjr_quartile": j.sjr_quartile,
            "tag_scope": j.tag_scope,
            "publisher": j.publisher,
            "top_field": s["top_field"],
            "sjr_categories": getattr(entry, "categories", ""),
            "sjr_areas": getattr(entry, "areas", ""),
            "works": s["works"],
            "articles_reviews": s["articles_reviews"],
            "first_year": min(s["years"]) if s["years"] else "",
            "last_year": max(s["years"]) if s["years"] else "",
            "works_with_topic": s["works_with_topic"],
            "communication_share": f"{s['share']:.3f}" if s["share"] is not None else "",
        }
        for i in range(3):
            name, share = s["top"][i] if i < len(s["top"]) else ("", None)
            row[f"subfield_{i + 1}"] = name
            row[f"share_{i + 1}"] = f"{share:.3f}" if share is not None else ""
        row["gold_population"] = s["gold_population"]
        for sample, counts in drawn.items():
            row[f"in_{sample}"] = counts.get(j.key, 0)
        out.append(row)
    return out, no_works


def share_bands(
    journals: Sequence[Journal], shares: Mapping[str, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """In-scope journals and their works per Communication-share band."""
    bands = [("under 1%", 0.0, 0.01), ("1 to 5%", 0.01, 0.05), ("5 to 25%", 0.05, 0.25)]
    bands.append(("25% and up", 0.25, 2.0))
    out = []
    in_scope = [j for j in journals if j.include == "yes" and j.tag_scope == "yes"]
    for label, low, high in bands:
        members = [
            j
            for j in in_scope
            if shares.get(j.key, {}).get("share") is not None
            and low <= shares[j.key]["share"] < high
        ]
        out.append(
            {
                "band": label,
                "journals": len(members),
                "works": sum(shares[j.key]["works"] for j in members),
                "gold_population": sum(shares[j.key]["gold_population"] for j in members),
            }
        )
    return out


def journal_diagnostics(
    rows: Iterable[Mapping[str, Any]],
    journals: Sequence[Journal],
    *,
    coverage: Mapping[str, str],
    excluded: set[str],
) -> list[dict[str, Any]]:
    """One row of review signals per included journal; ``coverage`` maps an SJR rank to SJR's
    coverage text. Flags are prompts to look, not exclusions."""
    by_journal: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for r in rows:
        by_journal[r["journal_key"]].append(r)
    out = []
    for j in (j for j in journals if j.include == "yes"):
        all_works = by_journal.get(j.key, [])
        works = [w for w in all_works if w["id"] not in excluded]
        prefixes = Counter(p for w in works if (p := doi_prefix(w["doi"])))
        with_doi = sum(prefixes.values())
        main, main_n = prefixes.most_common(1)[0] if prefixes else ("", 0)
        start = coverage_start(coverage.get(j.sjr_rank, "")) if j.sjr_rank else None
        before = [w for w in works if start and (w["publication_year"] or 0) < start]
        unprefixed = sum(1 for w in before if doi_prefix(w["doi"]) != main)
        years = Counter(w["publication_year"] for w in works if w["publication_year"])
        median = statistics.median(years.values()) if years else 0
        outliers = sorted((y, n) for y, n in years.items() if n > 3 * median and n - median > 50)
        hosts = Counter(urlsplit(w["landing_page_url"] or "").netloc for w in works)
        main_host = hosts.most_common(1)[0][0] if hosts else ""
        copies = sum(
            1
            for w in works
            if not w["doi"]
            and (h := urlsplit(w["landing_page_url"] or "").netloc) != main_host
            and REPOSITORY_HOST.search(h)
        )
        minor = sum(n for n in prefixes.values() if with_doi and n / with_doi < 0.05)
        flags = []
        if unprefixed >= 50 and unprefixed >= 0.1 * max(1, len(works)):
            flags.append("before_coverage_unprefixed")
        if outliers:
            flags.append("volume_outlier")
        if with_doi >= 50 and main_n / with_doi < 0.8:
            flags.append("doi_prefix_mix")
        if copies >= 10:
            flags.append("repository_copies")
        out.append(
            {
                "issn_l": j.key,
                "name": j.name,
                "origin": j.origin,
                "tag_scope": j.tag_scope,
                "works": len(works),
                "excluded_works": len(all_works) - len(works),
                "first_year": min(years) if years else "",
                "sjr_coverage_start": start or "",
                "works_before_coverage": len(before) if start else "",
                "before_coverage_without_main_prefix": unprefixed if start else "",
                "main_doi_prefix": main,
                "main_prefix_share": f"{main_n / with_doi:.3f}" if with_doi else "",
                "doi_prefixes": len(prefixes),
                "minor_prefix_works": minor,
                "outlier_years": ";".join(f"{y}:{n}" for y, n in outliers),
                "repository_copies": copies,
                "flags": ";".join(flags),
            }
        )
    out.sort(key=lambda r: (-len(r["flags"].split(";")) if r["flags"] else 0, r["name"]))
    return out


def write_review(
    path: Path, rows: Sequence[dict[str, Any]], columns: Sequence[str], key: str = "issn_l"
) -> int:
    """Write a review CSV, carrying over the decisions and notes already typed into it.

    Returns how many rows kept an earlier decision or note."""
    path = Path(path)
    previous: dict[str, dict[str, str]] = {}
    if path.is_file():
        with path.open(newline="", encoding="utf-8") as handle:
            for r in csv.DictReader(handle):
                kept = {k: r.get(k, "") for k in KEPT_COLUMNS}
                if any(kept.values()):
                    previous[r.get(key, "")] = kept
    carried = 0
    for r in rows:
        kept = previous.get(str(r[key]), {})
        carried += bool(kept)
        for k in KEPT_COLUMNS:
            r[k] = kept.get(k, "")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)
    return carried


def excluded_ids(
    rows: Sequence[Mapping[str, Any]], exclusions: Iterable[Exclusion], journals: Sequence[Journal]
) -> set[str]:
    """The work ids that a set of exclusions flags."""
    return _excluded(rows, ExclusionIndex(exclusions), {j.key: j for j in journals})


# -- applying the maintainer's review decisions (P18 task 1) --------------------------------

REVIEW_RULE = "maintainer_review"
REVIEW_REASON = "maintainer review"


def read_decisions(path: Path) -> list[dict[str, str]]:
    """The rows of a review file, with their ``decision`` and ``note`` as typed."""
    with Path(path).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def apply_review(
    journals: Sequence[Journal],
    exclusions: Sequence[Exclusion],
    decisions: Sequence[Mapping[str, str]],
    *,
    on: str,
) -> tuple[list[Journal], list[Exclusion], Counter[str], list[str]]:
    """Apply review decisions to the journal list and the exclusions.

    - ``keep``: in the tagging scope. Undoes an earlier review's out_of_scope.
    - ``out_of_scope``: tag_scope=no, with the reason "maintainer review <date>".
    - ``exclude``: a ``source_id`` row under the rule ``maintainer_review``, so that normalize
      flags every work of the source. It also undoes an earlier review's out_of_scope.
    - blank: undecided; the journal keeps its current state.

    Rows of earlier reviews keep their date, so applying the same decisions again changes
    nothing. Decisions made outside a review (such as P15 D1) are never undone here. Unknown
    values or journals are reported as problems, and then nothing is changed.
    """
    problems: list[str] = []
    counts: Counter[str] = Counter()
    by_issn = {j.key: j for j in journals}
    wanted: dict[str, str] = {}
    for line, d in enumerate(decisions, start=2):
        decision = (d.get("decision") or "").strip().lower()
        if not decision:
            counts["undecided"] += 1
            continue
        if decision not in REVIEW_DECISIONS:
            problems.append(
                f"line {line} ({d.get('name', '')}): decision {decision!r}; "
                f"use {', '.join(REVIEW_DECISIONS)} or leave it blank"
            )
            continue
        if d.get("issn_l") not in by_issn:
            problems.append(f"line {line}: ISSN-L {d.get('issn_l')!r} is not in the journal list")
            continue
        wanted[d["issn_l"]] = decision
        counts[decision] += 1
    if problems:
        return list(journals), list(exclusions), counts, problems
    earlier = {e.source_id: e for e in exclusions if e.rule == REVIEW_RULE}
    rows: list[Exclusion] = []
    out: list[Journal] = []
    for j in journals:
        decision = wanted.get(j.key)
        by_review = j.tag_scope == "no" and j.tag_scope_reason.startswith(REVIEW_REASON)
        new = j
        if decision == "out_of_scope" and j.include == "yes" and j.tag_scope != "no":
            new = j.updated(tag_scope="no", tag_scope_reason=f"{REVIEW_REASON} {on}")
        elif decision in ("keep", "exclude") and by_review:
            new = j.updated(tag_scope="yes", tag_scope_reason="")
        source = j.openalex_source_id
        if source and (decision == "exclude" or (decision is None and source in earlier)):
            old = earlier.get(source)
            reason = old.reason if old else f"excluded by {REVIEW_REASON} {on}"
            rows.append(Exclusion("", source, REVIEW_RULE, reason))
        counts["journal rows changed"] += new != j
        out.append(new)
    merged = replace_rules(exclusions, rows, {REVIEW_RULE})
    counts["exclusion rows"] = len(rows)
    return out, merged, counts, problems
