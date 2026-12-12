"""Every column of every table of the release: its type, meaning, allowed values and license.

This one catalogue gives the release tables their Arrow schemas (``schema``), ``fields.csv``
(``rows``) and the field lists of the card. A column is added or renamed here, nowhere else.

Licenses (``LICENSES.md`` in the pack says the same):
- **CC0 1.0** for what comes from OpenAlex, and for the journal list's own columns, the
  exclusions and the harvest's bookkeeping (as ``docs/licenses.md`` records for the list).
- **CC BY 4.0** for what CommAtlas adds by its own work: the tags and how they were made, the
  language check, the gold set, the reliability table, ``fields.csv`` and ``codebook.csv``.
- **CC BY-NC 4.0** for SCImago's two fields in the SJR table (each journal's membership in the
  SJR 2025 "Communication" category and its quartile there, with the edition), by SCImago's
  permission of 2026-12-03: non-commercial use only, citing SCImago. The table's identifiers,
  copied from the journals table, stay CC0 1.0.
- **The row's own license** for an abstract's text: the license OpenAlex gives for the work's
  primary location, in the row's ``license`` column.
"""

from __future__ import annotations

from dataclasses import dataclass

import pyarrow as pa

CC0 = "CC0-1.0"
CC_BY = "CC-BY-4.0"
CC_BY_NC = "CC-BY-NC-4.0"
ROW_LICENSE = "the row's own license (its license column)"

#: The tables of the release; ``gold`` is built but off unless the maintainer switches it on,
#: ``changes`` comes with every version after the first, and ``sjr`` with every version from
#: 1.2.0 on.
TABLES = ("works", "abstracts", "journals", "exclusions", "reliability", "gold", "changes", "sjr")
TABLE_LICENSE = {
    "works": CC_BY + " (its OpenAlex fields CC0-1.0, marked per column)",
    "abstracts": "each row's own license (cc-by, cc-by-sa or public-domain); other columns CC0-1.0",
    "journals": CC0,
    "exclusions": CC0,
    "reliability": CC_BY,
    "gold": CC_BY,
    "changes": CC_BY + " (its OpenAlex fields CC0-1.0, marked per column)",
    "sjr": CC_BY_NC
    + " (its identifiers, copied from the journals table, CC0-1.0, marked per column)",
}
#: The SJR table's columns that hold SCImago's data (CC BY-NC 4.0); its other columns are the
#: journals table's identifiers (CC0 1.0).
SJR_FIELDS = ("in_sjr_communication", "sjr_quartile", "sjr_edition")
#: The quartiles the SJR table may hold, written once: the one text of the pack's files where a
#: quartile is written out (``fields.csv``'s allowed values of ``sjr_quartile``).
SJR_QUARTILES = ("Q1", "Q2", "Q3", "Q4")
SJR_QUARTILES_ALLOWED = ", ".join(SJR_QUARTILES)

#: The method flags released (codebook 1.0's flags that pass, and the merged flag).
RELEASED_FLAGS = (
    "method_survey",
    "method_experiment",
    "method_manual_content_analysis",
    "method_interviews_focus_groups",
    "method_ethnography_observation",
    "method_rhetorical_critical_textual",
    "method_meta_analysis_review",
    "method_existing_data",
)
#: The topics released, as present/absent columns, in the codebook's order.
RELEASED_TOPICS = (
    "political",
    "journalism",
    "health",
    "interpersonal",
    "organizational",
    "strategic",
    "technology",
    "intercultural_intergroup",
    "identity",
    "language_discourse",
    "rhetoric",
    "education",
    "children_youth",
    "popular_culture",
    "visual_film",
    "industries_policy",
    "history",
    "environment_science",
    "methods",
)
TOPIC_COLUMNS = tuple(f"topic_{t}" for t in RELEASED_TOPICS)
MAIN = ("primary_topic", "empirical", "primary_method")
#: The 30 tags of version 1: what ``results/release_tags_v1.json`` marks released.
RELEASED_TAGS = (*MAIN, *RELEASED_FLAGS, *TOPIC_COLUMNS)
#: The tags not released (the maintainer, 2026-11-25). They are columns of no release file.
NOT_RELEASED = (
    "method_computational",
    "method_secondary_archival",
    "method_case_study",
    "method_other",
    "topic_media_effects",
    "topic_global",
    "topic_theory_critique",
    "topic_other",
    "topic_not_communication",
)
#: Why a work has no tags, in this order (a work can have several reasons).
UNTAGGED_REASONS = (
    ("type_not_article_or_review", "its type is not article or review"),
    ("journal_out_of_tagging_scope", "its journal is harvested but out of the tagging scope"),
    ("not_english", "its tag_language is not English"),
    ("no_abstract", "OpenAlex has no abstract for it"),
    ("record_not_current", "OpenAlex merged, moved or deleted the record (record_status)"),
    (
        "tags_pending",
        "it is in the tagging population, but its tags (it is new, or its title or abstract "
        "changed) come in a later version, since the update's cost cap was reached",
    ),
)
#: What OpenAlex says of a record now (``record_status``).
RECORD_STATUSES = (
    ("current", "returned by the latest harvest of its months, or found by a lookup"),
    ("merged", "OpenAlex merged it into another record (merged_into)"),
    ("deleted", "OpenAlex no longer has the record"),
    ("moved", "OpenAlex now gives it another source, or a date before 2000"),
    ("not_checked", "not returned by the latest harvest of its months, and not looked up yet"),
)

