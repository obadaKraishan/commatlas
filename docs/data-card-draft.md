# CommAtlas data card (draft)

**DRAFT, 2026-11-11 (S1; updated in S2, S3, S4, S5a, S5b, S5c and S6a).** Version 1.0.0 was
released on 2026-11-26. It is public on Hugging Face (`obadakr/commatlas`, tag `v1.0.0`) and
archived on Zenodo (DOI `10.5281/zenodo.24564818`; all versions `10.5281/zenodo.24564817`), with
a copy on Kaggle (`obadakraishan/commatlas`). The code repository stays private. This draft
keeps the record of the decisions behind the release; open decisions are marked **Decision**.

**The release card (2026-11-25).** The card that ships is `src/commatlas/dataset_card.md`,
filled from the built pack by `commatlas release build` (every count measured from the pack),
with "Start here" first. This draft keeps the record of the decisions behind it; the section
"The release pack, version 1.0.0" below gives the ones of S5a.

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

  Journals are harvested by their ISSNs. The exceptions are three journals whose OpenAlex
  sources list no ISSN, which are harvested by source id: *Reti Saperi Linguaggi*,
  *Comunicazione Politica* and *Visual Ethnography*. **These three stop in 2021 in OpenAlex.**
- **Period and types (decision D5):**
  - Works published from **2000-01-01** onward.
  - **Every work type is harvested** and kept in the records: articles, reviews, book
    reviews, editorials, errata, paratext and so on.
  - The topic and method **tags cover articles and reviews only**.
- **Update (decision D8):** monthly. OpenAlex's change-tracking filters need a paid plan, so
  each month re-pulls the last 24 months by publication date and diffs them against the
  previous release. A full re-pull through the API runs once a year. No snapshot is
  downloaded ([roadmap](roadmap.md)).

## Contents after S3c (2026-11-11)
These are the local, unreleased numbers. They cover works published from 2000-01-01 to
2026-11-11 in the 491 included journals. All were harvested on 2026-11-11, except
*Comunicazione Politica* and *Visual Ethnography*, which were harvested on 2026-11-12 (UTC).

**Exclusions.** 3,509 works are flagged in `data/exclusions.csv`. They are works that OpenAlex
attributes to the source of the Journal of Media Literacy Education but that are other items
of a university repository (P15 D2). They stay in the raw data and in the table, flagged, and
every count below leaves them out. The problem was reported to OpenAlex on 2026-11-25
([openalex-report.md](openalex-report.md)), and OpenAlex answered on 2026-11-27 that the
records reported are fixed. The exclusions stay as they are. In the first delivered monthly run
(2026-12-01), none of the 157 excluded works dated in its window came back from the journal's
source, and 29 of the 96 kept ones were found moved to another source. The yearly full
re-pull catches the older works.

| | Works |
|---|---|
| **The dataset** (one row per OpenAlex id, not excluded) | **348,931** |
| From SJR journals / seeds / AEJMC division journals / former titles | 321,130 / 19,535 / 7,925 / 341 |
| Articles / reviews | 288,817 / 1,518 |
| Book reviews / paratext / editorials / conference papers / errata / other types | 33,251 / 10,150 / 9,243 / 3,150 / 1,137 / 1,665 |
| **In the tagging scope** (articles and reviews in the 405 journals with `tag_scope=yes`) | **243,454** |
| **The gold-set population** (in scope, English, with an abstract): by the declared language / with the language check of 2026-11-19 (in the works table since 2026-11-21; gold sample v2 is drawn from it) | **184,339** / **189,516** |

**The tagging scope.** 86 included journals are harvested but out of the tagging scope:
- the ION GNSS+ satellite-navigation proceedings and Speech Communication (P15 D1)
- 84 journals from the maintainer's review of the 124 in-scope journals with under 1% of their
  works in OpenAlex's Communication subfield (`results/low_share_review.csv`, decided and
  applied on 2026-11-11). The other 40 stay in scope.

**Abstracts.** 279,189 works (80.0%) have an abstract in OpenAlex. Coverage rises from 59%
(2000) to 89% (2025):

| Years | 2000 | 2005 | 2010 | 2015 | 2020 | 2025 |
|---|---|---|---|---|---|---|
| Works with an abstract | 59% | 67% | 76% | 81% | 85% | 89% |

215,268 works in the tagging scope (88.4%) have one.

**Licenses (D4), by the primary location's license** (the version of record, since P15 D5):

