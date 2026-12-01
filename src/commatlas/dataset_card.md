---
pretty_name: CommAtlas
license: other
license_name: commatlas-per-table
license_link: {{license_link}}
language:
- en
tags:
- bibliometrics
- meta-science
- communication-research
- openalex
- scholarly-metadata
size_categories:
- {{size_category}}
configs:
{{configs}}
---

# CommAtlas {{version}}

CommAtlas is the record of {{works}} works published since 2000 in {{journals_included}}
communication journals, taken from [OpenAlex](https://openalex.org), with topic and method
tags on {{tagged}} research articles and reviews. Each released tag was checked against two
people's coding of a gold set of 300 works.

## Start here

**Which file do I need?**

| You want | Download | Opens in |
|---|---|---|
| Every work and its tags, as a spreadsheet | `00_start_here_works.csv` (the whole works table, {{works}} rows) | Excel, SPSS, Stata, R, Python |
| {{xlsx_need}} | `{{xlsx_file}}` | Excel |
| What each column means, and every code | `fields.csv` and `codebook.csv` | Excel, any text editor |
| The full release, typed, for analysis | {{parquet_files}} | R, Python, and most data tools |
| The same tables as text | {{csv_files}} | anything that reads CSV (unzip first if your tool needs it) |
| Abstracts under an open license | `abstracts.parquet` or `abstracts.csv.gz` ({{abstracts}} works) | R, Python, Excel |
{{gold_need_row}}| The other abstracts, or the SJR columns | `rebuild_abstracts.py`, `rebuild_sjr.py` (your own OpenAlex key, your own SCImago download) | Python 3 |

Parquet is a compressed table format that keeps each column's type (numbers, dates, lists),
which R, Python and most data tools read directly; a CSV file holds the same rows as text.

**What 0, 1 and an empty cell mean.** In the method flags, the topic columns, `tagged`,
`in_gold_set`, `is_oa` and `has_abstract`, **1** means present or yes and **0** means absent
or no. **An empty cell means there is no value.** For every tag column an empty cell means the
work is not tagged (`tagged` is 0, and `untagged_reasons` says why); it never means the tag
is absent. A work tagged in an earlier version that has since lost its abstract, or whose
abstract is no longer English, keeps its codes: `codes_kept_reasons` says why, and
`codes_from_version` names the version they come from. In the CSV files a list (authors,
author ids, countries, reasons) is joined with "; ".

**Opening the files.**
- **Excel:** open `{{xlsx_file}}`, or `00_start_here_works.csv` through Data, From Text/CSV,
  with the file origin set to UTF-8 so that names keep their accents.
- **SPSS:** File, Import Data, CSV Data, then `00_start_here_works.csv`; set the encoding to
  UTF-8.
- **Stata:** `import delimited "00_start_here_works.csv", varnames(1) encoding("utf-8") bindquote(strict) clear`.
  Stata's names hold 32 characters, so `method_rhetorical_critical_textual` comes in under a
  shorter name with the full one as its label.
- **R** (base R, through the gzipped CSV files; `arrow::read_parquet()` reads the Parquet files
  if the arrow package is installed): these three lines join the works to their journals and
  to the open-license abstracts.

```r
works <- read.csv("works.csv.gz", na.strings = ""); journals <- read.csv("journals.csv.gz", na.strings = ""); abstracts <- read.csv("abstracts.csv.gz", na.strings = "")
d <- merge(works, journals[c("journal_key", "name", "publisher", "inclusion_reason")], by = "journal_key", all.x = TRUE)
d <- merge(d, abstracts[c("id", "abstract", "license")], by = "id", all.x = TRUE)
```

- **Python** (pandas, which reads Parquet with pyarrow):

```python
import pandas as pd

works, journals, abstracts = (
    pd.read_parquet(f"{t}.parquet") for t in ("works", "journals", "abstracts")
)
d = works.merge(
    journals[["journal_key", "name", "publisher", "inclusion_reason"]], on="journal_key", how="left"
).merge(abstracts[["id", "abstract", "license"]], on="id", how="left")
```

On Hugging Face, `datasets.load_dataset("{{dataset}}", "works")` loads the works table;
{{other_configs}} are its other configurations.

## Summary
- **What it is:** the bibliographic record of a reviewed list of communication journals, for
  meta-science on the field: what communication research studies, how it studies it, and how
  both change over time.
- **Unit:** one work, an OpenAlex work of any type (articles, reviews, book reviews,
  editorials and so on), published from 2000-01-01 to the harvest date.
- **Version {{version}}:** the frozen tags of tag version {{tag_version}} on the harvest of
  {{harvest}}.
- **Journals:** {{journals_included}} included journals: the 22 journals of ICA, NCA and AEJMC,
  the AEJMC division journals in OpenAlex, two former titles of those journals, and every
  journal in the SCImago Journal Rank (SJR) {{sjr_edition}} "Communication" category that could
  be matched to OpenAlex. {{journals_out_of_scope}} of them are harvested but not tagged.
- **Tags:** for {{tagged}} articles and reviews in English with an abstract, in the
  {{journals_in_scope}} journals of the tagging scope: the main topic, empirical or not, the
  main method, 8 method flags and 19 topic columns. Each tag was scored against the human gold
  set, and only tags with Krippendorff's alpha of at least 0.70 are released.
- **Not yet:** prevalence estimates corrected with prediction-powered inference come in a
  later version, once the reliacode library supports them (expected after 2026-12-15). This
  version does not wait for them.

## Contents and counts

| | Rows |
|---|---|
| **works** (the default table): every work of the included journals, the excluded ones left out | {{works}} |
| of them tagged | {{tagged}} |
{{codes_kept_row}}| not tagged: type not article or review / journal out of the tagging scope / not English / no abstract / record merged, moved or deleted / tags pending (a work can have several reasons) | {{untagged_by_reason}} |
| **abstracts**: works whose abstract carries an open license ({{abstracts_by_license}}) | {{abstracts}} |
| **journals**: every row of the journal list, included or not ({{journals_included}} included) | {{journals}} |
| **exclusions**: works that OpenAlex attributes to a listed journal but that are not its items | {{exclusions}} |
| **reliability**: one row per tag scored on the gold set, released or not | {{reliability}} |
{{changes_contents_row}}{{gold_contents_row}}
The works by type: {{by_type}}.

**The exclusions.** OpenAlex attributes to the source of the *Journal of Media Literacy
Education* other items of a university repository (honors projects, theses and the like) and
works from before the journal began. The {{exclusions}} works are listed in the exclusions
table and are in no other table. The problem was reported to OpenAlex on 2026-11-25, and
OpenAlex wrote on 2026-11-27 that the records reported are fixed. The excluded works stay in
the exclusions table, as every exclusion does; the monthly update re-reads only the last 24
months, and the yearly full pull catches the older records.

## Files and fields

{{file_table}}

Every column of every table, with its type, meaning, allowed values and license, is in
`fields.csv`. The works table's columns:
- **From OpenAlex (CC0 1.0), or the harvest's bookkeeping (CC0 1.0):** {{works_cc0}}.
- **Added by CommAtlas (CC BY 4.0):** {{works_ccby}}.

{{hash_definitions}}

OpenAlex's own primary topic, subfield and field are named `openalex_topic`,
`openalex_subfield` and `openalex_field` here, so that `primary_topic` is always CommAtlas's
tag. The raw harvest keeps every field of every OpenAlex record, so later versions can add
fields.

## The codebook
The tags follow CommAtlas codebook 1.0 (content hash `{{codebook_hash}}`). Its topics
collapse the 34 divisions and interest groups of the International Communication Association
for 2027; its methods distinguish empirical from non-empirical work, then the main method, and
flag every method a work uses. `codebook.csv` gives every released variable, flag and topic
with its codes, labels, definitions and decision rules. Every example in the codebook is
invented.
- `primary_topic`: the area the work contributes to most; 24 codes, `not_communication` among
  them.
- `empirical`: `empirical` or `not_empirical`.
- `primary_method`: the method that produces the main findings, `theoretical` for a work that
  is not empirical, `mixed_methods` when two or more methods are central; 13 codes.
- **The method flags** (1 or 0): every method the work uses. `method_existing_data` merges two
  codebook flags, computational analysis and secondary or archival data, into one: the
  analysis of existing data or records, by computational or archival methods.
- **The topic columns** (1 or 0): `topic_X` is 1 when X is the work's main topic or one of its
  two secondary topics.

## Reliability
The gold set is 300 works, a seeded sample of the tagging population stratified by journal
group and decade, coded by two people under codebook 1.0, each alone, on 2026-11-21 and
2026-11-22. Both left out the same 6 works, so 294 are compared. **The gold standard is the
cells on which the two coders agree;** a cell on which they differ is left out. The model's
tags were scored once against it, by a validation plan fixed before any model tag existed: a
tag is released only when its alpha is at least 0.70. "Passes, interval below 0.70" marks a
tag whose 95% interval reaches below the bar. A flag or topic marked present on fewer than 5
works by either side gets no alpha and is not validated.

{{reliability_table}}

The table `reliability` holds these figures and the tags not released, with Cohen's kappa and
the repeatability beside them.

{{gold_sentence}}

## Tags not released
The model codes every variable of the codebook, since its prompt is frozen. These tags are in
no file of version {{version}}; their figures and the reasons are:

{{not_released_table}}

`secondary_topic_1` and `secondary_topic_2` are released only as part of the topic columns
({{secondary_alphas}}). `not_communication` stays a code of `primary_topic`,
which passes.

## Repeatability
The same model and set-up ran twice on the 294 gold works: once to be scored, and once inside
the population run. **A second run of the same model would change about 7% of `primary_topic`
codes and 10% of `primary_method` codes,** and about 4% of `empirical` codes. The released
flags and topics keep the same code on 95.9% to 100% of works (alpha 0.82 to 1.00). This is
reported only; it gates nothing.

{{repeat_table}}

## The texts and the model
**How the tags were made.** One call per work, for all 16 variables of the codebook, by
Claude Haiku 5.5 (`claude-haiku-5-5`) through Anthropic's own Messages API, by Message
Batches (API version 2026-10-21). The prompt states the codebook's seven cross-variable rules,
and the answer is checked against them; a broken rule or an unusable answer is asked again
once, and the last answer decides (75 works, 0.04%). The model runs at its default sampling (no
temperature, which the API refuses, and no seed), with adaptive thinking and effort `medium`;
structured output holds each answer to the codes' JSON schema, and an answer may use up to
4,000 tokens. The set-up was frozen on 2026-11-25, before the gold set was tagged.

{{run_paragraph}}
Every row records the model, its terms, the codebook and prompt hashes, the run and the
provenance `llm_generated_unreviewed`: a model's output on a work no person reviewed, whose
validity is the tag's score on the gold set.

**Where the texts went.** A work's title and abstract were sent to a model only to tag it.

| Texts | Sent to | When |
|---|---|---|
| 29 pilot works | Claude Haiku 5.5, through Anthropic's API (its OpenAI-compatible endpoint, then its own Messages API by Message Batches) | 2026-11-24 and 2026-11-25 |
| 29 pilot works | gpt-oss-120b through OpenRouter, served only by Parasail, with OpenRouter's data-collection setting "deny" and zero data retention required on every request | 2026-11-25 |
| 29 pilot works and the 294 gold works (ids, titles, abstracts) | a private Kaggle dataset, read by a private Kaggle kernel that ran open models on Kaggle's GPUs; nothing it read or wrote is public | 2026-11-24 |
| The 294 gold works, once | Claude Haiku 5.5, Anthropic's Messages API by Message Batches, under the frozen set-up | 2026-11-25 |
| The population of version 1.0.0, {{first_run_works}} works, once (75 asked again for a broken rule) | the same, in 19 slices | 2026-11-25 20:10 to 2026-11-26 01:33 UTC |
{{update_texts_row}}
Anthropic does not use API data for training without permission (its data-retention page,
read 2026-11-24), and its Message Batches page says: "Batch results are available for 29 days
after creation." The texts are abstracts from published journals, not participant data.

**The re-tagging rule** (fixed on 2026-11-25, for this version and the monthly updates; its
key changed on 2026-12-01, after the first monthly run, by the maintainer's decision):
- a work's codes come from one run, and later versions keep them;
- a work is tagged again, by the frozen set-up, only when the text the model reads changes in
  substance: when its text key changes (the changes table's `retagged` rows define it). A
  change of formatting alone, or a heading word ("Abstract", "Summary") removed from the start
  of the abstract, keeps the codes: the first monthly run found 3,131 abstracts whose only
  change was a leading "Abstract" taken away, and a second run of the frozen set-up on the same
  text changes about 7% of `primary_topic` and 10% of `primary_method` codes (see
  Repeatability), so tagging such works again would only move codes. Until 2026-12-01 the key
  was the hash of the text as it is. The old codes of a work tagged again go into the changes
  table;
- a work that leaves the tagging population only because its abstract is gone, or is no
  longer English, keeps its codes (`codes_kept_reasons`); a work that leaves it for any other
  reason (its type, its journal's scope, its record merged, moved or deleted) loses them, and
  its old codes go into the changes table;
- new works are tagged by the same frozen set-up;
- re-tagging the whole population would be a new tag version, scored on the gold set first.

## Licenses
`LICENSES.md` says which license applies to which table and column. In short:

| Part | License |
|---|---|
| The OpenAlex fields of every table, the journals table and the exclusions | CC0 1.0 (OpenAlex releases its data under CC0) |
| The works table as a whole, with CommAtlas's tags and how they were made | CC BY 4.0 |
| {{ccby_tables}}, `fields.csv`, `codebook.csv` and this card | CC BY 4.0 |
| Each abstract's text | the row's own license: `cc-by`, `cc-by-sa` (share-alike: an adaptation is shared under the same terms) or `public-domain`, as OpenAlex gives it for the version of record; never relicensed |
| `rebuild_abstracts.py` and `rebuild_sjr.py` | Apache-2.0 |

**The model's terms.** The tags were made by Claude Haiku 5.5, used under Anthropic's
commercial terms (`tag_model_license`). CommAtlas's rule is that its published outputs come
from Apache-2.0 or MIT models; these tags are the recorded exception, because an open-weight
challenger (gpt-oss-120b) fell short of a rule fixed before the pilot runs.

**No SJR quartile, rank or value.** The journal list uses SCImago's "Communication" category,
and the journals table says which journals are in it, citing SCImago as it asks: {{scimago}}.
SCImago's legal notice asks for prior written permission to reproduce its data, which has been
requested; until it is given, this release carries no SJR quartile, rank or value.
`rebuild_sjr.py` adds them from your own SCImago export.

## Abstracts and the rebuild scripts
**Shipped:** the abstract of every work whose primary location's license is CC BY, CC BY-SA,
CC0 or public domain ({{abstracts}} works). Each row carries what its license asks for: the
title, the authors as OpenAlex gives them, the journal, the year, the DOI and landing page,
and the license. The text is rebuilt from OpenAlex's inverted index (each word at its
position, joined by single spaces), so its spacing and formatting may differ from the
original.

{{left_out_sentence}}

**Not shipped:** every other abstract. The works table carries `abstract_sha256` for every
work with an abstract.
- `rebuild_abstracts.py` reads each such work from OpenAlex with your own free API key (one
  free single-record lookup a work, at OpenAlex's documented pace), rebuilds the abstract the
  same way, checks it against `abstract_sha256`, and reports how many matched, changed or are
  missing. The texts go only to a local file you name.
  `python rebuild_abstracts.py --works works.csv.gz --abstracts abstracts.csv.gz --out my_abstracts.csv.gz`
  (set `OPENALEX_API_KEY` first; `--limit 100` tries a few). OpenAlex updates its records
  over time, abstracts included, so the script can report some works as "changed": the
  abstract it rebuilds today differs from the one this version holds and its tags were made
  from (`abstract_sha256`).
- `rebuild_sjr.py` adds each journal's SJR quartile, rank and edition, by ISSN, from an export
  you download yourself from scimagojr.com (Journal Rankings, Social Sciences, Communication,
  Download data). It checks the file's SHA-256 against the {{sjr_edition}} edition's
  (`{{sjr_sha256}}`) and says when it differs.
  `python rebuild_sjr.py --journals journals.csv.gz --export scimagojr.csv --out journals_with_sjr.csv`.

Both scripts use the Python standard library only.

## Known limitations
- **The gold standard keeps only the cells on which the two coders agree.** The works on which
  they differ are often the harder ones, so the model's agreement with the gold standard can be
  higher than it would be on every work.
- **The gold set was coded in one sitting per coder,** and each coder's own consistency was
  not measured.
- **The tags are a model's,** made from the title and the English abstract, and they move
  between runs (see Repeatability). {{below_bar}} of the 30 released tags pass with an interval
  below 0.70.
- **Prevalence** from the tags is not yet corrected for their errors; that comes later.
- **Coverage** follows OpenAlex's primary location. A work whose primary location is a
  repository copy rather than the journal can be missed.
- **The journal list follows SJR's category,** which follows Scopus. A journal outside Scopus,
  or filed under another category, is listed only if it is a seed, a division journal or a
  former title. The category also holds journals of translation, linguistics, film and speech
  science; {{journals_out_of_scope}} included journals are harvested but out of the tagging scope.
- **Three journals stop in 2021.** *Reti Saperi Linguaggi*, *Comunicazione Politica* and
  *Visual Ethnography* are harvested by OpenAlex source id, since their sources list no ISSN,
  and OpenAlex attaches no later work to those sources.
- **The declared language is sometimes wrong.** `tag_language` corrects it where a two-method
  check on the abstract is sure; `language` keeps the declared one.
- **OpenAlex's topic is not CommAtlas's.** Much communication research lands outside OpenAlex's
  Communication subfield.
- **Publisher names** in OpenAlex are sometimes out of date.
- **Counts drift:** OpenAlex changes daily, so each version records its harvest dates.

## Authors: what CommAtlas never does
Authors' race, ethnicity, gender, sex, religion, nationality or any other personal attribute
is never inferred: not from names, photos, affiliations or text, not by a model, and not by a
lookup service. Records carry only what OpenAlex publishes about authorships: author ids,
display names and the countries of the listed institutions. Author disambiguation is
OpenAlex's; corrections go to OpenAlex, and the updates pick them up.

## Ethics
No human subjects: the data are published bibliographic metadata, and the tags describe
works, not people.

## Updates
{{updates}}

## How to cite
{{apa}}

```bibtex
{{bibtex}}
```

{{doi_note}}

## Contact and corrections
While the code repository is private, questions, corrections and removal requests go to the
**Community** tab of this dataset on Hugging Face. When the repository
(github.com/obadaKraishan/commatlas) is public, its issue forms join as a second route.

**What a removal reaches.** {{zenodo_deposit}} For 30 days after publication, the record's files can still be
corrected; after that, Zenodo changes them only in justified cases, such as copyright
infringement or exposure of personal data, through its support. A removal is applied to this
dataset on Hugging Face, to its copy on Kaggle and to every later version. Earlier versions on
Hugging Face keep what they held. On a request for removal from every version, the dataset on
Hugging Face and its copy on Kaggle are created again without it. The Zenodo record, which
holds no abstracts, is corrected too during its first 30 days; after that, a request about
copyright or personal data is passed to Zenodo's support, and the record otherwise stays as
published.