#: The reasons for leaving the tagging population that keep a work's codes (the maintainer,
#: 2026-12-01): its abstract is gone, or its tag_language is no longer English.
KEPT_REASONS = ("not_english", "no_abstract")

#: What each hash column hashes, exactly (the card says the same).
HEX = "64 lower-case hexadecimal characters"
ABSTRACT_HASH = (
    "The SHA-256 of the abstract as rebuilt from OpenAlex's inverted index on the harvest date "
    "(each word at its position, the words joined by single spaces, the ends trimmed), encoded "
    f"in UTF-8, with no other normalization, as {HEX}. For an open-license work it is the "
    "hash of the abstracts table's abstract; rebuild_abstracts.py checks a fresh rebuild "
    "against it"
)
TITLE_HASH = (
    f"the SHA-256 of the title exactly as the works table's title holds it, in UTF-8, with no "
    f"normalization, as {HEX}"
)
NORMALIZATION = (
    "Unicode NFKC, then lower case, then every punctuation character (Unicode category P) "
    "replaced by a space, then runs of white space collapsed to one space and the ends trimmed"
)
TEXT_KEY = (
    "the text key: the SHA-256, as "
    + HEX
    + ", of the UTF-8 bytes of the work's normalized text, made in four steps: (1) the "
    "abstract (empty when there is none) is normalized: "
    + NORMALIZATION
    + "; (2) if its first word is abstract or summary, that word is dropped; (3) the text is "
    "'Title: ' + the title with its ends trimmed + two line breaks + 'Abstract: ' + that "
    "abstract, or 'Abstract: ' + that abstract alone when the title is empty; (4) the text is "
    "normalized as in (1)"
)
RELIACODE_JSON = (
    "written as JSON with sorted keys, no spaces, non-ASCII characters kept, and encoded in "
    "UTF-8. The same on every tagged work: equal values mean the same {what}"
)
CODEBOOK_HASH = (
    f"'sha256:' followed by the SHA-256, as {HEX}, of the object "
    '{"codebook": codebook 1.0 as JSON without its default values, '
    '"reliacode_codebook_hash": 1} (reliacode\'s Codebook.canonical_json()), '
    + RELIACODE_JSON.format(what="codebook")
)
PROMPT_HASH = (
    f"'sha256:' followed by the SHA-256, as {HEX}, of the object "
    '{"reliacode_prompt": the recipe version, "recipe": "per_unit", "system": the system '
    'text, "user": the user template, "retry": the retry template, "json_schema": the '
    "answer's JSON schema, \"rules\": [[each rule's text, [its variables]], …]} "
    "(reliacode's build_unit_prompt), " + RELIACODE_JSON.format(what="prompt")
)

FLAG = "1 = present, 0 = absent"
EMPTY_UNTAGGED = "the work is not tagged (see tagged and untagged_reasons)"
LIST = pa.list_(pa.string())


@dataclass(frozen=True)
class Field:
    name: str
    type: pa.DataType
    license: str
    meaning: str
    allowed: str = ""
    empty: str = ""

    @property
    def type_label(self) -> str:
        if pa.types.is_list(self.type):
            return "list of strings (joined with '; ' in the CSV files)"
        if self.type == pa.int8():
            return "integer, 0 or 1"
        if pa.types.is_integer(self.type):
            return "integer"
        if pa.types.is_floating(self.type):
            return "number"
        if pa.types.is_date(self.type):
            return "date, YYYY-MM-DD"
        return "string"