| Group | Licenses (OpenAlex's strings) | Works | Share |
|---|---|---|---|
| Open: abstract text may ship | `cc-by` 50,881, `cc-by-sa` 2,842, `public-domain` 1,069 | 54,792 | 15.7% |
| Not open: NC or ND licenses, or `other-oa` | `cc-by-nc-nd` 28,377, `cc-by-nc` 19,548, `cc-by-nc-sa` 5,128, `cc-by-nd` 1,693, `other-oa` 1,624 | 56,370 | 16.2% |
| Not open: no license | (none) | 237,769 | 68.1% |

- **By the best open-access location** (the S2 basis), 57,762 works would be open.
- **In the tagging scope,** 36,211 works have an abstract under an open license, so the release
  could ship that many abstracts.
- OpenAlex gives no `cc0` string; CC0 works appear as `public-domain`.

**Declared languages.** OpenAlex declares 67 languages, and no language for 1,740 works:

| Language | Works | Share |
|---|---|---|
| English | 298,749 | 85.6% |
| Spanish | 23,260 | 6.7% |
| Portuguese | 9,351 | 2.7% |
| French | 4,585 | |
| German | 3,404 | |
| None declared | 1,740 | |

**The language check (P15 D7).**
- **The check.** The maintainer checked a seeded, stratified sample of 50 articles and reviews
  by hand: 3 or 4 per stratum, over 5 language groups × 3 decades.
- **The result.** 2 were declared wrongly: one French that is Spanish, and one Lithuanian that
  is English. Weighted by stratum size, the error rate is about **0.4%** overall: 0% for
  English (0 of 12 checked) and 2.9% for the other languages.
- **The caveat.** With so few checks per stratum this is rough, but it gives no sign that the
  declared language misleads at scale.

**The abstract check (2026-11-19).** The tags are coded from the abstract, so its language is
checked by two methods that must agree (see the language check in
[codebook.md](codebook.md)). It read the 215,268 in-scope articles and reviews with an
abstract.
- **The changes.**
  - 810 works declared English have an abstract that is not; they leave the population.
  - 5,987 works declared in another language (26 in none) have an English abstract; they join
    it. 4,481 of them are declared Spanish.
- **The rest.** 5,781 declared-English works and 2,494 others are unsure (short, mixed or the
  methods disagree) and keep their declared language.
- **The effect.** The population goes from 184,339 to 189,516. The maintainer accepted the
  works that join (2026-11-19): the English-abstract rule working as written.
- **Works tagged from an English abstract.** The 5,987 works that join are tagged from their
  English abstract, while the article itself is in another language. Their `language` (the
  declared one) is not English and their `tag_language` is.
- **The declared language is always kept beside it.** Every table that carries `tag_language`
  also carries the declared language, so a user can filter on either:
  - the works table, with `language`, `tag_language` and `language_source` side by side
  - `data/language_changes.csv` (`declared_language`, `detected_language`, and the library's
    guess, `library_language`)
  - the check's per-work results (`declared_language`, and a `tag_language` written before
    the naming rule below)

  The release follows the same rule.
- **The maintainer's look.** The maintainer checked 40 changed works by hand, 20 each way. All
  40 are right on English against not English, and one language name is wrong: py3langid named
  a Māori abstract Latgalian. That is why a detected language is named only when the corpus is
  known to hold it.
- **Naming a detected language (2026-11-21).** py3langid has no model for some languages and
  then names another one. So a work found not English carries the library's label in
  `tag_language` only when OpenAlex declares that language for at least 100 of the in-scope
  articles and reviews with an abstract; otherwise its `tag_language` is `und`
  (undetermined).
  - **The languages named:** 15 qualify, English among them: Catalan, Croatian, Danish, Dutch,
    French, German, Hungarian, Indonesian, Italian, Polish, Portuguese, Serbian, Slovenian and
    Spanish.
  - **The 810 works that leave:** 487 keep a name and 323 are `und`. The library guessed
    Chinese for 126 of the `und` works, Malay for 96, Russian for 67, and 16 other labels for
    34.
  - **Version 1 keeps them `und`** (the maintainer, 2026-11-21). The rule is there so that
    the dataset never names a language wrongly. The library's guess is in its own column, and
    these works are outside the population, so no tag and no sample depends on their name. A
    finer rule would be a later version of its own.
  - **The guess is kept** in `data/language_changes.csv`, as `library_language`; the counts are
    in `results/language_names.json`.
  - **What it does not change:** no work changes side of the English line, so the population
    stays as it was.
- **What it shows.** The declared language follows the work, often its title, while the
  abstract OpenAlex holds may be in another language. A Spanish-language journal's work with an
  English abstract is codeable, since an English abstract is enough.

**SJR data (P15 D6, P18).** The journal list uses the SCImago Journal Rank (SJR) 2025
"Communication" category.
- **SCImago's terms** (its pages as read on 2026-11-25). Its FAQ (scimagolab.com/faqs-2/)
  says that "All the information shown on our website can be used as long as the SJCR's
  website is cited." and "All information contained in the SCImago rankings is open access."
  Its legal notice (<https://www.scimagojr.com/legal-notice.php>) says that "Regardless of their
  intended purpose, the total or partial reproduction, use, exploitation, distribution and
  commercialisation, requires in any case the prior written authorisation from the
  CONTROLLER."
- **The permission request** was sent to SCImago (contact@scimago.es) on 2026-11-25. It asks
  to redistribute category membership and the Communication quartile.
- **SCImago's answer (2026-12-03):** both fields may be redistributed in CommAtlas for
  non-commercial purposes, with SCImago cited, under CC BY-NC 4.0; the citation is confirmed.
  It does not cover ranks, SJR values, quartiles in other categories, commercial use or CC BY
  4.0 ([licenses.md](licenses.md)).
- **So versions 1.0.0 to 1.1.1 carry** each journal's identifiers and its inclusion reason (in
  the SJR 2025 Communication category), with the citation SCImago asks for: SCImago, (n.d.).
  SJR - SCImago Journal & Country Rank [Portal]. Retrieved November 11, 2026, from
  https://www.scimagojr.com. They carry no quartiles, ranks or SJR values.
