# CommAtlas data card (draft)

**DRAFT, 2026-11-11 (S1; updated in S2).** Nothing has been released. This card becomes the
Hugging Face dataset card at the S5 release. Open decisions are marked **Decision**.

## Summary
CommAtlas is the bibliographic record of works published in a reviewed list of
communication journals ([journal-list.md](journal-list.md)), taken from
[OpenAlex](https://openalex.org) and updated monthly. To each research work it adds topic and
method tags that are checked against human coding. It is meant for meta-science on the field:
what communication research studies, how it studies it, and how both change over time.

- **Unit:** one work (an OpenAlex work: an article, review, editorial and so on).
- **Journals:** the `include=yes` rows of `data/journals.csv`:
  - the 22 journals of ICA, NCA and AEJMC
  - the AEJMC division journals that are in OpenAlex
  - two former titles of seed journals
  - every journal in the SCImago (SJR) "Communication" subject category, all quartiles, latest
    edition (decision D2)
- **Period and types (decision D5):**
  - Works published from **2000-01-01** onward.
  - **Every work type is harvested** and kept in the records: articles, reviews, book
    reviews, editorials, errata, paratext and so on.
  - The topic and method **tags cover articles and reviews only**.
- **Update (decision D8):** monthly. OpenAlex's change-tracking filters need a paid plan, so
  each month re-pulls the last 24 months by publication date and diffs them against the
  previous release. A full re-pull through the API runs once a year. No snapshot is
  downloaded ([roadmap](roadmap.md)).

## Contents after the S2 harvest (2026-11-11)
These are the local, unreleased numbers. They cover works published from 2000-01-01 to
2026-11-11 in the 488 included journals, harvested on 2026-11-11.

| | Works |
|---|---|
| **All works** (one row per OpenAlex id; no id came from two journals) | **351,907** |
| From SJR journals / seeds / AEJMC division journals / former titles | 324,106 / 19,535 / 7,925 / 341 |
| By SJR quartile: Q1 / Q2 / Q3 / Q4 / no quartile | 144,300 / 89,325 / 64,909 / 48,080 / 5,293 |
| **Articles and reviews (the tagging scope, D5)** | **293,218** (291,695 articles, 1,523 reviews) |
| Book reviews / paratext / editorials / conference papers / errata / other types | 33,262 / 10,154 / 9,251 / 3,199 / 1,139 / 1,684 |

**Abstracts.** 282,169 works (80.2%) have an abstract in OpenAlex. Coverage rises from 59%
(2000) to 89% (2025):

| Years | 2000 | 2005 | 2010 | 2015 | 2020 | 2025 |
|---|---|---|---|---|---|---|
| Works with an abstract | 59% | 67% | 76% | 81% | 85% | 89% |

253,670 articles and reviews (86.5%) have one.

**Licenses (D4), by the best open-access location's license.**

| Group | Licenses (OpenAlex's strings) | Works | Share |
|---|---|---|---|
| Open: abstract text may ship | `cc-by` 55,428, `cc-by-sa` 3,019, `public-domain` 1,024 | 59,471 | 16.9% |
| Not open: IDs, metadata, tags and the rebuild script only | `cc-by-nc-nd` 31,550, `cc-by-nc` 20,033, `other-oa` 7,564, `cc-by-nc-sa` 5,746, `cc-by-nd` 1,771 | 66,664 | 18.9% |
| Not open: no license | (none) | 225,772 | 64.2% |

- **By the primary location's license**, the stricter reading, 56,499 works (16.1%) are open.
- **In the tagging scope**, 50,468 articles and reviews have an abstract under an open
  license. That is the number of abstracts the release could ship.
- OpenAlex gives no `cc0` string; CC0 works appear as `public-domain`.

**Declared languages.** There are 68 of them:

| Language | Works | Share |
|---|---|---|
| English | 301,941 | 85.8% |
| Spanish | 23,265 | 6.6% |
| Portuguese | 9,353 | 2.7% |
| French | 4,589 | |
| German | 3,410 | |
| None declared | 1,740 | |

A seeded sample of 50 articles and reviews is in `data/interim/language_check.csv`, waiting to
be checked by hand. It is stratified by declared language (English, Spanish, Portuguese,
French, and the rest pooled) and by decade.

## What each record holds

### From OpenAlex (CC0)
These are the columns of the S2 normalized table (`data/interim/works.parquet`, local only).

| Field | Notes |
|---|---|
| `id` | OpenAlex work id, `W…`, the record's key. Works are de-duplicated on it |
| `doi` | Without the `https://doi.org/` prefix, when OpenAlex has one |
| `title` | As OpenAlex gives it |
| `publication_date`, `publication_year` | `publication_date` may be the issue date |
| `type` | article, review, book-review, editorial, paratext, erratum, letter, retraction, other |
| `language` | As OpenAlex declares it. It is sometimes wrong: a JASIST 2025 study found 14.7% of hand-checked works were not in the declared language, so CommAtlas checks a seeded, stratified sample of 50 by hand (`data/interim/language_check.csv`) |
| `source_id`, `source_name`, `source_issn_l` | The OpenAlex source of the work's primary location |
| `journal_issn_l`, `journal_origin`, `journal_sjr_quartile` | The `journals.csv` row the work was harvested under: its ISSN-L, why the journal is listed (seed, aejmc_division, former_title or sjr) and its quartile in the SJR Communication category |
| `author_count`, `author_ids`, `author_names` | For each author, in order: the OpenAlex author id and the display name, **as OpenAlex gives them**. Nothing more about authors; see the rule below |
| `institution_countries` | The countries OpenAlex lists for the authors' institutions (`authorships[].countries`), each once, in order. These are places of work, not nationalities |
| `primary_topic_id`, `primary_topic`, `primary_subfield_id`, `primary_subfield` | OpenAlex's primary topic and its subfield |
| `cited_by_count` | As of the harvest date |
| `is_oa`, `oa_status` | From OpenAlex's `open_access` |
| `best_oa_license`, `primary_license` | The licenses OpenAlex gives for the best open-access location and for the primary location |
| `license_group` | `open` when `best_oa_license` is CC BY, CC BY-SA, CC0 or public domain, else `not_open` (decision D4) |
| `has_abstract`, `abstract`, `abstract_sha256` | The abstract rebuilt from OpenAlex's inverted index, and its SHA-256. Released only under the policy below |
| `updated_date`, `harvest_run_id` | When OpenAlex last changed the record, and the harvest run it came from |

The raw harvest keeps every field of every OpenAlex record, as gzip JSONL on the data drive,
so later releases can add fields without a new download:
- `biblio` (volume, issue and pages)
- ORCIDs and institution ids
- `topics` and `referenced_works`
- `is_retracted`

### Added by CommAtlas (CC BY 4.0)
| Field | Notes |
|---|---|
| `topic_tags` | Labels from the CommAtlas codebook (S3), for articles and reviews. Each tag records `provenance` (`human_written`, `llm_drafted_human_edited` or `llm_drafted_human_validated`), the model name and license when a model was involved, and the prompt and codebook versions |
| `method_tags` | Same structure: for example survey, experiment, content analysis, interviews, computational |
| `in_gold_set` | Whether the work is in the human-coded gold set (S3) |
| `harvest` | Harvest run id, harvest date, and the CommAtlas version |

A separate **reliability table** gives, for each tag, Krippendorff's alpha against the gold
set and the PPI-corrected prevalence (via reliacode). A tag below alpha 0.70 is not released.

## Licenses
| Part | License |
|---|---|
| OpenAlex metadata (every field in the first table except the abstract) | **CC0 1.0** (OpenAlex releases all of its data under CC0) |
| CommAtlas tags, the reliability table, the codebook, this card | **CC BY 4.0** |
| CommAtlas software | Apache-2.0 |
| Abstract text | **Not CC0 and not ours.** Abstracts are usually the copyright of the publisher or the authors, which is why OpenAlex "does not ship plaintext abstracts for legal reasons" and gives only an inverted index |

See [licenses.md](licenses.md) for the details, including the SJR columns of the journal list.

**Decision (model license, D6), pending until S4.** The released tags are planned to come
from an Apache-2.0 model on Kaggle, with Claude Haiku as a second coder for agreement. S4
decides from gold-set reliability, and records the choice in [licenses.md](licenses.md).

## Abstracts (decision D4: options A and C combined)
Abstracts are the richest input for tagging and the most useful field for readers, but they
are the one part of the record that is not openly licensed. The release therefore splits
works into two groups:

| Works | What the release ships |
|---|---|
| License CC BY, CC BY-SA, CC0 or public domain (`license_group = open`) | The abstract text (A) |
| Every other work, including NC and ND licenses and works without a license | IDs, metadata, tags and `abstract_sha256`, but no abstract text. A rebuild script (C, S5) fetches each record from OpenAlex, rebuilds the abstract from the inverted index, and compares it with the released hash, so a user can see which abstracts changed after tagging |

- **Kept locally either way.** Abstracts are kept locally for tagging, in the normalized
  table, which is never committed.
- **Which license.** The license is the best open-access location's. The table also keeps
  the primary location's license, so the stricter reading can be applied if a publisher
  objects.

The S1 comparison that led to this choice is below.

| | A. Store abstracts | B. IDs and derived tags only | C. Ship a rebuild script |
|---|---|---|---|
| Ease for users | Best: one download | Users who need the text must fetch it themselves | One extra command, which needs a free OpenAlex key |
| Legal risk | Highest: redistributing copyrighted text | Lowest | Low: CommAtlas redistributes no text |
| Reproducibility of tags | Best | Weaker: OpenAlex can change or drop an abstract | Good with a SHA-256 of each tagged abstract |

## Authors: what CommAtlas never does
- **Authors' race, ethnicity, gender, sex, religion, nationality or any other personal
  attribute is never inferred**: not from names, photos, affiliations or text, not by a
  model, and not by a lookup service.
- Records carry only what OpenAlex publishes about authorships: author ids, display names,
  and the countries of the listed institutions. There are no derived person-level fields.
- A study that needs author demographics has to use self-reported data, collected with
  consent. That is outside this dataset.
- Author disambiguation is OpenAlex's. Corrections go to OpenAlex, and the monthly update
  picks them up.

## Known limitations
- **Coverage** follows OpenAlex's primary location. A work whose primary location is a
  repository copy rather than the journal can be missed.
- **Topic classification:** OpenAlex assigns one primary topic per work, and much
  communication research lands outside its "Communication" subfield. For example, the Journal
  of Communication's share since 2000 is 48%.
- **The journal list follows SJR's category**, which itself follows Scopus coverage. A
  journal outside Scopus, or one that Scopus files under another category, is listed only if
  it is a seed, a division journal or a former title.
- **Publisher names** in OpenAlex are sometimes out of date; `journals.csv` keeps the current
  publisher.
- **Declared language** is sometimes wrong (see above).
- **Abstract coverage** varies by year and publisher, and the open-license share decides how
  many abstracts the release can ship.
- **Counts drift:** OpenAlex changes daily, so each release records its harvest dates.

## Ethics
- No human subjects; all data is published bibliographic metadata.
- The topic and method tags describe works, not people.