def _f(name: str, t: pa.DataType, lic: str, meaning: str, allowed: str = "", empty: str = ""):
    return Field(name, t, lic, meaning, allowed, empty)


S = pa.string()
I8 = pa.int8()
F = pa.float64()

_WORK_OPENALEX = [
    _f("id", S, CC0, "The OpenAlex work id (W…), the record's key. Each id appears once"),
    _f("doi", S, CC0, "The DOI, without https://doi.org/", empty="OpenAlex has no DOI"),
    _f("title", S, CC0, "The title, as OpenAlex gives it", empty="OpenAlex has no title"),
    _f("publication_date", pa.date32(), CC0, "The publication date; may be the issue date"),
    _f("publication_year", pa.int16(), CC0, "The publication year", "2000 to 2026"),
    _f(
        "type",
        S,
        CC0,
        "OpenAlex's work type",
        "article, review, book-review, editorial, paratext, erratum, letter, retraction, other …",
    ),
    _f(
        "language",
        S,
        CC0,
        "The language OpenAlex declares (ISO 639-1); sometimes wrong",
        empty="OpenAlex declares none",
    ),
]
_WORK_LANGUAGE = [
    _f(
        "tag_language",
        S,
        CC_BY,
        "The language the tagging scope uses: the declared one, or the abstract's language "
        "where CommAtlas's two-method check is sure the work's English status differs. A "
        "not-English abstract is named only for a language OpenAlex declares for at least 100 "
        "in-scope articles and reviews with an abstract, and is und otherwise",
        "ISO 639-1 codes, und",
        "no language declared or detected",
    ),
    _f(
        "language_source",
        S,
        CC_BY,
        "Where tag_language comes from",
        "declared, detected",
    ),
]
_WORK_SOURCE = [
    _f("source_id", S, CC0, "The OpenAlex source (S…) of the work's primary location"),
    _f("source_name", S, CC0, "The source's display name, as OpenAlex gives it"),
    _f("source_issn_l", S, CC0, "The source's linking ISSN", empty="OpenAlex gives none"),
    _f(
        "journal_key",
        S,
        CC0,
        "The journals table's row the work was harvested under: its ISSN-L, or its OpenAlex "
        "source id for the three journals harvested by source id. Join works to journals on it",
    ),
    _f(
        "journal_issn_l",
        S,
        CC0,
        "The ISSN-L of that journals row",
        empty="the journal is harvested by source id",
    ),
    _f(
        "journal_origin",
        S,
        CC0,
        "Why the journal is on the list (see the journals table's inclusion_reason)",
        "seed, aejmc_division, former_title, sjr",
    ),
    _f(
        "journal_tag_scope",
        S,
        CC0,
        "Whether the journal's works are tagged",
        "yes, no",
    ),
    _f("author_count", pa.int32(), CC0, "The number of authorships"),
    _f(
        "author_ids",
        LIST,
        CC0,
        "The OpenAlex author ids (A…), in authorship order, as OpenAlex gives them",
        empty="no authorship listed",
    ),
    _f(
        "author_names",
        LIST,
        CC0,
        "The authors' display names, in the same order, as OpenAlex gives them. Nothing else "
        "about authors is recorded or inferred",
        empty="no authorship listed",
    ),
    _f(
        "institution_countries",
        LIST,
        CC0,
        "The countries of the authors' listed institutions, each once, in order. Places of "
        "work, not nationalities",
        "ISO 3166-1 alpha-2 codes",
        "none listed",
    ),
    _f("openalex_topic_id", S, CC0, "OpenAlex's primary topic id (T…)", empty="none assigned"),
    _f("openalex_topic", S, CC0, "OpenAlex's primary topic", empty="none assigned"),
    _f("openalex_subfield_id", S, CC0, "Its subfield id", empty="none assigned"),
    _f("openalex_subfield", S, CC0, "Its subfield (Communication is 3315)", empty="none assigned"),
    _f("openalex_field_id", S, CC0, "Its field id", empty="none assigned"),
    _f("openalex_field", S, CC0, "Its field", empty="none assigned"),
    _f("cited_by_count", pa.int32(), CC0, "Citations, as of the harvest date"),
    _f("is_oa", I8, CC0, "Open access, from OpenAlex's open_access", "1 = yes, 0 = no"),
    _f("oa_status", S, CC0, "OpenAlex's open-access status", "gold, green, hybrid, bronze, …"),
    _f(
        "best_oa_license",
        S,
        CC0,
        "The license OpenAlex gives for the best open-access location",
        empty="none given",
    ),
    _f(
        "primary_license",
        S,
        CC0,
        "The license OpenAlex gives for the primary location (the version of record)",
        empty="none given",
    ),
    _f(
        "license_group",
        S,
        CC0,
        "open when primary_license is cc-by, cc-by-sa, cc0 or public-domain, else not_open. "
        "Only open works' abstracts ship (the abstracts table)",
        "open, not_open",
    ),
    _f("landing_page_url", S, CC0, "The primary location's landing page", empty="none given"),
    _f("has_abstract", I8, CC0, "OpenAlex has an abstract for it", "1 = yes, 0 = no"),
    _f("abstract_sha256", S, CC0, ABSTRACT_HASH, HEX, "no abstract"),
    _f("updated_date", S, CC0, "When OpenAlex last changed the record"),
    _f("harvest_run_id", S, CC0, "The harvest run the record came from"),
    _f(
        "harvest_date",
        pa.date32(),
        CC0,
        "The date (UTC) of the harvest or lookup the record came from",
        "2026-11-11 or later",
    ),
    _f(
        "record_status",
        S,
        CC0,
        "What OpenAlex says of the record now: "
        + "; ".join(f"{code} ({text})" for code, text in RECORD_STATUSES)
        + ". A record that is not current stays in the table, flagged; nothing is deleted",
        ", ".join(code for code, _ in RECORD_STATUSES),
    ),
    _f(
        "merged_into",
        S,
        CC0,
        "The OpenAlex work id this record was merged into",
        empty="the record is not merged",
    ),
]
_WORK_TAGS = [
    _f(
        "tagged",
        I8,
        CC_BY,
        "The work has CommAtlas tags: an article or review, in a journal in the tagging scope, "
        "English by tag_language, with an abstract, whose record is current; or a work tagged "
        "in an earlier version that has since lost only its abstract or its English "
        "tag_language, which keeps its codes (codes_kept_reasons)",
        "1 = tagged, 0 = not tagged",
    ),
    _f(
        "untagged_reasons",
        LIST,
        CC_BY,
        "Why a work is not tagged, every reason that applies, in this order: "
        + "; ".join(f"{code} ({text})" for code, text in UNTAGGED_REASONS),
        ", ".join(code for code, _ in UNTAGGED_REASONS),
        "the work is tagged",
    ),
    _f(
        "codes_from_version",
        S,
        CC_BY,
        "The version whose release first carried the work's codes. For a work whose codes are "
        "kept (codes_kept_reasons), the last version in which it was in the tagging population",
        "1.0.0 or a later version",
        EMPTY_UNTAGGED,
    ),
    _f(
        "codes_kept_reasons",
        LIST,
        CC_BY,
        "For a work tagged in an earlier version that has since left the tagging population "
        "only because OpenAlex no longer has its abstract, or its tag_language is no longer "
        "English: those reasons. It keeps the codes it had, made from the title and abstract it "
        "had then (codes_from_version); the changes table records the change",
        ", ".join(KEPT_REASONS),
        "the codes were made for the work's current title and abstract, or it is not tagged",
    ),
    _f(
        "primary_topic",
        S,
        CC_BY,
        "CommAtlas's main topic (codebook 1.0; codebook.csv). Not OpenAlex's topic",
        "the codebook's 24 topic codes",
        EMPTY_UNTAGGED,
    ),
    _f("empirical", S, CC_BY, "Empirical or not", "empirical, not_empirical", EMPTY_UNTAGGED),
    _f(
        "primary_method",
        S,
        CC_BY,
        "The main method",
        "the codebook's 13 method codes",
        EMPTY_UNTAGGED,
    ),
    *[
        _f(name, I8, CC_BY, "A method flag (codebook.csv)", FLAG, EMPTY_UNTAGGED)
        for name in RELEASED_FLAGS
    ],
    *[
        _f(
            name,
            I8,
            CC_BY,
            f"The topic {name.removeprefix('topic_')} is the main topic or a secondary topic",
            FLAG,
            EMPTY_UNTAGGED,
        )
        for name in TOPIC_COLUMNS
    ],
    _f(
        "in_gold_set",
        I8,
        CC_BY,
        "The work is one of the 294 gold-set works both human coders coded",
        "1 = yes, 0 = no",
    ),
    _f("tag_model", S, CC_BY, "The model that made the tags", "claude-haiku-5-5", EMPTY_UNTAGGED),
    _f(
        "tag_model_license",
        S,
        CC_BY,
        "The terms the model was used under",
        "Anthropic commercial terms",
        EMPTY_UNTAGGED,
    ),
    _f(
        "tag_provenance",
        S,
        CC_BY,
        "A model's output on a work no person reviewed; its validity is the tag's score on the "
        "gold set (the reliability table)",
        "llm_generated_unreviewed",
        EMPTY_UNTAGGED,
    ),
    _f(
        "codebook_hash",
        S,
        CC_BY,
        "The content hash of codebook 1.0: " + CODEBOOK_HASH,
        empty=EMPTY_UNTAGGED,
    ),
    _f(
        "unit_prompt_hash",
        S,
        CC_BY,
        "The hash of the frozen prompt (one call per work, with the codebook's rules): "
        + PROMPT_HASH,
        empty=EMPTY_UNTAGGED,
    ),
    _f(
        "tag_run_id",
        S,
        CC_BY,
        "The tagging run: a slice of the population run of version 1.0.0, or of a monthly "
        "update's run",
        empty=EMPTY_UNTAGGED,
    ),
    _f("tagged_utc", S, CC_BY, "When the answer was returned (UTC)", empty=EMPTY_UNTAGGED),
]