- **From version 1.2.0, the SJR table** carries the membership and the Communication quartile,
  one row per journal, under CC BY-NC 4.0 with the citation; its identifiers stay CC0 1.0. No
  table carries a rank or an SJR value. A rebuild script, checked against the export's SHA-256,
  lets users add the edition, quartile, rank and SJR value from their own SCImago export
  ([licenses.md](licenses.md)).
- **Licenses stay per record.** Each record keeps its own license, and a `cc-by-sa` abstract
  keeps its share-alike terms.

## The release pack, version 1.0.0 (S5a, 2026-11-25; not published)
- **The version:** the frozen tags of tag version v1 on the harvest of 2026-11-11 (two journals
  on 2026-11-12).
- **The tables** (Parquet and gzipped CSV each; every column in `src/commatlas/fields.py` and
  the pack's `fields.csv`):

  | Table | Rows | License |
  |---|---|---|
  | `works` (the default) | 348,931 (189,516 tagged) | CC BY 4.0; its OpenAlex fields CC0 1.0 |
  | `abstracts` | 49,422 (cc-by 46,556, cc-by-sa 1,871, public-domain 995) | each row's own |
  | `journals` | 627 (491 included) | CC0 1.0 |
  | `exclusions` | 3,509 | CC0 1.0 |
  | `reliability` | 41 (30 released) | CC BY 4.0 |
  | `gold` (built, switched off) | 294 | CC BY 4.0 |

- **The tags in the works table:** `primary_topic`, `empirical`, `primary_method`, the 8 method
  flags and the 19 topic columns, the last two groups in 0 and 1. **For an untagged work every
  tag cell is empty, never 0**, and `untagged_reasons` says why (its type, its journal out of
  the tagging scope, not English, no abstract). The 9 tags not released are in no file; the
  card lists them with their figures and reasons.
- **Renamed:** OpenAlex's own primary topic, subfield and field are `openalex_topic`,
  `openalex_subfield` and `openalex_field`, so that `primary_topic` is always the tag.
- **Abstracts left out:** the 8 open-license abstracts whose text writes out an SJR quartile or
  rank beside the words SJR or SCImago. `rebuild_abstracts.py --abstracts` rebuilds them.
- **The easy-access layer:** the start-here CSV (the whole works table, 348,931 rows, its
  longest cell 1,825 characters), a workbook of a seeded 1,000-work sample (the whole one was
  161.7 MB), `fields.csv` and `codebook.csv`.
- **Repeatability, in plain words (the card's limits):** a second run of the same model would
  change about 7% of `primary_topic` codes and 10% of `primary_method` codes.
- **The re-tagging rule** ([validation plan](validation-plan.md), section 4b) and **prevalence
  with PPI later**, after reliacode's module (about 2026-12-15); the release does not wait.
- **Licenses on the platforms:** Hugging Face `license: other` with `LICENSES.md`; Kaggle
  `other` ("Other (specified in description)"). See [licenses.md](licenses.md).

## The private upload of 1.0.0 (S5b, 2026-11-26; private, nothing public)
- **The gold table ships.** Both coders agreed to its release (the second coder's yes,
  2026-11-26), so the pack is built with `--with-gold`: six configurations, 20 files, 500.0 MB.
  The card lists the gold files in "Start here", gives them a row in "Contents and counts" and
  a paragraph in "Reliability", and `LICENSES.md` a row (CC BY 4.0, its `id` CC0).
- **The license link** is the https address of `LICENSES.md` on the dataset. The Hub's
  validator refused the relative link ("`license_link` must be a valid https URL") and passes
  the address.
- **New in the card:** what a removal reaches (a removal applies to Hugging Face, Kaggle and
  every later version; the Zenodo record, deposited at the public release, can have its files
  corrected for 30 days after publication, and after that Zenodo changes them only in justified
  cases, such as copyright infringement or exposure of personal data, through its support), and
  that OpenAlex updates abstracts, so `rebuild_abstracts.py` can report some works as
  "changed". The card first said the record was permanent after 30 days; Zenodo's help page
  "Manage files" corrected that at the public release.
- **Rebuilt from `main`** and compared with the S5a pack file by file: every table, the
  start-here CSV, `codebook.csv` and the scripts are byte-equal; the gold files equal the ones
  built beside the S5a pack; the differences are the card, `LICENSES.md` (the gold row),
  `fields.csv` (31 gold rows added) and the workbook's two core-property dates. The workbook now
  has one fixed time, so later rebuilds give the same bytes.
- **Uploaded** to `obadakr/commatlas`, private, in one commit (`65f72f03`, 2026-11-26 13:56
  UTC). The read-only checks: every file equal to the pack by hash; private signed in, 401
  signed out; the six configurations load, `works` the default; the viewer ready for each, with
  the manifest's rows; the history holds the pack's files only (the Hub's own conversion branch
  included).
- **At creation:** 0 downloads (30 days and all time), 0 likes; the Hub API gives no page-view
  count.
- **The maintainer's look** (2026-11-26): the card to its last heading, the file list, the
  "Start here" table and the six viewers: "looks good". No change was needed.
- **Next, the public session:** the DOI reserved on Zenodo's form and put in the citation, the
  `DRAFT` mark off, and one more sentence in "What a removal reaches" (the maintainer,
  2026-11-26): earlier versions keep what they held, and on a request for removal from every
  version, the dataset and its Kaggle copy are created again without it, as for CommonsWire and
  WarnText. Then a rebuild and check, the card uploaded, then public; then Kaggle.

## The public release of 1.0.0 (S5c, 2026-11-26)
- **The DOI.** Zenodo's API created the record's draft and reserved its DOI,
  `10.5281/zenodo.24564818`. The deposit script used a token that can create a draft and
  upload files but cannot publish. The citation names Zenodo as the publisher, and the card
  says that the working copy and the monthly updates are on Hugging Face.
- **The final card.** The `DRAFT` mark is off, and the card's check refuses it. "What a
  removal reaches" now ends with three points:
  - earlier versions keep what they held;
  - on a request for removal from every version, the dataset on Hugging Face and its Kaggle
    copy are created again without it;
  - the Zenodo record's files can be corrected for 30 days after publication, and after that
    Zenodo changes them only in justified cases (copyright, personal data), through its support.
- **Hugging Face.**
  - **Deleted and created again.** The private dataset of S5b (commit `65f72f03`) was deleted
    and created again (the maintainer's decision), so the public history holds only the
    released files. The Hub serves an old commit by its id even when no branch reaches it.
  - **Rebuilt and compared.** The pack was rebuilt from `main` and compared with S5b's
    manifest. Every data file is byte-equal. The differences are the card, `manifest.json` and
    the workbook's Read me sheet, which carries the citation.
  - **Uploaded and public.** It was uploaded privately and checked, then made public. Its
    commit `97e469d4` is tagged `v1.0.0`.
  - **Checked signed out:** every file by hash; the six configurations load; the viewer is
    ready for each, with the manifest's rows; the card's 18 headings render; the history holds
    released files only.
- **Zenodo**, record 24564818, published by the maintainer.
  - **The files:** 19, the same bytes as the files at the tag; no abstracts. They are the
    tables under CC0 and CC BY 4.0 (works, journals, exclusions, reliability, gold, as Parquet
    and gzipped CSV), the start-here CSV, the 1,000-work workbook, `fields.csv`,
    `codebook.csv`, the card, `LICENSES.md`, the two rebuild scripts and `manifest.json`.
  - **Checked signed out:** every MD5 equals the files at the tag.
  - **The licenses:** CC BY 4.0, CC0 1.0 and Apache 2.0. The API took one, and the maintainer
    added the other two on the draft.
  - **The two DOIs:** the version's is `10.5281/zenodo.24564818`, and the concept DOI (all
    versions) is `10.5281/zenodo.24564817`.
  - **The README.md on Zenodo** is the card at the tag. It has no line on the concept DOI,
    which Zenodo's record page shows itself, and it has the first 30-day sentence. It stays as
    published (the maintainer, 2026-11-26).
- **The concept DOI on the card.** One card-only commit (`4d001d9d`) added "Cite the version
  you used. Version 1.0.0: … All versions: …" and the corrected 30-day sentences. The data
  files and the tag are unchanged, checked against the published files.
- **Kaggle** (`obadakraishan/commatlas`, public).
  - **The tags:** social science, tabular, text. "text data" is not one of Kaggle's tags, and
    the check against its listing refused it before anything was created.
  - **The CSVs:** Kaggle unpacks gzipped files, so its copy holds each table's CSV unpacked
    (`works.csv`). The Kaggle folder now does the same, checked by SHA-256 against the pack's
    files unpacked.
  - **The page:** 20 files, the start-here CSV first, no `README.md`.
  - **The fields only the website sets** were filled by the maintainer: the authors, the
    coverage, the methodology, the citation and the file descriptions.
  - **The usability score:** 7.1 of 10.
  - **Two copies of the works CSV.** In 1.0.0, `works.csv` is the same file as
    `00_start_here_works.csv`, and its description says so. From the next Kaggle version on,
    `works.csv` is left out while the start-here CSV is the whole works table.
- **The counters on 2026-11-26:**
  - Hugging Face: 0 downloads and 0 likes, at creation and after.
  - Kaggle: 1 view, 0 downloads.
  - Zenodo: 0 views, 0 downloads.

## The monthly update, tried once (S6a, 2026-11-26; nothing published)
The update was built and run once against 1.0.0, on the data drive, with delivery off: no
upload, no pull request on the dataset, no tag, no Kaggle and no Zenodo.
- **What a monthly version adds:**
  - **The `changes` table:** one row per work and kind of change (new, title, abstract, a field
    of the tagging population, not returned, retagged, untagged), with the old codes of a work
    tagged again or no longer tagged.
  - **Two columns on works:** `record_status` (`current`, `merged`, `deleted`, `moved` or
    `not_checked`) and `merged_into`. A record OpenAlex no longer returns stays in the release, flagged.
  - **The reason `tags_pending`,** for a work the update's cost cap left without tags.
  - **The citation:** a version with no Zenodo record of its own is cited by the DOI of all
    versions.
- **What counts as a change:** the title, the abstract, a field that decides the tagging
  population, or the record's status. A new `updated_date` alone is not a change; it moved
  for 37,576 works of the window, 28,489 of them with nothing else changed.
- **The re-tagging rule** (validation plan, section 4b): a work is tagged again only when the
  SHA-256 of the text the model reads (the title, then the abstract) changes; the drift
  measurement kept the plain hash.
- **The trial run,** against 1.0.0 (348,931 works, 189,516 tagged):
  - the window (works published from 2024-11-26) pulled again: 39,943 works, 667 OpenAlex
    credits ($0.0667);
  - the diff: 1,296 new works, 1,866 titles and 7,505 abstracts changed, 347 works with a
    changed field of the population, and 188 works not returned (47 found, 95 merged, 46
    moved, none deleted);
  - tagged: 5,804 works (707 new, 184 that entered the population, 4,913 whose text changed)
    for $1.50 by Message Batches, with the frozen set-up; none left waiting;
  - the version built: **1.1.0**, a minor version because it adds a file (the `changes`
    table) and two columns. It has 350,227 works, 189,843 of them tagged, 49,647 open-license
    abstracts and 16,790 rows of changes, in 22 files (508.8 MB). The release check passes,
    and the Hub's validator passes the card.
- **Version numbers:** a monthly version that changes only the data is a patch (1.1.1, 1.1.2
  …); a new column, a new file or a new tag version is a minor version.
- **Where:** Hugging Face takes each monthly version as a pull request that the maintainer
  merges. Zenodo gets a version only for a minor release or a version a paper cites. Kaggle's
  copy is refreshed by hand and leaves `works.csv` out while the start-here CSV is the whole
  works table.
- **Next, S6b:** the first delivered monthly version.

## The first delivered monthly version, 1.1.0 (S6b, 2026-12-01)
- **Before it, the maintainer's answers to the trial (2026-12-01):**
  - **The re-tagging key is the normalized text:** the SHA-256 of the text the model reads
    after Unicode NFKC, lower case, punctuation removed, spacing collapsed and a leading
    heading word of the abstract ("abstract", "summary") dropped. A formatting change, or a
    heading word removed, keeps the codes.
  - **Codes kept:** a work that leaves the tagging population only because its abstract is gone
    or no longer English keeps its last codes, marked by `codes_kept_reasons` and
    `codes_from_version`.
  - **Codes dropped:** merged, moved and deleted records leave the population
    (`record_not_current`).
  - **Every hash column says exactly what it hashes** (the text, the normalization, the
    encoding), in `fields.csv` and on the card.
- **The run:**
  - Against 1.0.0, the window 2024-12-01 to 2026-12-01: 39,657 works, 663 OpenAlex credits.
  - The diff: 1,577 new works, 1,877 titles and 8,748 abstracts changed, 458 works with a
    changed field, 190 not returned (46 found, 97 merged, 47 moved).
  - 221 works tagged (171 new, 46 changed in substance, 4 entered) for $0.0652.
- **The version:**
  - 350,508 works, 190,479 tagged (593 of them with codes kept), 49,745 open-license abstracts.
  - 14,346 rows of changes: 1,283 retagged, 101 untagged (96 merged or moved records, 5 whose
    type changed).
  - 22 files, 510.8 MB.
- **Where it is:**
  - **Hugging Face:** the draft pull request #1, merged by the maintainer; the tag `v1.1.0`.
  - **Zenodo:** version 1.1.0 of the record, `10.5281/zenodo.24723625`, with 21 files and no
    abstracts. The card names it.
  - **Kaggle:** version 2, by hand, with 21 files and no `works.csv`.
- **What the upload sent:** 12 changed or new files (510.6 MB). The other 12 (0.2 MB:
  journals, exclusions, reliability, gold, `codebook.csv`, the scripts and `.gitattributes`)
  were byte-identical to 1.0.0's and were not sent again. No Parquet file names its version.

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
| `tag_language`, `language_source` | The language the tagging scope uses: the declared one (`declared`), or the abstract's language where the language check is sure that the work's English status differs (`detected`; `data/language_changes.csv`). A not-English abstract is named only for a language that OpenAlex declares for at least 100 in-scope articles and reviews with an abstract, and is `und` otherwise |
| `language` | As OpenAlex declares it. It is sometimes wrong: a JASIST 2025 study found 14.7% of hand-checked works were not in the declared language, so CommAtlas checks a seeded, stratified sample of 50 by hand (`data/interim/language_check.csv`) |
| `source_id`, `source_name`, `source_issn_l` | The OpenAlex source of the work's primary location |
| `journal_issn_l`, `journal_origin`, `journal_tag_scope` | The `journals.csv` row the work was harvested under: its ISSN-L, why the journal is listed (seed, aejmc_division, former_title or sjr, the last meaning it is in the SJR 2025 Communication category), and whether its works are tagged. The internal table also keeps the SJR quartile (stratifying the gold set); the public record carries it only in the SJR table, from version 1.2.0 on |
| `excluded`, `exclusion_rule` | Whether the work is excluded by `data/exclusions.csv`, and the rule. Excluded works are kept, flagged |
| `author_count`, `author_ids`, `author_names` | For each author, in order: the OpenAlex author id and the display name, **as OpenAlex gives them**. Nothing more about authors; see the rule below |
| `institution_countries` | The countries OpenAlex lists for the authors' institutions (`authorships[].countries`), each once, in order. These are places of work, not nationalities |
| `primary_topic_id`, `primary_topic`, `primary_subfield_id`, `primary_subfield` | OpenAlex's primary topic and its subfield |
| `cited_by_count` | As of the harvest date |
| `is_oa`, `oa_status` | From OpenAlex's `open_access` |
| `best_oa_license`, `primary_license` | The licenses OpenAlex gives for the best open-access location and for the primary location |
| `license_group` | `open` when `primary_license` is CC BY, CC BY-SA, CC0 or public domain, else `not_open` (decision D4; the primary location since D5) |
| `landing_page_url` | The primary location's landing page |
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
| `topic_tags` | Labels from the CommAtlas codebook (S3), for articles and reviews. Each tag records `provenance` (`human_written`, `llm_drafted_human_edited` or `llm_drafted_human_validated` or, for a model's tag on a work no person looked at, `llm_generated_unreviewed`, whose validity is the tag's score on the gold set), the model name and license when a model was involved, and the prompt and codebook hashes |
| `method_tags` | Same structure: for example survey, experiment, content analysis, interviews, computational |
| `in_gold_set` | Whether the work is in the human-coded gold set (S3) |
| `harvest` | Harvest run id, harvest date, and the CommAtlas version |
| `codes_from_version`, `codes_kept_reasons` | From 1.1.0: the version whose release first carried a work's codes; for a work that left the tagging population only because its abstract is gone or no longer English, why its codes are kept |
| `record_status`, `merged_into` | From the second version on: whether OpenAlex still returns the record (`current`), merged it into another work (`merged`, with that work's id), deleted it, gave it another source or a date before 2000 (`moved`), or has not been looked up yet (`not_checked`); such a record stays, flagged |

A separate **reliability table** gives, for each tag, Krippendorff's alpha against the gold
set and the PPI-corrected prevalence (via reliacode). A tag below alpha 0.70 is not released.
The gold codes are the cells on which the two coders agree (see below).

**The gold set.** It is 300 works, a seeded sample stratified by SJR quartile and decade
(sample v2), coded by two people under codebook 1.0.
- **Coding.** Each coder coded the 300 works alone, in one sitting, on 2026-11-21 and
  2026-11-22, and both returned their sheets on 2026-11-22.
- **The works left out.** Both left out the same 6 works, with the same reasons: 4 without a
  usable abstract, 1 whose abstract is not in English, and 1 other. So 294 works are
  compared.
- **The agreement** between the two coders is measured on those works and kept as codes and
  counts, computed with reliacode: Krippendorff's alpha, Cohen's kappa and percent agreement
  per variable, with bootstrap intervals.
- **Hand coding is finished** (the maintainer's decision, 2026-11-22). There is no recheck and
  no discussion of the differences.
- **The gold standard** for scoring the model's tags is the cells on which the two coders
  agree. A cell on which they differ is left out, so each variable is scored on the works
  where the two coders gave the same code.
- **Not measured:** each coder's own consistency, since no work was coded twice by the same
  person.

## Licenses
| Part | License |
|---|---|
| OpenAlex metadata (every field in the first table except the abstract) | **CC0 1.0** (OpenAlex releases all of its data under CC0) |
| CommAtlas tags, the reliability table, the codebook, this card | **CC BY 4.0** |
| The SJR table's two SCImago fields, from version 1.2.0 | **CC BY-NC 4.0**, by SCImago's permission: non-commercial use, cite SCImago |
| CommAtlas software | Apache-2.0 |
| Abstract text | **Not CC0 and not ours.** Abstracts are usually the copyright of the publisher or the authors, which is why OpenAlex "does not ship plaintext abstracts for legal reasons" and gives only an inverted index |

See [licenses.md](licenses.md) for the details, including the SJR columns of the journal list.

**Decision (model license, D6): Claude Haiku 5.5, frozen on 2026-11-25.** The pilot on 29
works made Claude Haiku 5.5 the planned tagger (2026-11-24), and the one-call-per-work pilot
kept it against an open-weight challenger, gpt-oss-120b, by a rule fixed before any call
(2026-11-25). The figures are in [tagging-model-options.md](tagging-model-options.md).

**The tagger, as frozen** (`data/gold/freeze_2026-11-25.json`):
- **The model:** `claude-haiku-5-5`, through Anthropic's own Messages API, every work by
  Message Batches (API version `2026-10-21`).
- **One call per work** for all 16 variables, with the codebook's seven cross-variable rules
  stated in the prompt and checked in the answer. A broken rule or an unusable answer is asked
  again once, and the last answer decides.
- **At its default sampling:** no temperature is sent (the API refuses one), and no seed.
  Adaptive thinking (`{"type": "adaptive", "display": "omitted"}`) and effort `medium` are
  sent, as the model's documented defaults. Structured output holds each answer to the codes'
  JSON Schema, and an answer may use up to 4,000 tokens.
- **How far it agrees with itself,** measured on the 29 pilot works (development figures): two
  runs on this set-up (2026-11-25) gave the same code on 28 of 29 works for `primary_topic`,
  28 for `primary_method` and 28 for `empirical`. The two runs through the compatibility
  endpoint earlier that day agreed on 29, 28 and 28.
- **How far it agrees with itself on the gold works** (the [validation plan](validation-plan.md),
  step 5): the 294 gold works were tagged again inside the population run and compared with the
  gold run. `primary_topic` 92.9% (alpha 0.92 [0.89, 0.95]), `empirical` 95.9% (0.88),
  `primary_method` 89.5% (0.88), `method_existing_data` 97.3% (0.88); the other 26 released
  flags and topics 95.9% to 100% (alpha 0.82 to 1.00). This is reported only; it gates nothing
  (`results/population_v1_repeatability.json`).
- **The population run** (2026-11-25 to 2026-11-26): 189,516 works in 19 slices of 10,000, one
  after another. Every work has every code: no request failed, no answer was cut off, and 75
  answers (0.04%) were asked again for a broken rule. 189,590 of the 189,591 batch requests read
  the 1-hour cache. The cost was $46.29, warm-ups included (`results/population_v1_run.json`).
  Every row records the model, its license, the prompt and codebook hashes, the run, the slice
  and the provenance `llm_generated_unreviewed`.
- **The gold set was tagged once and scored once** (2026-11-25): 29 tags meet the 0.70 bar,
  9 of them with the interval's lower end under it, 6 fail, and 3 are "not validated": fewer
  than 5 works are marked present in the gold codes. The table is in
  [tagging-model-options.md](tagging-model-options.md).
- **The maintainer's decisions on the failing tags** (2026-11-25), with the merge's rule fixed
  before its figure existed ([validation plan](validation-plan.md), section 3):
  - **One merge.** `method_computational` and `method_secondary_archival` become one flag,
    `method_existing_data`: the analysis of existing data or records, by computational or
    archival methods. It is present when either flag is present.
    - Its gold cell is rebuilt from each coder's own codes, and it is kept only where the two
      coders' merged values agree.
    - It was scored once against the gold run: **alpha 0.71 [0.58, 0.82]** on 290 works, with
      38 gold positives and 37 model positives. It is released, marked "passes, interval below
      0.70".
  - **The other failing and not-validated tags are dropped** (the table below).
  - **The main variables keep every category.** `primary_topic` and `primary_method` pass as
    variables, so every code stays, `not_communication` among them.
  - **The model codes every variable,** since its prompt is frozen. The internal table keeps
    every column, and the release leaves the dropped ones out.
- **The released tags (30):**
  - the main variables `primary_topic`, `empirical` and `primary_method`;
  - 8 method flags, the merged one among them;
  - 19 topics, read as a set from the three topic variables.

  `secondary_topic_1` and `secondary_topic_2` are released only as part of the topic set.
  The list, with every tag's figures, is `results/release_tags_v1.json`.

| Tag not released | Works | Alpha [95%] | Present: gold / model | Why |
|---|---|---|---|---|
| `method_computational` | 292 | 0.69 [0.38, 0.91] | 12 / 8 | Fails the bar; merged into `method_existing_data` |
| `method_secondary_archival` | 291 | 0.67 [0.50, 0.80] | 29 / 31 | Fails the bar; merged into `method_existing_data` |
| `method_case_study` | 287 | 0.66 [0.50, 0.79] | 31 / 32 | Fails the bar; dropped |
| `topic_media_effects` | 294 | 0.65 [0.47, 0.80] | 19 / 31 | Fails the bar; dropped |
| `topic_global` | 294 | 0.62 [0.45, 0.76] | 25 / 30 | Fails the bar; dropped |
| `topic_theory_critique` | 294 | 0.60 [0.44, 0.73] | 27 / 38 | Fails the bar; dropped |
| `method_other` | 294 | not validated | 2 / 11 | Fewer than 5 gold positives; dropped |
| `topic_other` | 294 | not validated | 0 / 9 | Fewer than 5 gold positives; dropped |
| `topic_not_communication` | 294 | not validated | 2 / 10 | Fewer than 5 gold positives; dropped. `not_communication` stays a code of `primary_topic` |
- **If Haiku's tags are released,** they carry Anthropic's terms, the exception recorded in
  [licenses.md](licenses.md).
- **Scoring.** The tags are scored by the [validation plan](validation-plan.md), fixed before any
  model tag existed. It also says what happens if the frozen model is retired.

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
- **Which license (P15 D5).** The license is the primary location's: the version of record,
  whose abstract OpenAlex usually holds. The table also keeps the best open-access location's
  license, which S2 used.

The S1 comparison that led to this choice is below.

| | A. Store abstracts | B. IDs and derived tags only | C. Ship a rebuild script |
|---|---|---|---|
| Ease for users | Best: one download | Users who need the text must fetch it themselves | One extra command, which needs a free OpenAlex key |
| Legal risk | Highest: redistributing copyrighted text | Lowest | Low: CommAtlas redistributes no text |
| Reproducibility of tags | Best | Weaker: OpenAlex can change or drop an abstract | Good with a SHA-256 of each tagged abstract |

## Where the texts were processed
A work's title and abstract are sent to a model only to tag it. Where each went:

| Texts | Sent to | When |
|---|---|---|
| The 29 pilot works (the development set) | Claude Haiku 5.5, through Anthropic's API | 2026-11-24 |
| The 29 pilot works, one call per work | Claude Haiku 5.5, through Anthropic's API (its OpenAI-compatible endpoint), twice | 2026-11-25 |
| The 29 pilot works, one call per work | gpt-oss-120b through OpenRouter, served only by Parasail (`parasail/fp4`), twice. Every request required OpenRouter's data-collection setting "deny" and zero data retention, with no fallback to another provider. The terms were read on 2026-11-25: Parasail's privacy policy (8 September 2026) and terms (10 November 2025), and OpenRouter's privacy policy (31 August 2026); see [licenses.md](licenses.md) | 2026-11-25 |
| The 29 pilot works, one call per work | Claude Haiku 5.5, through Anthropic's own Messages API by Message Batches (runs c and d), twice. Anthropic's batch page: "Batch results are available for 29 days after creation." | 2026-11-25 |
| The 294 gold works (titles and abstracts), one call per work, once | Claude Haiku 5.5, through Anthropic's own Messages API by Message Batches, under the frozen set-up (`data/gold/freeze_2026-11-25.json`). The terms are in [licenses.md](licenses.md), read on 2026-11-24 and 2026-11-25 | 2026-11-25 |
| The 29 pilot works and the 294 gold works (ids, titles, abstracts only) | A private Kaggle dataset, read by a private Kaggle kernel that runs the open models on Kaggle's GPUs. Nothing the kernel reads or writes is public, and its logs hold no title or abstract | 2026-11-24 |
| The population: 189,516 works (titles and abstracts), one call per work, once, in 19 slices | Claude Haiku 5.5, through Anthropic's own Messages API by Message Batches, under the frozen set-up, with the maintainer's approval and a $100 cap (spent: $46.29). Each warm-up sent only an invented text. Anthropic's batch page: "Batch results are available for 29 days after creation." The terms are in [licenses.md](licenses.md) | 2026-11-25 20:10 to 2026-11-26 01:33 UTC |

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
- **Three journals stop in 2021.** *Reti Saperi Linguaggi*, *Comunicazione Politica* and
  *Visual Ethnography* are harvested by OpenAlex source id, because their sources list no
  ISSN. OpenAlex attaches no work after 2021 to those sources, so the journals' later works
  are missing unless OpenAlex adds them.
- **Publisher names** in OpenAlex are sometimes out of date; `journals.csv` keeps the current
  publisher.
- **Declared language** is sometimes wrong (see above).
- **Abstract coverage** varies by year and publisher, and the open-license share decides how
  many abstracts the release can ship.
- **Counts drift:** OpenAlex changes daily, so each release records its harvest dates.
- **The gold set was coded in one sitting per coder**, and each coder's own consistency was
  not measured. A check by blocks of the sheet's order found no change beyond chance.
- **The gold standard keeps only the cells on which the two coders agree.** The works on which
  they differ are often the harder ones, so a model's agreement with the gold standard can be
  higher than it would be on every work.

## Ethics
- No human subjects; all data is published bibliographic metadata.
- The topic and method tags describe works, not people.
