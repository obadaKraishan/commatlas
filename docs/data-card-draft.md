# CommAtlas data card (draft)

**DRAFT, 2026-11-11 (S1).** Nothing has been released. This card becomes the Hugging Face
dataset card at the S5 release. Open decisions are marked **Decision**.

## Summary
CommAtlas is the bibliographic record of works published in a reviewed list of
communication journals ([journal-list.md](journal-list.md)), taken from
[OpenAlex](https://openalex.org) and updated monthly. To each research work it adds topic and
method tags that are checked against human coding. It is meant for meta-science on the field:
what communication research studies, how it studies it, and how both change over time.

- **Unit:** one work (an OpenAlex work: an article, review, editorial and so on).
- **Scope (proposed):** works whose primary location is an `include=yes` journal, published
  from 2000-01-01. The seed list alone is about 19,500 works ([backfill-estimate.md](backfill-estimate.md)).
- **Update:** monthly. OpenAlex's change-tracking filters (`from_updated_date` and similar) need
  a paid plan, so the update re-pulls a recent publication-date window and diffs it against the
  previous release. The free quarterly snapshot can serve as a full refresh.

## What each record will hold

### From OpenAlex (CC0)
| Field | Notes |
|---|---|
| `openalex_id` | `W…`, the record's key |
| `doi` | When OpenAlex has one |
| `title` | As OpenAlex gives it |
| `publication_year`, `publication_date` | `publication_date` may be the issue date |
| `type` | article, review, book-review, editorial, paratext, erratum, letter, retraction, other |
| `language` | As OpenAlex declares it. It is sometimes wrong: a JASIST 2025 study found 14.7% of hand-checked works were not in the declared language, so CommAtlas checks a sample (roadmap) |
| `source` | OpenAlex source id, ISSN-L, journal name, and the association from `journals.csv` |
| `biblio` | Volume, issue, first and last page |
| `authorships` | For each author: position, OpenAlex author id, display name as printed, ORCID when present, and the listed institutions (OpenAlex ids, names, country codes). **Nothing more about authors**; see the rule below |
| `primary_topic`, `topics` | OpenAlex's topic, subfield, field and domain, with scores |
| `open_access` | `is_oa`, `oa_status`, and the license of the primary location |
| `cited_by_count` | With the date of the snapshot it was read in |
| `referenced_works_count` | The number of references (the list itself is optional) |
| `is_retracted` | From OpenAlex |
| `abstract` | **Depends on the abstract decision below** |
| `openalex_updated_date` | The date OpenAlex last changed the record |

### Added by CommAtlas (CC BY 4.0)
| Field | Notes |
|---|---|
| `topic_tags` | Labels from the CommAtlas codebook (S3). Each tag records `provenance` (`human_written`, `llm_drafted_human_edited` or `llm_drafted_human_validated`), the model name and license when a model was involved, and the prompt and codebook versions |
| `method_tags` | Same structure: for example survey, experiment, content analysis, interviews, computational |
| `in_gold_set` | Whether the work is in the human-coded gold set (S3) |
| `harvest` | Harvest run id, harvest date, and the CommAtlas version |

A separate **reliability table** gives, for each tag, Krippendorff's alpha against the gold
set and the PPI-corrected prevalence (via reliacode). A tag below alpha 0.70 is not released.

## Licenses
| Part | License |
|---|---|
| OpenAlex metadata (every field in the first table) | **CC0 1.0** (OpenAlex releases all of its data under CC0) |
| CommAtlas tags, the reliability table, the codebook, this card | **CC BY 4.0** |
| CommAtlas software | Apache-2.0 |
| Abstract text, if it is shipped | **Not CC0 and not ours.** Abstracts are usually the copyright of the publisher or the authors, which is why OpenAlex "does not ship plaintext abstracts for legal reasons" and gives only an inverted index |

**Decision (model license).** The hub rule is that published outputs use Apache-2.0 or MIT
models unless `docs/licenses.md` says otherwise, but the roadmap plans the tagging pass with
Claude Haiku via the Batch API. Before S4, either:
- `docs/licenses.md` records that exception (Anthropic's terms let the customer use the
  outputs), or
- the release tags come from an Apache-2.0 model on Kaggle, with Haiku as a second opinion.

## The abstract question
Abstracts are the richest input for tagging and the most useful field for readers, but they
are the one part of the record that is not openly licensed. In the smoke run, 51 of 52 JoC
works from 2024 had an inverted-index abstract. OpenAlex reports about 60% coverage for 2022
works and about 45% for pre-2000 works overall. There are three options, plus a hybrid.

| | A. Store abstracts | B. IDs and derived tags only | C. Ship a rebuild script |
|---|---|---|---|
| What is published | Reconstructed plain-text abstracts in the dataset | OpenAlex ids, the CC0 metadata and our tags; no abstract text | Same as B, plus `commatlas rebuild`, which fetches each record from OpenAlex and rebuilds the abstract locally from the inverted index |
| Ease for users | Best: one download | Users who need the text must fetch it themselves | One extra command. It needs a free OpenAlex key; about 200 list calls (about $0.02) for the seed list, or free single-record lookups |
| Legal risk | Highest: redistributing copyrighted text; Hugging Face takedown requests are possible | Lowest: ids, CC0 facts and our own tags | Low: CommAtlas redistributes no text, and each user gets it from OpenAlex |
| Reproducibility of tags | Best: the exact text that was tagged ships with the tags | Weaker: OpenAlex can change or drop an abstract | Good if the release also ships a SHA-256 of each tagged abstract, so a rebuild can show which ones changed |
| Effort | Low | Lowest | Medium: one more tested command |

**Hybrid A+C.** Ship the abstract only where the primary location's license is open (for
example CC BY, from `primary_location.license`), and use the rebuild script for the rest.

**Recommendation for the decision: C, or the A+C hybrid.** It keeps the release clean, keeps
tagging verifiable through the per-abstract hashes, and costs users one command.

**Decision (abstract policy):** A, B, C, or A+C.

## Authors: what CommAtlas never does
- **Authors' race, ethnicity, gender, sex, religion, nationality or any other personal
  attribute is never inferred**: not from names, photos, affiliations or text, not by a
  model, and not by a lookup service.
- Records carry only what OpenAlex publishes about authorships (names as printed, OpenAlex
  author ids, ORCIDs and listed institutions), with no derived person-level fields.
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
- **Publisher names** in OpenAlex are sometimes out of date; `journals.csv` keeps the current
  publisher.
- **Declared language** is sometimes wrong (see above).
- **Counts drift:** OpenAlex changes daily, so each release records its harvest dates.

## Ethics
- No human subjects; all data is published bibliographic metadata.
- The topic and method tags describe works, not people.