_ABSTRACTS = [
    _f("id", S, CC0, "The OpenAlex work id; joins to works.id"),
    _f("doi", S, CC0, "The DOI", empty="OpenAlex has no DOI"),
    _f("title", S, CC0, "The title, as OpenAlex gives it", empty="OpenAlex has no title"),
    _f(
        "authors",
        LIST,
        CC0,
        "The authors' display names, in order, as OpenAlex gives them",
        empty="none listed",
    ),
    _f("source_name", S, CC0, "The journal, as OpenAlex names the source"),
    _f("publication_year", pa.int16(), CC0, "The publication year"),
    _f("landing_page_url", S, CC0, "The primary location's landing page", empty="none given"),
    _f(
        "license",
        S,
        CC0,
        "The abstract's license, as OpenAlex gives it for the primary location. It applies to "
        "this row's abstract; cc-by-sa rows keep their share-alike terms",
        "cc-by, cc-by-sa, public-domain",
    ),
    _f(
        "abstract",
        S,
        ROW_LICENSE,
        "The abstract, rebuilt from OpenAlex's inverted index (words at their positions, "
        "joined by single spaces): the spacing and formatting may differ from the original",
    ),
    _f(
        "abstract_sha256",
        S,
        CC0,
        "The SHA-256 of this row's abstract, encoded in UTF-8, with no normalization, as "
        + HEX
        + "; equals works.abstract_sha256",
        HEX,
    ),
]

_JOURNALS = [
    _f("name", S, CC0, "The journal's current title"),
    _f(
        "journal_key",
        S,
        CC0,
        "The ISSN-L, or the OpenAlex source id for a journal harvested by source id; joins to "
        "works.journal_key",
        empty="an excluded journal with neither",
    ),
    _f("issn_l", S, CC0, "The linking ISSN, as OpenAlex gives it", empty="none"),
    _f("issns", LIST, CC0, "Every ISSN", empty="none known"),
    _f("openalex_source_id", S, CC0, "The OpenAlex source (S…)", empty="none found"),
    _f("publisher", S, CC0, "The current publisher", empty="unknown"),
    _f(
        "association", S, CC0, "The scholarly association, for the seeds", "ICA, NCA, AEJMC", "none"
    ),
    _f(
        "origin",
        S,
        CC0,
        "Why the row is listed",
        "seed, aejmc_division, former_title, sjr, topic_share",
    ),
    _f("include", S, CC0, "Whether its works are harvested", "yes, no"),
    _f(
        "tag_scope",
        S,
        CC0,
        "For an included journal, whether its works are tagged",
        "yes, no",
        "the journal is not included",
    ),
    _f(
        "tag_scope_reason",
        S,
        CC0,
        "Why an included journal is out of the tagging scope",
        empty="it is in the scope, or not included",
    ),
    _f(
        "harvest_by",
        S,
        CC0,
        "source_id: harvested by its OpenAlex source id, since the source lists no ISSN",
        "source_id",
        "harvested by its ISSNs",
    ),
    _f(
        "inclusion_reason",
        S,
        CC0,
        "Why the journal is on the list, or why it is not included; sjr rows cite SCImago",
    ),
]

_EXCLUSIONS = [
    _f("id", S, CC0, "The OpenAlex work id of an excluded work; it is in no other table"),
    _f("rule", S, CC0, "The exclusion rule", "jmle_before_2009, jmle_not_journal_item"),
    _f("reason", S, CC0, "Why the rule excludes it"),
]

_RELIABILITY = [
    _f("tag", S, CC_BY, "The tag (a works column, or a tag not released)"),
    _f(
        "kind",
        S,
        CC_BY,
        "What kind of tag it is",
        "variable, diagnostic, flag, topic, merged flag",
    ),
    _f("released", I8, CC_BY, "It is a column of version 1", "1 = released, 0 = not released"),
    _f("works", pa.int32(), CC_BY, "Gold works scored (the agreed cells)"),
    _f("percent_agreement", F, CC_BY, "The model's agreement with the gold codes, in percent"),
    _f(
        "alpha",
        F,
        CC_BY,
        "Krippendorff's alpha against the gold codes",
        empty="not validated (fewer than 5 works marked present)",
    ),
    _f("alpha_low", F, CC_BY, "The bootstrap 95% interval's lower end", empty="no interval"),
    _f("alpha_high", F, CC_BY, "Its upper end", empty="no interval"),
    _f("kappa", F, CC_BY, "Cohen's kappa against the gold codes", empty="not computed"),
    _f(
        "present_gold",
        pa.int32(),
        CC_BY,
        "Gold works marked present, for a flag or topic",
        empty="a variable",
    ),
    _f("present_model", pa.int32(), CC_BY, "Works the model marked present", empty="a variable"),
    _f("verdict", S, CC_BY, "The verdict by the validation plan (bar: alpha 0.70)"),
    _f("reason", S, CC_BY, "Why it is released or not"),
    _f(
        "repeat_percent_same",
        F,
        CC_BY,
        "Repeatability: the same model and set-up twice on the 294 gold works (the gold run "
        "and the population run), in percent of works with the same code",
    ),
    _f("repeat_alpha", F, CC_BY, "Repeatability as Krippendorff's alpha", empty="no alpha"),
    _f("repeat_alpha_low", F, CC_BY, "Its interval's lower end", empty="no interval"),
    _f("repeat_alpha_high", F, CC_BY, "Its upper end", empty="no interval"),
]

_GOLD = [
    _f("id", S, CC0, "The OpenAlex work id; joins to works.id (in_gold_set = 1)"),
    *[
        Field(
            f.name,
            f.type,
            CC_BY,
            "The two human coders' agreed code (codebook 1.0)",
            f.allowed,
            "the two coders differ on this cell",
        )
        for f in _WORK_TAGS
        if f.name in RELEASED_TAGS
    ],
]

#: The kinds of change of the changes table, with what their detail and values hold.
CHANGE_KINDS = (
    ("new", "a work the previous version did not have"),
    (
        "field",
        "a field that decides the tagging population changed (detail: type, language, "
        "tag_language, journal_key or excluded; old_value and new_value: its values)",
    ),
    (
        "title",
        "the title changed (detail: formatting, word_order, different_words, added or removed; "
        f"old_value and new_value: {TITLE_HASH})",
    ),
    (
        "abstract",
        "the abstract changed (detail as for title; old_value and new_value: the abstract_sha256 "
        "of each)",
    ),
    (
        "not_returned",
        "the harvest of its months did not return the work (detail: its record_status, or found "
        "when a lookup found it and its row was read again)",
    ),
    (
        "retagged",
        "the text the model reads changed in substance (more than formatting or a heading word "
        "at the start of the abstract), so the work was tagged again (old_value and new_value: "
        f"{TEXT_KEY}; the old codes beside)",
    ),
    (
        "untagged",
        "a work tagged in the previous version has no tags in this one (detail: its "
        "untagged_reasons; the old codes beside). A work that lost only its abstract or its "
        "English tag_language keeps its codes instead, and has no such row",
    ),
)
_OLD = "The previous version's code, for a retagged or untagged row"
_CHANGES = [
    _f("id", S, CC0, "The OpenAlex work id; joins to works.id (or exclusions.id)"),
    _f("version", S, CC0, "The version whose update found the change"),
    _f("previous_version", S, CC0, "The version it was compared with"),
    _f(
        "kind",
        S,
        CC0,
        "The kind of change: " + "; ".join(f"{code}: {text}" for code, text in CHANGE_KINDS),
        ", ".join(code for code, _ in CHANGE_KINDS),
    ),
    _f("detail", S, CC0, "What changed, by kind (see kind)", empty="the kind needs none"),
    _f("old_value", S, CC0, "The value before, by kind (see kind)", empty="none, or not needed"),
    _f("new_value", S, CC0, "The value after, by kind (see kind)", empty="none, or not needed"),
    _f(
        "words_added",
        pa.int32(),
        CC0,
        "For a title or abstract of detail different_words: the words the new text has and the "
        "old one does not (after the normalization of formatting), counted with repeats",
        empty="another kind or detail",
    ),
    _f(
        "words_removed",
        pa.int32(),
        CC0,
        "The same, for the words the old text has and the new one does not",
        empty="another kind or detail",
    ),
    _f(
        "merged_into",
        S,
        CC0,
        "For a merged record: the work it was merged into",
        empty="not merged",
    ),
    _f("old_tag_run_id", S, CC_BY, "The tagging run of the old codes", empty="no old codes"),
    _f("old_tagged_utc", S, CC_BY, "When the old codes were made (UTC)", empty="no old codes"),
    *[
        Field(f"old_{f.name}", f.type, CC_BY, _OLD, f.allowed, "no old codes")
        for f in _WORK_TAGS
        if f.name in RELEASED_TAGS
    ],
]

_SJR = [
    _f("name", S, CC0, "The journal's current title, as in the journals table"),
    _f(
        "journal_key",
        S,
        CC0,
        "As in the journals table; joins to journals.journal_key and works.journal_key",
        empty="an excluded journal with neither an ISSN-L nor an OpenAlex source",
    ),
    _f(
        "openalex_source_id",
        S,
        CC0,
        "The OpenAlex source (S…), as in the journals table",
        empty="none found",
    ),
    _f("issn_l", S, CC0, "The linking ISSN, as in the journals table", empty="none"),
    _f(
        "in_sjr_communication",
        I8,
        CC_BY_NC,
        'Whether the journal is in the SCImago Journal Rank (SJR) 2025 "Communication" subject '
        "category: SCImago's data, by its permission, for non-commercial use, citing SCImago",
        "1 = yes, 0 = no",
    ),
    _f(
        "sjr_quartile",
        S,
        CC_BY_NC,
        "The journal's 2025 quartile in the SJR Communication category, as SCImago gives it",
        SJR_QUARTILES_ALLOWED,
        "the journal is not in the category, or SCImago gives it no quartile",
    ),
    _f(
        "sjr_edition",
        S,
        CC_BY_NC,
        "The SJR edition the membership and the quartile come from (every row: the 2025 one)",
        "2025",
    ),
]

CATALOGUE: dict[str, list[Field]] = {
    "works": [*_WORK_OPENALEX, *_WORK_LANGUAGE, *_WORK_SOURCE, *_WORK_TAGS],
    "abstracts": _ABSTRACTS,
    "journals": _JOURNALS,
    "exclusions": _EXCLUSIONS,
    "reliability": _RELIABILITY,
    "gold": _GOLD,
    "changes": _CHANGES,
    "sjr": _SJR,
}


def schema(table: str) -> pa.Schema:
    """The Arrow schema of a release table, in the catalogue's column order."""
    return pa.schema([(f.name, f.type) for f in CATALOGUE[table]])


def names(table: str) -> list[str]:
    return [f.name for f in CATALOGUE[table]]


FIELDS_COLUMNS = [
    "table",
    "column",
    "position",
    "type",
    "meaning",
    "allowed_values",
    "empty_means",
    "license",
]


def rows(tables: tuple[str, ...] = TABLES) -> list[dict[str, str]]:
    """``fields.csv``: one row per column of every table."""
    out = []
    for table in tables:
        for i, f in enumerate(CATALOGUE[table], 1):
            out.append(
                {
                    "table": table,
                    "column": f.name,
                    "position": str(i),
                    "type": f.type_label,
                    "meaning": f.meaning,
                    "allowed_values": f.allowed,
                    "empty_means": f.empty,
                    "license": f.license,
                }
            )
    return out
