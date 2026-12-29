# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added (the reporting study: what articles say about reliability, data, code and preregistration)
- **The plan** ([docs/reporting-study.md](docs/reporting-study.md)), fixed before anyone read a
  text, and **the codebook** (`codebooks/commatlas_reporting.yaml`), with fourteen variables coded
  from full texts. It is version 1.1 since the pilot of 20 works.
- **The lists** (`data/reporting/`): the seeded orders of 16,169 open-license works in 15 cells,
  with the sample of 1,000 and the pilot of 20, the frame's counts, and the fixed list of terms.
- **`commatlas reporting frame`, `list` and `draw`** count the frame, read which works have a full
  text and which license, and draw the orders.
- **`commatlas reporting setup`, `download`, `recheck` and `status`** get the texts from OpenAlex's
  content address, at most 90 files and $0.90 a day inside the free allowance, one at a time. The
  downloader goes on by itself (`--detach`), takes no file on the 11th and 12th of a month, never
  asks twice for a file it has, and stops when its drive is gone. It also stops for a decision when
  more than 25% of the study's texts are in another language, or more than 15% of the English ones
  cannot be used. The texts are read and never shipped.
- **`commatlas reporting key-scan`** looks for the OpenAlex key in files and prints counts only.
- **The pilot's commands:** `commatlas reporting kit` writes local reading pages, with the fixed
  list's terms marked, the coder guide and one `.xlsx` sheet per coder; `check-sheet` checks a sheet
  that came back; `read` has Claude Haiku 5.5 code the works with the frozen set-up of CommAtlas's
  tags, and sends nothing before every coder's sheet has passed its check; `compare` and `decide`
  settle the differences; `freeze` writes the study's set-up once.
- **`commatlas reporting read --setup a|b|c` and `choose`** compare three set-ups on the pilot: Claude
  Haiku 5.5 at medium and at high effort, and Claude Sonnet 5.6. The sheet of new differences names
  no set-up, and no result is shown before every one of them is decided. The rule for choosing is in
  the plan. `data/evidence/anthropic_prices_2026-12-25.json` holds both models' prices.
- **The study's set-up** (`data/reporting/freeze_2026-12-25.json`) is Claude Sonnet 5.6 at medium
  effort. By the rule fixed before the test Claude Haiku 5.5 stays; the maintainer departed from it
  after seeing the counts, and the plan says why (section 10, items 18 and 19). Haiku codes the same
  1,000 works, and its results stand beside Sonnet's. `freeze` records both set-ups, and refuses one
  that the rule does not give unless `--departure` names the place in the plan.
- **The gold set** (`data/reporting/gold_v1.json`): 150 works of the sample, drawn on 2026-12-29 by
  the plan's rule from the 379 usable texts that were there, and the 50 of them for a second coding.
  Ids, groups and places only. What the plan had left open was written into its section 10 first
  (items 21 to 29).
- **`python -m commatlas.study`** starts the study's steps after the pilot:
  - `gold halves`, `draw`, `kit`, `sitting` and `lock`: the draw, the pages and the coder's sheet, what
    is still missing after a sitting (cells, never a code) with a dated copy, and the lock, which
    makes a sheet's SHA-256 public;
  - `second kit`, `zip`, `training-compare`, `again-kit`, `source-kit` and `source-check`: a second
    person's folders and training, the first coder's second coding if there is no second person, and
    the check of 30 works against the article's own page;
  - `sample read`: both frozen set-ups read the sample by Message Batches, in slices, for at most $35
    together. It sends nothing before both gold sheets are locked, every text has its final status
    and everything is as frozen;
  - `figures score` and `compute`: the scoring, which runs once, and the shares with their intervals,
    also corrected for the model's errors.
- **`scripts/second_reporting_figures.py`** computes the scores and the main figures again and shares no
  code with the package. **`scripts/simulate_reporting_study.py`** draws studies from an invented
  frame whose true shares are known and counts how often the intervals hold them
  (`results/reporting_simulation_v1.json`).
- **`commatlas tag` and the batch runs** take the cross-variable rules of the codebook they are given.
  The prompt of the CommAtlas codebook is unchanged.

### Added (a monthly draft closed without a merge)
- **`commatlas monthly withdraw --version V --pr N --reason TEXT`** takes back the last delivered
  version, when its draft pull request was closed without a merge: the next run then compares
  with the version before it and builds the same number again. It sends no request, writes the
  store's state once and moves no file. It refuses any version but the last delivered one, another
  pull request's number, an empty reason, a version that an unfinished run compares with, and a
  version before it whose files are missing. The codes already made stay in the codes store, so no
  work is tagged twice for the same text.
- **`commatlas page history --withdrawn N=PACK`** accepts the files of a version taken back in its
  own pull request, N, and in no other ref: the Hub lists a closed pull request's files for good.
  Every other file that no released version has is refused, as before.
- **`commatlas monthly public`** says whether the store's last delivered version, which the next
  run compares with, is the version that the dataset's `main` holds, asked signed out. The monthly
  job asks it first and starts no run unless they are the same.
- **`commatlas monthly versions`** lists the versions the store's state holds as delivered, and
  those taken back with their pull request and pack.

### Changed (the repository made public, 2026-12-17)
- **Removed internal development notes and the roadmap from the repository,** and the internal
  numbers that pointed to them from the docs, the code, the tests and the review notes. No code,
  quartile, decision or other value changed, and the released journals table is the same.
- **SCImago's second answer** (2026-12-16) is recorded in `docs/licenses.md`: the ranks and the
  quartiles in other SJR categories may be public in this repository and its history too, for
  non-commercial use, under CC BY-NC 4.0, with SCImago cited. Releases of the dataset still
  carry only the membership and the Communication quartile.
- **`NOTICE`,** with the README and `docs/licenses.md`, names the tracked files that hold
  SCImago's values and their terms; Apache-2.0 covers the code only.
- **The card's contact paragraph** names two routes for questions, corrections and removal
  requests: the dataset's Community tab, and this repository's issues.
- **The README** describes version 1.2.0 and this repository, says which commit each
  version's tag marks, and says that the pull-request numbers in older commit messages (#1 to
  #29) belong to the earlier private repository.
- **CI** runs Python 3.10 to 3.13 on every pull request and every push to `main`.

### Added (version 1.2.0: the SJR table, 2026-12-12)
- **The SJR table** (`sjr.parquet`, `sjr.csv.gz`, a configuration on the Hub), in every release
  from version 1.2.0 on: one row per row of the journals table, with each journal's membership
  in the SJR 2025 "Communication" category and its quartile there, under CC BY-NC 4.0 by
  SCImago's permission of 2026-12-03 (non-commercial use, cite SCImago). Its identifiers
  (`name`, `journal_key`, `openalex_source_id`, `issn_l`), copied from the journals table, are
  CC0 1.0. No table carries a rank or an SJR value.
- **The card** has a section "The SJR table" with SCImago's citation, rows for the table, and a
  rewritten SCImago paragraph; `LICENSES.md` has the table's row and the line that
  `inclusion_reason` and `journal_origin` (`sjr`) stay CC0 as CommAtlas's own selection rule.
- **The release check** refuses a quartile in any other table, a rank or an SJR value in any
  table, and the SJR table's SCImago fields under any license but CC BY-NC 4.0.
- **`commatlas monthly carry --version V`:** a version that carries the last delivered
  version's data unchanged (no pull, no tagging), its tables byte-equal to that version's, with
  the tables the code adds; the release check compares them by SHA-256. Version 1.2.0 carries
  1.1.1. **`commatlas monthly next`** says which version the next run builds.
- **`commatlas release zenodo-description`:** the description of a version's Zenodo record,
  rendered from its manifest; 1.1.0's renders to the text on its record, byte for byte.

### Changed (version 1.2.0, 2026-12-12)
- **`rebuild_sjr.py` adds `sjr_value`,** the export's SJR indicator with a decimal point, beside
  the edition, quartile and rank; its docstring says what the SJR table now carries.
- **The Kaggle copy leaves the SJR table out** (a Kaggle dataset takes one license); its
  description and sources say where the table is.
- **A minor release before its Zenodo DOI** says that its own record follows, in the card and
  the workbook, instead of saying it has none.
- **Version 1.2.0's own DOI,** `10.5281/zenodo.25138315`, reserved on its Zenodo draft: the
  card cites it, beside the DOI of all versions.
- **Kaggle version 3 is 1.2.0,** listed in `kaggle_meta.KAGGLE_VERSIONS`.

### Added (a full-text count, 2026-12-12)
- **`commatlas fulltext count`:** the open-license articles and reviews of the tagging scope in
  a version's works table, by year group (no request), then one count through the cost-capped
  client of those for which OpenAlex holds a cached PDF or a parsed TEI XML. It reads and
  downloads no full text. The first count is in `data/evidence/`.

### Changed (no AI lines, no bot merges, 2026-12-12)
- **No Dependabot version updates:** `.github/dependabot.yml` is removed, and its security
  updates are off. Action versions are bumped by hand, each pinned to a full commit SHA. A
  local `commit-msg` hook refuses AI attribution lines and bot sign-offs.

### Changed (SCImago's answer, 2026-12-03)
- **SCImago's answer is recorded** in `docs/licenses.md`. Each journal's membership in the SJR
  2025 Communication category and its quartile in that category may be redistributed, for
  non-commercial use with SCImago cited, under CC BY-NC 4.0, only in a separate table and never
  with ranks or SJR values. No release or pack changes yet.

### Changed (the maintainer's answers after the first monthly run, 2026-12-01)
- **The re-tagging key is the normalized text:** the SHA-256 of the text the model reads after
  Unicode NFKC, lower case, punctuation removed, spacing collapsed and a leading heading word
  of the abstract (`abstract`, `summary`) dropped. A work whose text changed only in
  formatting, or lost a leading "Abstract", keeps its codes from the earliest version that has
  them. `commatlas monthly rekey` re-keys the codes store, every row kept and every stored
  plain key checked against its text first; the old store is kept beside it.
- **Codes kept outside the tagging population:** a work tagged before that loses only its
  abstract, or whose abstract is no longer English, keeps its codes, marked by the new works
  columns `codes_kept_reasons` and `codes_from_version` (the version whose release first
  carried a work's codes, on every tagged work).
- **Merged, moved and deleted records leave the tagging population** under the new untagged
  reason `record_not_current`, and lose their codes (kept in the changes table).
- **Every hash column says exactly what it hashes** (the text, the normalization, the
  encoding), in `fields.csv` and on the card, with a test that recomputes each from its
  description.
- **The card** gains the kept codes, the codes by the run that made them, one row per monthly
  run in "Where the texts went", the re-tagging rule's new key and OpenAlex's JMLE fix of
  2026-11-27. The release check checks `codes_from_version` and the kept codes.

- **Version 1.1.0's own DOI,** `10.5281/zenodo.24723625`, reserved on its Zenodo draft: the
  card cites it, beside the DOI of all versions.

- **Kaggle:** the page's sources name the version's own harvest sentence (a monthly
  version's re-pull too), and the update frequency is monthly.

### Added (2026-12-01)
- `commatlas monthly run --plan-only`: the tagging's slices and projection (the earlier runs'
  mean cost a work, and the worst case) before any model call.
- `commatlas release card`: a card-only change to a built pack, by committed code, for a
  version's own DOI.

### Added (the monthly update, 2026-11-26)
- **`commatlas drift`:** the drift measurement. A seeded sample of the works tagged in 1.0.0,
  read again by free single-record lookups (at most 220 calls, each logged with the work id
  masked); each change of a title or an abstract is counted as formatting, word order,
  different words, or added or removed, with Wilson intervals. The first measurement (200
  works) found 46 changes, 4 of them formatting, so the re-tagging rule keeps the plain hash
  (`results/abstract_drift_2026-11-26.json`, validation plan section 4b).
- **`commatlas monthly`:** `init` makes the update's store on the data drive (a copy of
  1.0.0's internal tables and the codes store); `run` makes one update in stages that resume:
  the estimate, the 24-month re-pull, the harvest check, normalize with the JMLE rule and the
  language check, the works no longer returned (at most 500 free lookups: merged, deleted,
  moved or found), the merge, the diff, the works to tag, the tagging by the frozen set-up in
  slices under a cap with the population run's stop rule, the build and the release check;
  `report` writes the diff report (counts only).
- **The codes store** keeps every set of codes with the SHA-256 of the text it was made from,
  so a work is tagged again only when its title or abstract changes.
- **The release from the second version on:** the `changes` table (one row per work and kind of
  change, the old codes of a retagged or untagged work beside it), in Parquet, as a gzipped
  CSV, in `fields.csv` and on the card; `record_status` and `merged_into` on works (a record
  OpenAlex no longer returns stays, flagged); the untagged reason `tags_pending`; a version
  without a Zenodo record of its own is cited by the DOI of all versions. A work counts as
  changed only by its title, its abstract, a field that decides the tagging population, or its
  status. A new `updated_date` alone is not a change (it moved for 198 of the 200 works of the
  drift measurement in 15 days): it writes no row, and the diff report counts it in one line.
- **A release is built only from committed code.** The build refuses to run when `src`,
  `pyproject.toml` or `uv.lock` differ from HEAD, or `src` holds a file git does not track; the
  manifest records the commit, and the release check requires it from the second version on.
  A monthly run records the commit of each start and refuses to start from such code.
- **The Kaggle copy from the version after 1.0.0** leaves out `works.csv` while the start-here
  CSV is the whole works table (their SHA-256 is compared, `works.csv.gz` unpacked), so Kaggle
  does not hold the same table twice; the description names the start-here CSV instead. The
  `changes` table has its file description.
- **`release check --pack-root` and `release kaggle --pack-root`** read a pack outside
  `data/release` (a monthly pack on the data drive), with its inputs file beside it.

### Fixed (the usage log's cursors, 2026-11-26)
- **Every cursor after a first page is masked, whatever its encoding.** The mask looked for
  the cursor as OpenAlex gives it, but the URL carries it percent-encoded, so a cursor with
  base64 padding (`=`, `%3D` in the URL) was logged as it was. The first monthly run logged 50
  such cursors among its 866 rows. They were masked in the log before it was committed (only
  that column of those rows), and the log as written is kept outside the repository's tracked
  files.

### Fixed (the monthly pack's harvest dates, 2026-11-26)
- **A monthly version gives the days its window was pulled again in UTC, from the window's
  harvest manifests,** in the manifest and on the card. They used to give the run's date, which
  differs when a run is dated by hand or resumes on a later day. The trial run dated
  2026-11-26 pulled its window on 2026-11-27 (UTC). A run that spans days gives the range.

### Changed (version 1.0.0's record, 2026-11-26)
- **Version 1.0.0 is not rebuilt from the current code.** Its data files were built from commit
  `5619f03` at 15:47 UTC on 2026-11-26, three minutes after that commit was merged and before
  the next merge, which changed only the card. The files at the tag `v1.0.0` and on Zenodo are
  its record. Its manifest names no commit, because that field came later, so the release
  check asks for one only from the next version on.

### Changed (the usage log, 2026-11-26)
- **The harvest logs each page after the first with its cursor masked.** OpenAlex's cursors
  encode the last work id of the page before; rows logged before this change still hold them.

### The dataset's version 1.0.0, public (2026-11-26)
- **Hugging Face:** `obadakr/commatlas`, public, with the tag `v1.0.0`. It is the working
  copy, and the monthly updates will follow it.
- **Zenodo:** the version's DOI is `10.5281/zenodo.24564818`, and the DOI of all versions is
  `10.5281/zenodo.24564817`. The record holds 19 files, the same bytes as at the tag, and no
  abstracts.
- **Kaggle:** `obadakraishan/commatlas`, public.
- **README:** the status, the addresses and the DOIs.

### Changed (the Kaggle copy's CSVs, 2026-11-26)
- **Kaggle unpacks gzipped files** when it processes a dataset: `works.csv.gz` becomes
  `works.csv`, and so on for the six tables. The Kaggle folder (`release kaggle`) now holds
  each table's CSV unpacked, under the name Kaggle gives it. Its check holds each one, by
  SHA-256, to the pack's `.csv.gz` unpacked, and requires the file list and the description to
  name the files as Kaggle shows them. The description says that Kaggle unpacks them, and the
  file description of `works.csv` says it is the same file as `00_start_here_works.csv`.

### Changed (the Kaggle tags, 2026-11-26)
- **The Kaggle page's tags** are social science, tabular and text. "text data" was not one of
  Kaggle's own tags: the check against Kaggle's dataset listing, made before anything is
  created, refused it, and Kaggle refuses a whole update over one unknown tag. "text" is the
  closest of its tags (11,871 datasets carry it).

### Changed (the DOI of all versions, 2026-11-26)
- **The concept DOI:** `citation.CONCEPT_DOI` is `10.5281/zenodo.24564817`, which Zenodo gave
  when it published version 1.0.0's record (`10.5281/zenodo.24564818`). The card's "How to
  cite", and so the Kaggle description, now ends with "Cite the version you used. Version
  1.0.0: … All versions: …", and the card's check requires that line.
- **What Zenodo allows, corrected.** "What a removal reaches" said that a Zenodo record is
  permanent 30 days after publication. Zenodo's help page "Manage files" says that the owner
  can edit a published record's files for 30 days, and that after that Zenodo changes files
  only in justified cases, such as copyright infringement or exposure of personal data, through
  its support. The card now says so, and that after the 30 days a request about copyright or
  personal data is passed to Zenodo's support. This replaces "permanent" in the two entries
  below.

### Changed (the final card of 1.0.0, 2026-11-26)
- **The DOI:** `citation.DOI` is version 1.0.0's DOI, reserved on Zenodo, and the publisher in
  the APA citation and the BibTeX entry is Zenodo. The card says that the working copy and the
  monthly updates are on Hugging Face. `citation.CONCEPT_DOI` (the DOI of all versions) adds
  the line "Cite the version you used. Version 1.0.0: … All versions: …" once it is set. The
  citation functions read the DOI when they are called.
- **The card is final:** no `DRAFT` mark. Its check now refuses a `DRAFT` mark, a placeholder
  DOI, and a card without the DOI.
- **"What a removal reaches"** ends with what earlier versions keep, the re-creation of the
  Hugging Face dataset and its Kaggle copy on a request for removal from every version, and the
  Zenodo record that stays as published after its first 30 days.
- **The workbook's Read me sheet** says where the DOI and the working copy are.

### Changed (the card before the private upload, 2026-11-26)
- **The card's `license_link`** is the https address of `LICENSES.md` on the dataset
  (`https://huggingface.co/datasets/obadakr/commatlas/blob/main/LICENSES.md`). The Hub takes a
  bare file name only for `LICENSE` or `LICENSE.md`, and its validator refuses any other
  ("must be a valid https URL"). The card's check requires the address and the file.
- **The card and `LICENSES.md` follow the configurations.** With the gold table switched on
  (`release build --with-gold`), they list its files, give it a row in "Start here" and in
  "Contents and counts", a paragraph in "Reliability" and a license row (CC BY 4.0, its `id`
  CC0). With it off, the card says the gold codes are not part of the release.
- **The card says what a removal reaches** (the Zenodo record, deposited at the public
  release, is permanent 30 days after publication; a removal applies to Hugging Face, Kaggle and
  every later version), and that OpenAlex updates abstracts over time, so
  `rebuild_abstracts.py` can report some works as "changed". The DOI note names the Zenodo
  record as the DOI's source.
- **The workbook has one fixed time** (its zip entries and core properties, the harvest's
  first day; `access.fix_times`), so the same table always gives the same bytes.
- **README:** the AI-use section is removed.
- **Version 1.0.0 is on Hugging Face as a private dataset** (`obadakr/commatlas`) for the
  maintainer's look, with the gold table switched on; nothing is public.
- **The validation plan** (section 4b): before the monthly update switches the re-tagging
  rule on, about 200 seeded free lookups measure how often abstracts change.

### Added (the release pack of version 1.0.0, 2026-11-25; nothing published)
- **`commatlas release build`** (`src/commatlas/pack.py`, `fields.py`, `access.py`): the pack in
  `data/release/VERSION/` (gitignored), from the internal tables:
  - six tables as Parquet and gzipped CSV: `works` (the default; every not-excluded work, the
    30 released tags for the tagged ones, empty tag cells for the others, never 0, and
    `untagged_reasons`), `abstracts` (the open-license abstracts, with what each license asks
    for), `journals` (no SJR quartile, rank or value; an `inclusion_reason`), `exclusions`,
    `reliability` (with the repeatability beside each tag), and `gold` (built beside the pack,
    switched off);
  - OpenAlex's own topic columns are renamed `openalex_topic`, `openalex_subfield` and
    `openalex_field`, so that `primary_topic` is always the tag;
  - the easy-access layer: the start-here CSV (the whole works table), the workbook with Read me
    and Fields sheets (a seeded 1,000-work sample past 100 MB), `fields.csv` and `codebook.csv`;
  - an open abstract whose text writes out an SJR quartile or rank is left out (8 works);
  - the card (`src/commatlas/dataset_card.md`, Start here first) and `LICENSES.md`, filled from
    the pack; the citation defined once (`src/commatlas/citation.py`), with a DOI placeholder.
- **`commatlas release check`** (`src/commatlas/pack_check.py`): every rule of the pack (ids
  against the internal tables, code counts against the population summary, empty tag cells, no
  SJR value, open abstracts only and their hashes, no tag not released, every CSV equal to its
  Parquet table row for row, the card's checks).
- **`commatlas release kaggle`** (`src/commatlas/kaggle_meta.py`, `cover.py`): the Kaggle folder,
  prepared only: hard links to the pack's files but the card, `dataset-metadata.json` (license
  `other`, the start-here CSV first) and a 560 by 280 cover drawn by code.
- **`commatlas release rebuild-check`**: `rebuild_abstracts.py` live, at most 10 free lookups,
  logged (`results/rebuild_abstracts_live_check_1.0.0.json`).
- **`commatlas page visibility | history | headings`** (`src/commatlas/hfpage.py`): the
  signed-out checks of the dataset's page, for the publish steps; a small file kept outside LFS
  is matched by its git blob id.
- **The rebuild scripts** (`scripts/rebuild_abstracts.py`, `scripts/rebuild_sjr.py`): standalone,
  standard library only, Apache-2.0; they ship in the dataset.

### Changed (2026-11-25)
- **`OpenAlexClient.get_json(log_url=...)`:** a lookup whose URL names a work is logged under a
  masked URL, so the tracked usage log holds no work id.
- **`docs/licenses.md`:** the release's licenses, the refreshed list of tracked files with SJR
  values or gold-cell labels; `docs/validation-plan.md`: the re-tagging rule.

### Changed (the failing tags decided and the population run, 2026-11-25)
- **`commatlas score`: the rule of few positives counts each side apart,** as the validation
  plan says. A flag or topic marked present on fewer than 5 works by the reference or by the
  model is "not validated". Each tag's row gains `present_by_side`. The gold scoring stays as
  written, and no figure changes; under the plan's reading, its three tags with under 5 gold
  positives are "not validated".
- **`commatlas coding gold-standard`** checks its two sheets through a helper that
  `release merged` shares. Its behaviour is unchanged.

### Added (the failing tags decided and the population run, 2026-11-25)
- **`commatlas release`** (`src/commatlas/release.py`):
  - `merged`: the merged flag `method_existing_data`, from `method_computational` and
    `method_secondary_archival`. Its gold cells are rebuilt from each coder's own codes and
    scored once against a run, by the rule fixed before the figure;
  - `tags`: the list of tags released, with figures, verdicts and reasons;
  - `by-category`: a diagnostic of the main variables' agreement per category.
- **The decisions on the failing tags** (`results/gold_v2_existing_data.json`,
  `results/release_tags_v1.json`, `results/gold_v2_main_by_category.json`):
  - `method_existing_data` scores alpha 0.71 [0.58, 0.82] and is released;
  - 30 tags are released and 9 dropped;
  - `docs/validation-plan.md` records the decisions with their date.
- **`commatlas tag` options:**
  - `--works population --slice K [--slice-size N]`: one slice of the population, in id
    order;
  - `--same-as RUN_DIR --freeze FILE`: refuses to run when any fixed setting differs from the
    gold run's manifest or from the freeze file (the hashes, the model, the settings, the
    reliacode commit and the price table's SHA-256);
  - `--warm-up-factor`: a batch run's warm-up text as a multiple of its longest text (1.35 for
    the population).
- **`commatlas population`** (`src/commatlas/population.py`):
  - `plan`: every slice's sizes, batches, warm-up and cost limit, with its command
    (`results/population_v1_plan.json`);
  - `check`: the stop rule before each slice, the projection against the $100 cap, a cache
    rate under 80% reported, and the cap guard;
  - `table`: the model's codes, one row per work, with the merged flag and the provenance
    (gitignored);
  - `repeat`: the gold works in the population run against the gold run.
- **The population run** (`results/population_v1_run.json`, `results/population_v1_summary.json`,
  `results/population_v1_repeatability.json`):
  - 189,516 works in 19 slices on the frozen set-up, 2026-11-25 to 2026-11-26;
  - $46.29 of the $100 cap, every work with every code;
  - 189,590 of 189,591 batch requests read the cache;
  - the 294 gold works agree with the gold run on 92.9% (`primary_topic`) and 89.5%
    (`primary_method`).

### Changed (the native pilot, the freeze and the gold run, 2026-11-25)
- **reliacode is pinned to commit `b73f389`**, which adds `AnthropicBackend` (Anthropic's own
  Messages API, with prompt caching, thinking, effort and structured output, each sent and
  recorded), `code_in_batches` (the Message Batches API, with a state file and a resume that
  never pays twice) and ledger version 3 (cache counts, batch ids, and cache and batch prices).
  No new dependency. The codebook hash, the unit prompt's hash (version 1) and all 16
  per-variable prompt hashes are unchanged, and the one-call-per-work pilot's scores are
  reproduced with no difference.

### Added (the native pilot, the freeze and the gold run, 2026-11-25)
- **`commatlas tag --backend anthropic`**: Anthropic's own Messages API, with `--cache`,
  `--thinking`, `--effort` and `--api-version` sent as given and recorded in the manifest and
  every ledger line. **`--batches`** sends every work by Message Batches, one call per work,
  with a state file per run, a synchronous warm-up on an invented text before each round, one
  resubmission of expired or failed requests, and a resume that never pays twice
  (`--adopt-batch` and `--resubmit-unconfirmed` for a batch whose creation was not confirmed).
  `--prices FILE` reads a dated price table with cache, batch and long-prompt prices. The dry
  run gives the requests' bytes and the batches they need.
- **`commatlas score`**: warm-ups are counted apart; each batch's use of the cache (read,
  written, neither), its tokens, cost and time; the native settings and the endpoint of every
  call; cut-offs at `max_tokens`; the matching cells per tag between two runs; and
  `--accept RUN RUN`, the rule that accepts the native set-up.
- **The pilot on the native set-up** (`results/pilot_v1_native_development_scores.json`): runs
  c and d met the rule fixed before any call.
- **The freeze** (`data/gold/freeze_2026-11-25.json`) and **the gold run, tagged once and
  scored once** (`results/gold_v2_scores.json`): 29 tags meet the 0.70 bar (9 with the interval
  below it), 6 fail and 3 are not validated. The proposals for the failing tags are in
  `docs/tagging-model-options.md`, with their counts in `results/gold_v2_failing_tags.json`.
- **The population's budget** (`data/evidence/population_budget_2026-11-25.json`) and Claude
  Haiku 5.5's price table (`data/evidence/anthropic_prices_2026-11-25.json`).
- **Records:** the SCImago request as sent and the OpenAlex ticket as filed (2026-11-25), with
  SCImago's pages as read that day in `docs/licenses.md` and the data card.

### Changed (one call per work, 2026-11-25)
- **reliacode is pinned to commit `c69b4e8`**, which adds request fields (`temperature=None`,
  `extra_body`, reasoning tokens) and one call per unit with rules across variables. The
  codebook hash and all 16 per-variable prompt hashes are unchanged.
- **`--no-temperature` now uses reliacode's own `temperature=None`.** The commatlas wrapper
  that left the field out is retired.

### Added (one call per work, 2026-11-25)
- **The one-call-per-work pilot** (`results/pilot_v1_unit_development_scores.json`): Haiku
  5.5 and gpt-oss-120b, twice each, on the 29 pilot works. By the rule, Haiku stays the choice;
  no work broke a rule. The table, the measured tokens and costs, and the population estimates
  are in `docs/tagging-model-options.md`. The data card and `docs/licenses.md` record where the
  texts went (Anthropic; OpenRouter, then Parasail), with the terms read and dated.
- **The rule for the choice between Haiku 5.5 and gpt-oss-120b,** fixed before the pilot's
  runs in `docs/tagging-model-options.md`, with gpt-oss's provider (Parasail, through
  OpenRouter) chosen by reading its terms. gpt-oss's temperature is left out, as OpenAI
  recommends 1.0, instead of the 0 planned earlier. The dated endpoint listing is kept in
  `data/evidence/`.
- **The cross-variable rules as reliacode `Rule`s** (`coding.cross_variable_rules`): seven
  sentences in codebook 1.0's own words, with exactly the checks of `coding.rule_problems`
  (tested on a seeded draw of 20,000 rows). No rule is new. The unit prompt's hash is pinned in
  a test.
- **`commatlas tag --recipe per_unit`**: one call per work for all 16 variables, with the
  cross-variable rules stated in the prompt and checked in the answer (reliacode's
  `recipe="per_unit"`). A broken rule is asked again once; if the last answer still breaks
  it, the variables it names are missing with the reason. The manifest records the unit
  prompt's hash, its version and the rules. A work's tokens are on its first row, so a sum
  over the rows counts each call once.
- **Each start's record** (`invocations.jsonl`) gains the ledger's cost, the kinds of problem
  behind every second ask, and who served the answers, with the prompt tokens read from a
  cache. These are counts only, read from reliacode's log lines and the answers' `provider`
  and `usage` fields.
- **`commatlas score` additions:**
  - **Missing codes by kind of reason:** a broken rule (by number), an answer that is not
    JSON, a field left out, a code outside the variable's codes, a refusal for the context.
  - **Works breaking a rule:** the works whose final codes break one, or with a code missing
    because the last answer broke one.
  - **Each run's record** gains the second asks and their kinds, the answers cut off by the
    limit, the reasoning tokens, the tokens per work, the settings as the answers record
    them, who served the answers, the cached prompt tokens, the cost and the time.
  - **The rule for the choice** (`--champion RUN RUN --challenger RUN RUN`), as fixed in
    `docs/tagging-model-options.md`. The first pilot's scores are reproduced unchanged.
- **`commatlas tag --extra-body JSON`**: extra request fields, such as a provider's routing or
  a reasoning setting, sent with every request and recorded in every ledger line.

### Added (the tagging pilot, 2026-11-24)
- **`commatlas score`**: tagging runs against reference codes, by the validation plan.
  - **Per tag:** reliacode's alpha and kappa with intervals, percent agreement, works, counts,
    missing codes, and the verdict at alpha 0.70 (fewer than 5 positives is "not validated").
  - **For several runs:** each pair's cells where only one matches the reference, and their
    agreement with each other.
  - **For each run:** its breaks of the cross-variable rules, and its calls, tokens and rate.
  - **The reference** is the gold standard's files, or for development the pilot's sheets with
    their consensus.
- **`kaggle/tag/`**: a private Kaggle script kernel that runs an open model with vLLM on T4 x2
  and tags with `commatlas.tagging`. Its build puts the wheels, codebook, ids and settings into
  a gitignored folder, and the tracked files hold code only.
- **`commatlas tag` additions:**
  - **Context:** a call that cannot fit the server's context (`--context-tokens`, counted with
    the model's tokenizer or bounded by bytes) is refused and counted, never truncated.
  - **Workers:** `--workers N`, with an exact budget for calls in flight.
  - **The key:** `--load-secret` loads the named key into the run's own process only.
  - **Model and server:** `--no-temperature`, for a model that refuses the field (Claude Haiku
    5.5); `--model-revision`, `--server-json`.
  - **Inputs and outputs:** `--units`, `--run-dir`.
- **Provenance `llm_generated_unreviewed`** (accepted): a model's output on a row no person
  reviewed, whose validity is the tag's score on the gold set.
- **Docs:**
  - the pilot's table and measured costs, and the rule for the freeze, in
    `docs/tagging-model-options.md`;
  - what happens if the frozen model is retired, in `docs/validation-plan.md`;
  - Anthropic's terms as the exception, in `docs/licenses.md`;
  - where the texts were processed, in the data card.

### Changed (reliacode's reliability, 2026-11-24)
- **reliacode is pinned to commit `60410f5`**, which adds its reliability module
  (`read_codes`, `variable_reliability`, `codebook_reliability`) to `code()`, the ledger and the
  budget stop. The codebook's content hash is unchanged (`sha256:3741e213…08616d8a`; reliacode's
  hash version is still 1).
- **New indirect dependency: httpx** (with httpcore and h11), which reliacode now requires. The
  reason: reliacode's reliability module computes the agreement figures, and its `code()`,
  `OpenAICompatibleBackend` and ledger run the tagging; the backend talks to the model server
  through httpx. CommAtlas itself does not import httpx.

### Added (the gold standard and the tagging script, 2026-11-24)
- **`commatlas coding agree` reports reliacode's figures.** Alpha, Cohen's kappa (new), their
  bootstrap intervals, the percent agreement and the counts come from
  `reliacode.codebook_reliability`, and the topics as a set go through a codebook of
  present/absent indicators. Computed again on the gold set with the same seed, every alpha,
  percent and count equals the earlier figures exactly; the largest interval gap is 0.0076
  (`results/gold_v2_reliacode_comparison.json`). CommAtlas keeps only the rule of no alpha
  (and now no kappa) under 5 works marked present, the design-weighted percent agreement, the
  pooled topic-set alpha and the order check's permutation test.
- **`commatlas coding gold-standard A B`**: the cells on which the two coders agree, in
  reliacode's long form (coder `gold`), for scoring model tags. One file for the codebook
  variables and one for the topics as a set, in `data/interim/gold/` (gitignored), with a JSON
  of counts. Never written again without `--force`.
- **`commatlas tag`**: the tagging script.
  - **Engine.** reliacode's `code()` through any OpenAI-compatible endpoint.
  - **Budget.** reliacode's ledger, with a budget on calls (required), tokens and cost.
  - **Parts.** One row per work and variable (code, model, license, prompt and codebook
    hashes, provenance, tokens), each read back and checked after it is written.
  - **Resume.** A manifest fixes the set-up, and a resume codes only what is missing.
  - **Safety.** `--dry-run` makes no call. The command never prints a title, an abstract or an
    answer.
- **Docs:** [docs/tagging-model-options.md](docs/tagging-model-options.md) (measured token
  lengths and costs; pending) and [docs/validation-plan.md](docs/validation-plan.md).

### Changed (hand coding finished, 2026-11-22)
- The gold standard is the cells on which the two coders agree (the maintainer's decision). The
  recheck copies are not scored, and the blind note of `coding agree` no longer waits on them.

### Added (gold agreement and the recheck, 2026-11-22)
- **`commatlas coding agree --blind`** writes no work id in the JSON or the printout, and no
  discussion workbook. The works left out become counts by reason. It is for the time
  before the coders may see where they differ.
- **More figures in the agreement record:**
  - the percent agreement with the design weights, an estimate for the population, with a
    bootstrap interval that resamples works within each design cell
  - each coder's count of every code, per variable
  - how the differing cells spread over works (0, 1, 2, 3 or more), and how many works agree
    on everything once the topics are read as a set
  - same-ids and same-order checks of the two sheets
  - `--beside JSON` puts an earlier record, such as the pilot's, beside this one
- **The order check, `coding agree --blocks N`** (`commatlas.order_effects`). It splits the
  sheets' shared order into N blocks and gives, per block:
  - the agreement on `primary_topic`, `primary_method`, `empirical` and the topics as a set
  - each coder's share of `other`, the share with no secondary topic, the mean number of
    flags present, and the `cannot_code` count
  - Wilson and bootstrap intervals, and a seeded permutation test of the range across
    blocks, Holm-adjusted
- **`commatlas coding recheck`** (`commatlas.recheck`). It draws, with a seed, the same works
  for both coders from those both coded with no problem in either sheet. It writes:
  - the tracked design file `data/gold/recheck_<sample>_<version>.csv` (ids, seed, each
    coder's order, the date)
  - one blank copy per coder, in a new order, named
    `DO-NOT-OPEN-BEFORE-<date>_<sample>_<version>_recheck_XX.xlsx`, with a read-me line on
    its about sheet

  It never replaces a copy that holds a code.
- **`commatlas coding recheck-score`** sets one coder's gold sheet against the same coder's
  recheck copy: percent agreement and alpha per variable, and the topics as a set, as figures
  and counts. It refuses sheets of two different coders, or a copy in another coder's order.
- **`coding check --design`** checks a sheet against another design file, such as the
  recheck's.
- **`write_xlsx(about_lines=…)`** puts lines at the top of a sheet's about tab.
- **The gold v2 agreement (provisional, blind)** on the 294 works both coders coded, in
  `results/gold_v2_agreement.json`, and the recheck design for 30 works, in
  `data/gold/recheck_gold_v2.csv`.

### Changed (2026-11-22)
- **The bootstrap sums each unit's part of alpha** (`unit_stats`, `alpha_from_stats`), with
  no recounting. The figures do not change: the pilot recomputes to the same record.
- **The per-topic lines of the printout** show the bootstrap interval.

### Changed (codebook 1.0 final, 2026-11-21)
- **Codebook 1.0, two sentences** before any gold sheet was made. The version stays 1.0; the
  hash goes from `sha256:e3b6f6c0…278181de` (the first 1.0, under which no sheet was made and
  nothing was coded) to `sha256:3741e213…08616d8a`.
  - **`method_secondary_archival`** gets its own rule list: the rule every flag has, then
    "Mark method_secondary_archival present only for empirical analysis of existing datasets
    or of historical or archival records. An established approach not listed here, such as
    doctrinal legal analysis, is method_other." It is the maintainer's decision of 2026-11-19,
    which extends the coders' rule to the flag. The other flags keep their rule.
  - **`unit_of_analysis`** says "articles and reviews with an English abstract", where it said
    "in English with an abstract": the language check is on the abstract.
- **The coder guide** is regenerated from the final codebook (US Letter, 13 pages).
- **A detected language is named only when the corpus holds it.** A work found not English
  gets py3langid's label in `tag_language` only for a language that OpenAlex declares for at
  least 100 of the in-scope articles and reviews with an abstract, and `und` otherwise. The
  library's label is kept as `library_language`, a guess, in `data/language_changes.csv`. Of
  the 810 works that leave the population, 487 keep a name and 323 are `und`; no work changes
  side of the English line. `normalize` refuses a changes file written before the rule.

### Added (2026-11-21)
- **`commatlas language names [--write]`** applies the naming rule to the language check's
  per-work results without running the check again. It refuses to write when any work would
  change side of the English line, and it writes `results/language_names.json` (counts only).
- **Gold sample v2** (`data/gold/samples_v2.csv`, ids and weights). It holds 300 gold works
  drawn from the population with the checked languages (189,516 works in 15 cells), with seed
  20261111. The 30 pilot works of v1 are kept and left out of the frame. The allocation equals
  the one computed beforehand from the language check's counts. The blank gold sheets for both
  coders are made from it under the final codebook 1.0 (gitignored).
- **The low-share review list** gains the v2 sample columns, and its gold-population counts use
  the checked languages; every decision is kept.

### Changed (codebook 1.0, 2026-11-19)
- **Codebook 1.0** (`codebooks/commatlas_v0.yaml`, the file name kept; hash
  `sha256:e3b6f6c0…278181de`, was `sha256:974d23ab…c1a3304`). Its provenance is
  `llm_drafted_human_edited`.
  - **What it adds:** nine decision rules, the two pilot coders' own decisions from their
    discussion of the pilot's differences, in their words. They cover the methods topic and the
    secondary topics, empirical, the main method (other, secondary_archival, theoretical,
    mixed_methods) and method_other.
  - **What did not change:** no code, category or code list, and no earlier text was reworded.
- **The coder guide** is regenerated from codebook 1.0 (US Letter, 13 pages). A rule that every
  method flag has is shown once, and a flag's own rule under it. The 0.2 guide is kept in
  `docs/share/obsolete/`.
- **`coding check`** wants a note on a row whose primary_method is other: the one new rule it
  can test without judgment.
- **The data card:**
  - the works that join the population are tagged from an English abstract while the article
    is in another language
  - every table with `tag_language` keeps the declared language beside it

### Added (codebook 1.0, 2026-11-19)
- **`commatlas coding consensus WORKBOOK --sheets A B`.** It reads the agreed codes of a filled
  discussion workbook (ids, variables and codes only) and checks them against the codebook
  and the cross-variable rules.
- **`results/pilot_v1_consensus.csv`:** the agreed codes of the four pilot works that differed.

### Added (2026-11-19)
- **`commatlas coding agree SHEET_1 SHEET_2`: two coders' agreement, provisional** until
  reliacode has a reliability module; the figures are then computed again with it and must
  match. No new dependency.
  - **Per variable:** the works both coded, percent agreement, Krippendorff's alpha (nominal)
    and a seeded bootstrap 95% interval over works (2,000 resamples).
  - **The method flags:** how many works each coder, both and either marked present; under five
    works marked present, no alpha. A column without variation is "not defined".
  - **The topics as a set,** the pairs of primary topics and methods where the coders differ,
    and a tracked JSON of ids, codes and counts.
  - **The discussion workbook** (gitignored): every difference, work by work, with three
    empty columns for the coders. It is never replaced without `--force`.
- **The pilot's agreement** (`results/pilot_v1_agreement.json`): 29 works coded by both
  coders, the one left out being a work whose abstract is not in English.
- **A `cannot_code` column on the coding sheets,** with a dropdown: `not_english`,
  `no_usable_abstract` and `other` (which needs a note). It is a sheet column, not a codebook
  variable.
  - **The check.** `coding check --complete` accepts a marked row whose codes are all at their
    start, and rejects a row with both codes and a mark.
  - **Older sheets.** The pilot v1 sheets predate the column and are never rewritten; on them,
    a blank row whose note says the work is not in English counts as `not_english`.
- **The language check on abstracts** (`commatlas language calibrate | detect | glance`):
  two methods that must agree.
  - **Method A** is the share of an abstract's words that are common English function words.
  - **Method B** is py3langid's probability of English.
  - **The verdicts.** A work is `english` or `not_english` only when both say so, on at least
    20 words, and the abstract does not carry two languages. Otherwise it is unsure (short,
    mixed, or the methods disagree) and keeps its declared language.
  - **The thresholds** were fixed on invented sentences and the hand-checked sample before the
    batch ran.
  - **The run** (2026-11-19, 109 s) read 215,268 in-scope abstracts. 810 declared-English works
    leave the population and 5,987 others join it. `data/language_changes.csv` lists them, and
    `results/language_check.json` holds the counts.
- **`sample-gold --keep-pilot VERSION`** keeps an earlier pilot unchanged and draws only the
  gold set, from the population without it.
- **An optional extra, `language`: py3langid 0.4.0, pinned** (`uv sync --extra language`).
  - **What it is for.** It is the second method of the language check (`commatlas language`),
    which must agree with the first, written in this repository. The package itself never
    needs it.
  - **Why py3langid.** It was chosen over lingua-language-detector 2.2.0 by a small test on
    invented sentences in 13 languages. Both named every whole sentence right, and both were
    unsure on a mixed and a very short one. py3langid then wins on four counts:
    - it supports Python 3.10 and later, like the package; lingua needs 3.12 or later
    - its wheel is 4.6 MB, against lingua's 172 MB
    - it ran about 15 times faster (15,000 against 1,000 texts a second)
    - it is a naive Bayes model with a fixed model file: deterministic, BSD-3-Clause
  - **What it brings in.** NumPy 2, its one dependency. CI installs the extra, so its tests run
    there.

### Changed (2026-11-19)
- **The population uses the checked language.** `normalize` writes two new columns,
  `tag_language` and `language_source`, from `data/language_changes.csv`. The gold
  population, the normalize summary and the quality lists use `tag_language`. No work leaves
  the dataset for its language.
  - **The new count.** By the check's results the gold-set population goes from 184,339 to
    189,516. The works table gets the column when `normalize` next runs; it needs the data
    drive.
  - **A guard.** `sample-gold` refuses a table that predates the check.
- **An English abstract is enough:** a work whose title is not in English is coded from its
  English abstract. This is in `docs/codebook.md` and in the coder guide's instructions; the
  guide's PDF is regenerated with codebook v1.
- **The coding commands' `--version`** now defaults to the newest design file in `data/gold/`.
- **Visual Ethnography stays in the tagging scope** (`keep`, the maintainer, 2026-11-19). It
  was already in scope, so no data changed.
- **The `reason` column of `data/journals.csv`** no longer carries prompt, decision or session
  numbers (166 rows; nothing else changed). The code that writes reasons uses the same plain
  words.
- **CI** runs Python 3.12 on every push and pull request. The 3.10 to 3.13 matrix runs only
  when started by hand.
- **CLAUDE.md:** commits carry no AI attribution lines, pushes happen at checkpoints, and no new
  internal numbers go into code, docs or data.

### Changed (S3c)
- **The tagging scope after the maintainer's low-share review** (2026-11-11).
  - **The decisions.** All 124 in-scope journals under 1% Communication share are decided: 40
    keep and 84 out_of_scope, none excluded.
  - **Applied.** `journals apply-review --write` set `tag_scope=no` for the 84, with the
    reason "maintainer review 2026-11-11". They stay harvested.
  - **Dialogue and Discourse** is kept by the maintainer's decision, where the planner
    suggested out_of_scope, and its note says so.
- **Comunicazione Politica and Visual Ethnography are included** by OpenAlex source id, on
  the maintainer's decision on the identity evidence.
  - **The gate.** Both fail it, with a DOI prefix under 80% and no OpenAlex publisher. The
    gate itself is unchanged for other sources.
  - **A merged row.** Comunicazione Politica's S1 topic-share row held the same source, so it
    is merged into its SJR row with its evidence.
- **The journal list:** 627 rows, 491 included (405 in the tagging scope, 86 out of it), 136
  excluded. 485 of the 499 SJR 2025 Communication journals are included.
- **The two sources are harvested** (2026-11-12 UTC, 6 credits): 303 works for Comunicazione
  Politica and 138 for Visual Ethnography.
  - **The check.** `check --deep` passes all 491 included journals: 352,440 works.
  - **The table.** `normalize` gives 348,931 works in the dataset after the 3,509 exclusions.
    243,454 articles and reviews are in the tagging scope, and 184,339 works are in the
    gold-set population.
- **The low-share review list** has 125 rows: the 124 decided journals, and *Visual
  Ethnography*, whose share is 0% and whose decision is open for the maintainer.
- **The gold set and pilot are drawn again (v1)** from the final population: seed 20261111,
  300 gold and 30 pilot works in 15 cells, written to `data/gold/samples_v1.csv`.
  - **The v0 draw.** `samples_v0.csv` is kept. Its sheets were never coded, and they moved to
    `data/interim/coding/obsolete/`.
  - **The pilot sheet.** The maintainer's v1 pilot sheet is made and passes `coding check`.
- **Codebook v0.2** (`codebooks/commatlas_v0.yaml`, the file name kept; hash
  `sha256:974d23ab…c1a3304`), before any coding:
  - **`not_communication`,** a main-topic code for a work that is not communication research.
    `other` is now only communication research that fits no category, and a
    `not_communication` work has `none` for both secondary topics.
  - **Two flags dropped,** `method_mixed_methods` and `method_theoretical`, leaving 16
    variables. `primary_method` is `theoretical` if and only if the work is
    `not_empirical`; `mixed_methods` needs two or more flags present and integrated
    results; any other main method is a flag marked present.
  - **`media_effects`** is "Media and message effects, and communication psychology", with
    persuasion and message effects outside a listed domain.
  - **Misinformation** gets a decision rule: its domain first.
  - **No prompt numbers** in the YAML comments or `docs/codebook.md`.
  - **The reliability plan** (`docs/codebook.md`): the secondary topics are analyzed as a set,
    and every other variable gets its own alpha.
  - **The provenance** stays `llm_drafted`.
- **`coding check`** applies the v0.2 rules. The xlsx `about` sheet repeats the main-method
  rules. The coder guide is regenerated from v0.2 on US Letter paper, 12 pages.
- **The SCImago permission draft** says 485 of the 499 journals are in the list (483 before).

### Added (S3c)
- **`commatlas journals include-source SID... --decided-on DATE [--write]`** includes
  ISSN-less sources that fail the identity gate, on the maintainer's decision.
  - **What it reads:** the `decision=yes` rows of the title-search file and the identity
    table. It makes no network call and is a dry run by default.
  - **The merge.** An excluded S1 topic-share row that holds the same source id is merged in,
    with its evidence, so each source is on one row.

### Fixed (S3c)
- **Applied decisions are kept.** `quality --write` no longer drops reviewed journals once
  their decision is applied: every journal with a typed decision stays on the low-share list.
- **No crash on a second design file.** `quality --write` no longer fails once a second
  design file exists (`samples_v1.csv`): the `in_<sample>` columns follow the design files
  present.
- **`docs/journal-list.md`** described the old 60-journal low-share list. It now describes
  the 124 journals and their decisions.
- **The docs' numbers** (README, data card, `docs/licenses.md`, `docs/codebook.md`) are
  updated to the final population.
- **The SJR-derived files** listed in `docs/licenses.md` now include `samples_v1.csv`, since
  its cell labels are SJR quartile groups.

### Changed (S3b)
- `normalize` adds `primary_field_id` and `primary_field`, the OpenAlex field of the primary
  topic. `commatlas.sjr` reads SJR's `Areas` column.
- `commatlas quality`:
  - **`--below 0.01`** lists every in-scope journal under that Communication share;
    `--top N` still lists the N lowest.
  - **The low-share review gains columns:** the journal's SJR categories and areas, the
    OpenAlex field of its top subfield, its publisher, its works in the gold-set population,
    and its works drawn into each gold-set sample (`in_gold_v0`, `in_pilot_v0`).
  - **Order and decisions.** Rows are sorted by field, then by size. `decision` takes keep,
    out_of_scope or exclude.
  - **Share bands.** It prints journals, works and gold-population works per share band.

- **The journal list: 489 included** (487 in the tagging scope), 139 excluded.
  - *Reti Saperi Linguaggi* (SJR) passed the identity check and is included, harvested by its
    source id S4306525948: 92 works.
  - *Comunicazione Politica* and *Visual Ethnography* failed it (a DOI prefix under 80%, no
    OpenAlex publisher). They stay excluded and wait for the maintainer.
  - `check --deep` passes for all 489. The table has 351,999 works, 348,490 of them not
    excluded.

- **Codebook v0.1** (`codebooks/commatlas_v0.yaml`; hash `sha256:998f1f6e…52e6654`).
  - **The ICA names.** ICA's unit names follow its 34 units for ICA 2027, from the 2027 calls
    for papers, read on 2026-11-11. Every "verify against icahdq.org" flag is gone.
  - **Science Communication,** an interest group new in 2025, maps to `environment_science`.
  - **Nothing else changed:** no code, category or decision rule.
  - **`docs/codebook.md`** lists the units per topic, with the "and" spellings and former names
    as aliases.
  - **The sheets.** The blank v0 coding sheets were rewritten with the new hash: the same
    works, in the same order.

### Added (S3b)
- `docs/openalex-report.md` replaces the JMLE draft. It is a ticket for openalex.org/contact,
  with a copy to support@openalex.org.
  - **The problem:** 3,509 University of Rhode Island repository items on the journal source
    S2764761010. They belong to the repository's source S4377196359.
  - **The evidence:** example works, exact counts, and three API queries whose counts were
    checked (587, 2,907, 4,613).
  - **The attachment:** `results/openalex_report_jmle_works.csv`, with work ids and OAI ids
    only.
- **Repository copies.** The other two journals with DOI-less repository copies were checked
  and match no JMLE-like pattern. *Communication Sciences and Disorders* has its own pre-DOI
  articles on KCI, and JTAS has its own items on eScholarship, with no duplicates. So no rule
  was added.
- **`docs/reliacode-gaps/`** (P18 task 8) holds five issue drafts for reliacode, each with
  the CommAtlas use case and a minimal YAML example. The `gh issue create` commands are in its
  README; none has been run. The drafts cover:
  - multi-label variables
  - optional variables and cardinality
  - cross-variable rules and conditional variables
  - reusable category sets
  - codebook metadata: provenance, eligibility and per-category notes

  The boolean type was dropped: a two-category nominal variable covers it.
- **SCImago's terms** (P18 task 7). `docs/licenses.md` and the data card quote SCImago's grant
  (non-commercial use with citation) and its legal notice (prior written authorisation for
  any distribution).
  - **What public releases carry:** journal identifiers and the inclusion reason, with the
    SCImago citation.
  - **What they leave out:** quartiles, ranks and SJR values, until SCImago agrees in writing.
  - **The rebuild.** A planned rebuild script regenerates those columns from a user's own
    export, checked against its SHA-256, which `docs/journal-list.md` now gives in full.
  - **The files.** `licenses.md` lists every tracked file, current or in history, that holds
    SJR-derived values.
  - **The roadmap** gains a go-public checklist: SCImago's permission, or a decision on those
    files.
  - **The email.** `docs/drafts/scimago-permission.md` drafts the request to SCImago for the
    maintainer to send.
  - **Licenses stay per record:** each record keeps its own license, and `cc-by-sa`
    abstracts keep their share-alike terms.
- **A coding kit** for the two human coders (P18 task 6), in `commatlas.coding`:
  - **`commatlas coding sheet --sample pilot|gold --coder XX`** writes
    `data/interim/coding/<sample>_v0_<XX>.xlsx`. It has the rows and the order of the CSV
    sheet; a dropdown per variable (range validations on a hidden `codes` sheet); the method
    flags prefilled `absent`; and journal, year, coder, provenance and codebook hidden.
  - **`commatlas coding check FILE`** checks a returned .xlsx or .csv: the ids against the
    design file, the codes against the codebook, and the cross-variable rules reliacode
    cannot express yet. It reports by work id and variable, never with a title.
  - **`commatlas coding guide`** writes `docs/share/coder-guide.html` from the codebook, with
    instructions for coders, and prints `docs/share/coder-guide.pdf` with headless Chrome.
  - **`docs/codebook.md`** gives the five-step procedure; no gold coding happens before the
    gold set is redrawn on the final population.
  - **A new dependency, openpyxl,** writes and reads the .xlsx sheets. The second coder works
    from files and cannot use the private repository, and a spreadsheet with dropdowns
    prevents most invalid codes.
- `commatlas coding csv [--sample pilot|gold] [--force]` rewrites blank CSV coding sheets from
  `data/gold/samples_v0.csv` with the current codebook. It keeps the same works in the same
  seeded order, and it never replaces a sheet that holds a code.
- **Harvesting by OpenAlex source id.** A journal with no ISSN in OpenAlex can be harvested
  by its source id.
  - **`data/journals.csv`** gains a 15th column, `harvest_by`: blank (by ISSN, the default)
    or `source_id`. `validate` needs only a source id for a `source_id` row.
  - **`commatlas harvest --source-id S…`** harvests such a journal, filtering on
    `primary_location.source.id`. `--all` includes those rows. Its raw files go to
    `data/raw/works/<source id>/`.
  - **The rest follows the journal's key** (the ISSN-L, or the source id): `check`, `estimate`,
    `normalize` (a new `journal_key` column; `journal_issn_l` is empty for a source row),
    `quality` and the coding sheets.
- `commatlas journals identify [--report FILE] [--write]` checks the ISSN-less sources that the
  maintainer said yes to in `results/title_search_unmatched.csv`, which gains `decision` and
  `note` columns. `search-unmatched` keeps them when it rewrites the file.
  - **The lookups:** a free source lookup, then the source's works with only their id, DOI,
    year and primary location (1 credit per 100 works).
  - **The gate (P18):** at least 80% of the works share one DOI prefix, some fall in SJR's
    coverage years, and the OpenAlex publisher agrees with SJR's (a missing one never does).
  - **With `--write`,** a source that passes becomes `include=yes`, `harvest_by=source_id`.
    A source that fails is unchanged and listed with its evidence.
- `commatlas journals apply-review [--review FILE] [--write]` applies a review file's
  decisions. It is a dry run by default.
  - **The decisions:**
    - `out_of_scope` sets tag_scope=no ("maintainer review <date>")
    - `exclude` adds a `source_id` row under the rule `maintainer_review`
    - `keep` undoes an earlier review's out_of_scope
    - blank leaves the journal as it is
  - **Safety.** Unknown values or journals change nothing. Re-applying the same decisions
    changes nothing, and decisions made outside a review are never undone.

### Changed
- `data/journals.csv` has `tag_scope` (yes or no for every included journal) and
  `tag_scope_reason`, so 14 columns. A `no` journal is still harvested but its works are not
  tagged (P15 D1). `validate` checks them and prints the counts. ION GNSS+ and Speech
  Communication are out of the tagging scope; the other 486 included journals are in it.
- `normalize` adds four columns: `journal_tag_scope`, `landing_page_url` (the primary
  location's), `excluded` and `exclusion_rule`. Excluded works stay in the table, flagged. The
  summary counts them per rule, and its other counts leave them out. It also counts the
  tagging scope and the gold-set population (articles and reviews in scope, in English, with
  an abstract) by quartile group and decade.
- `license_group` now follows the **primary** location's license (the version of record),
  not the best open-access location's (P15 D5). Both license columns stay. The summary gives
  the best-location split as `license_group_by_best_oa_location`.

- **Docs (S3):**
  - The data card: the S3 contents; the license split by primary location (D5); SJR membership
    and edition only, with quartile and rank internal (D6); the language check (D7).
  - `docs/licenses.md`, `docs/journal-list.md`, the roadmap, the README and CLAUDE.md.
  - New: `docs/codebook.md` and `docs/openalex-report-jmle.md`.

### Added (S3)
- `data/exclusions.csv` and `commatlas.exclusions`.
  - **The file:** one row per excluded work (`work_id`) or source (`source_id`), with the
    `rule` and a short `reason`, never a title. The loader checks the ids, the rule names,
    the reasons and duplicates.
  - **Use:** `normalize` applies it.
  - **Regeneration:** `replace_rules` regenerates rules computed from the data and keeps the
    rows added by hand.
- `commatlas quality [--write]` (`commatlas.quality`), which needs no network.
  - **The JMLE rule (P15 D2).** Of the works OpenAlex attributes to JMLE's source, it keeps
    those from 2009 on whose DOI starts with 10.23860 or whose page is on the journal's own
    site, and flags the rest (`jmle_before_2009`, `jmle_not_journal_item`).
  - **`results/low_share_review.csv`:** the included journals with the lowest
    Communication-subfield share and their top three subfields (D1).
  - **`results/quality_review.csv`:** per journal, works before the SJR coverage start and how
    many lack the main DOI prefix, the DOI-prefix mix, yearly volume outliers and DOI-less
    repository copies, with flags for review (D2).
  - **Decisions are kept.** Typed decisions and notes survive a rewrite of either review file.
- `commatlas sample-gold` (P15 D10) draws the gold set and the pilot.
  - **The population:** articles and reviews, English, with an abstract, in scope, and not
    excluded.
  - **The design:** 300 gold works over SJR quartile group × decade (15 cells), proportional
    with at least 10 per cell, and a 30-work pilot (2 per cell) from the rest, so they never
    overlap. It is seeded (20261111), with weights N_h / n_h recorded for PPI.
  - **The outputs:**
    - the gitignored coding sheets `data/interim/coding/{pilot,gold}_v0.csv`: id, journal,
      year, title, abstract, an empty column per codebook variable, coder,
      `provenance=human_written`, the codebook's name and hash, notes
    - the tracked design file `data/gold/samples_v0.csv` (ids, cells, weights)

    Existing sheets are never replaced without `--force`.
- `commatlas language-check` (P15 D7) gives the stratum-weighted share of wrongly declared
  languages from the filled manual check, overall, for English and for the other languages.
- **Codebook v0** (P15 D9): `codebooks/commatlas_v0.yaml` in reliacode's format, and
  `docs/codebook.md`, a draft with provenance `llm_drafted` that is not yet reviewed.
  - **The variables (18):**
    - a main topic (22 topics collapsed from ICA's divisions and interest groups, plus
      `other`; every ICA name is marked "verify against icahdq.org")
    - two secondary topics (or `none`)
    - empirical or not
    - a main method
    - 13 present/absent method flags
  - **Examples** are invented; no real titles or abstracts appear.
  - **`commatlas codebook`** validates the file through reliacode and prints its content hash.
    A test checks that the hash recorded in the doc matches.
  - **Gaps.** The doc lists what reliacode's format cannot express yet: multi-label
    variables, optional variables, cross-variable rules and shared category sets.
- `commatlas journals search-unmatched [--write] [--report]` runs one OpenAlex source search per
  SJR journal that no ISSN matched (10 credits each).
  - **Confident** means the name (similarity of at least 0.9), an ISSN and the publisher all
    agree. A confident match becomes included and in scope (P15 D4).
  - **Other candidates** are reported with their evidence.
- `data/journals.csv` has twelve columns. `origin` (seed, aejmc_division, former_title, sjr or
  topic_share) and the journal's SJR edition, quartile and rank in the Communication category
  join the eight S1 columns. `journals validate` checks them (an origin from the list, Q1 to
  Q4, a positive rank, an edition year, no included topic_share row) and prints counts by
  origin and include.
- `docs/roadmap.md`: the v1 scope follows decisions D2, D4 and D5, and the update plan follows
  D8. That plan is a monthly re-pull of the last 24 months by publication date with a diff,
  plus a yearly full re-pull through the API, and no snapshot download.
- `docs/data-card-draft.md`: the fields of the normalized table, the period and types (D5:
  from 2000-01-01, every type harvested, articles and reviews tagged), the abstract policy
  (D4), and the S2 contents. The S2 contents are 351,907 works, 80.2% with an abstract and
  16.9% under an open license.
- `docs/backfill-estimate.md`: the S2 estimate by origin and quartile, and the backfill as
  run. The run took 44 min and 3,948 credits, and 11 journals came back one work short and
  were redone.
- `README.md`: the S2 status and commands. The AI-use disclosure now says that Claude Code
  also runs the harvest and normalization commands.
- The harvester writes gzip JSONL, `<run_id>.jsonl.gz` (level 6, flushed after every page, so
  a stopped run still reads up to its last page). The manifest adds the gzip and uncompressed
  sizes, the date filters and the kind of stop (budget, plan, max_pages, error or
  interrupted). The daily budget is checked before a journal starts, so a spent budget writes
  no empty files.

### Added
- `commatlas.harvest`: `latest_manifest` (a journal's newest run for one query),
  `is_complete`, `iter_works` (gzip runs and S1's plain JSONL) and `check_manifest` (complete,
  works = `meta.count`, unique ids = works, file size and SHA-256, and optionally every line).
- `harvest` resumes. A journal whose latest run for the same query is complete is skipped, and
  an unfinished one is harvested again from the start into a new file; `--redo` forces a fresh
  run. Each line starts with `[i/N]`. `--max-pages` now goes on to the next journal.
- A budget stop prints the day's spend, how many journals are done and left, when the budget
  resets (midnight UTC, in local time too, and the time left) and the exact command to resume,
  with the dates pinned so the resumed run asks for the same works. It exits with code 3. A
  plan stop says that waiting will not help, and an HTTP error prints the resume command too.
- `commatlas check` checks the latest harvest of every include=yes journal for the given dates
  (`--deep` reads every run file) and writes a CSV report with `--report`.
- `commatlas normalize` writes `data/interim/works.parquet`, one row per work from the latest
  complete run of every include=yes journal, de-duplicated by OpenAlex id (the first journal
  in list order wins). Its columns:
  - id, DOI, title, publication date and year, type, declared language
  - the source's id, name and ISSN-L; the journal row's ISSN-L, origin and SJR quartile
  - the author count, and author ids and names as OpenAlex gives them; institution countries
    (nothing about a person is inferred)
  - primary topic and subfield, cited_by_count, OA status, the licenses of the best OA and
    primary locations, and the D4 license group (open = CC BY, CC BY-SA, CC0, public domain)
  - has_abstract, the abstract rebuilt from the inverted index, and its SHA-256
  - OpenAlex's updated date and the harvest run id

  A summary JSON beside it counts works by type, year, origin, quartile and language, abstract
  coverage by year, and the license split, overall and for articles and reviews.
- `commatlas sample-language` draws a seeded sample (50 works by default) for checking the
  declared language by hand, `data/interim/language_check.csv`. It takes articles and reviews,
  stratifies by the four commonest declared languages (the rest pooled) and decade, records
  each stratum's size and weight, and leaves `manual_language` empty. It never overwrites an
  existing sample without `--force`, and it calls no model.
- `commatlas journals sjr --csv <export>` adds the SCImago (SJR) "Communication" category to the
  list (decisions D2 and D3).
  - **Reading:** the semicolon CSV from the site's "Download data" button (2025 layout: 26
    columns, `Publisher` twice). The edition comes from its "Total Docs. (YYYY)" column. The
    quartile kept is the one in Communication, read from `Categories`, with `SJR Quartile` as
    a cross-check. A "(discontinued)" mark is moved from the title to a flag.
  - **Matching:** free `/sources/issn:` lookups, one per distinct ISSN, each logged. A journal
    whose ISSNs and ISSN-L lead to one source is `matched` (include=yes; a name that differs
    is noted). One whose ISSNs lead to different sources is `ambiguous` (pending). One with
    no source or no valid ISSN is `unmatched` (no).
  - **Merging:** rows already listed get the SJR fields. Topic-share proposals in the category
    become `origin=sjr`, and the others become include=no ("replaced by the SJR rule", their
    S1 evidence kept in the reason). Two SJR entries on one source become one row. A re-run
    changes nothing.
  - `--report` writes one row per SJR journal with its match; `--write` saves the list;
    `--cache` keeps the lookups in a JSON file for re-runs.
- `estimate` reports by origin and by SJR quartile: journals, works, pages, cost, a time range
  (`--seconds-per-page-high`, default 2 s) and raw size, uncompressed and gzip. The size uses
  `--bytes-per-work` and `--gzip-ratio`, whose defaults (17,614 bytes, 5.71) come from the S1
  smoke run. `--limit-works` and `--limit-gzip-gb` make it exit 4 when the estimate is over.
- `estimate` batches the group-by calls by journal, so a journal's ISSNs are never split
  between two calls, which would count its works twice. A listed source seen in two batches is
  counted once and named. Works under other source ids that share a listed ISSN now count in
  the total, since the ISSN harvest collects them.
- `data/journals.csv` now follows decisions D1 to D3: 628 journals, 488 of them included.
  - The SJR 2025 Communication category has 499 journals. 482 were matched to OpenAlex by ISSN
    with free lookups; the 17 unmatched are excluded.
  - 120 topic-share proposals that are not in the category are retired.
- `docs/journal-list.md` describes the new rule, the SJR matching and the evidence for
  dropping the topic-share rule (36 of 482 SJR journals would pass it).
- `docs/licenses.md`: the license of each part; the abstract policy (D4: text only under CC BY,
  CC BY-SA, CC0 or public domain, a rebuild script for the rest); the tagging-model decision
  (D6), pending until S4; and the SJR columns, whose terms must be checked before release.
- **Dependency (S3):** reliacode (MIT), pinned to commit `5fc23ba` of
  github.com/obadaKraishan/reliacode as a direct reference, because it is not on PyPI yet.
  - **Why:** it loads and validates the CommAtlas codebook in reliacode's format and gives
    its content hash.
  - **What it brings:** pydantic and PyYAML.
  - **Packaging:** hatchling needs `allow-direct-references` for it. PyPI refuses direct
    references, so reliacode has to be released on PyPI before CommAtlas is.
- **Dependency:** pyarrow (>=17) writes and reads the Parquet table, the format of the planned
  Hugging Face release. uv locks pyarrow 25.0.1 on Python 3.10 (26 dropped 3.10) and 26.0.1
  on 3.11 and later.
- Project scaffold: uv and hatchling with a src layout, Python 3.10 or later, Apache-2.0, ruff
  and pytest. Runtime dependencies are pyalex (it builds the OpenAlex queries) and requests
  (it carries them).
- CI on GitHub Actions: ruff, the ruff format check, pytest with coverage and (since S2)
  `commatlas journals validate` on Python 3.10 to 3.13. Every action is pinned to a full
  commit SHA, and Dependabot proposes updates monthly.
- `commatlas.config`: reads only `OPENALEX_API_KEY`, from the environment or by name from a
  KEY=VALUE secrets file (`COMMATLAS_SECRETS_FILE`), and never loads other names. The
  User-Agent names the client and its libraries; a contact is added only if
  `COMMATLAS_CONTACT` is set.
- `commatlas.usage`: `data/usage_log.csv`, one row per OpenAlex response, retries and errors
  included. Each row has the credits used (from `X-RateLimit-Credits-Used`; 1 credit =
  $0.0001), the daily limit and remaining budget, the result count and the elapsed time. The
  log sums each UTC day's credits.
- `commatlas.client.OpenAlexClient`, which every OpenAlex request goes through:
  - The key goes in the `Authorization` header, never in a URL.
  - A hard stop before a request comes when the day's logged spend, or the spend the server
    reports, would pass $0.80.
  - A per-second 429, 5xx errors and timeouts are retried with capped exponential backoff
    (`Retry-After` is honoured up to 300 s).
  - A daily-budget or "plan upgrade required" 429 stops at once.
- Tests mock every response with `responses` and block sockets, so they never reach the
  network.
- `commatlas.journals`: the journal list model for `data/journals.csv`. It has eight columns
  (name, issn_l, issns, openalex_source_id, publisher, association, include, reason) and
  checks ISO 3297 check digits. Every problem is reported with its line number.
- `commatlas.harvest`, which harvests works by ISSN:
  - It filters on `primary_location.source.issn`, OR'd over all of a journal's ISSNs; pyalex
    builds the query.
  - It pages with a cursor at 100 per page, OpenAlex's supported maximum. Up to 200 is
    allowed, but that size is deprecated.
  - It writes raw JSONL and a manifest per journal to `data/raw/works/<ISSN-L>/`. It never
    overwrites, and it refuses a dangling `data/raw` symlink.
- `commatlas.estimate`: group-by counts with cursor paging, and a backfill estimate (works,
  pages, credits, dollars and time per journal).
- `commatlas.discover`:
  - It verifies journal rows with free `/sources/issn:` lookups.
  - It proposes journals from the Communication subfield (3315): at least 200 works since the
    start date, and more than half of their topic-classified works in Communication.
- The `commatlas` CLI: `usage`, `count`, `harvest`, `estimate`, and
  `journals validate|verify|propose`. Exit code 3 means a budget stop.
- `data/journals.csv` holds 187 journals:
  - 22 seeds (7 ICA, 12 NCA, 3 AEJMC), each verified with free OpenAlex lookups.
  - 165 pending rows: 147 OpenAlex proposals from the Communication subfield, 16 AEJMC
    division and interest-group journals, and 2 former titles of seed journals.
- `docs/journal-list.md`: the method, the verification findings, the seeds' Communication
  shares, the proposals, and the share thresholds to choose from.
- `journals propose` writes `--pool`, every checked source with its share, and
  `--from-evidence` re-merges without API calls.
- `docs/backfill-estimate.md`: the seed backfill from 2000-01-01 to 2026-11-11 is 19,535 works,
  208 pages and $0.0208, and the JoC 2024 smoke run's numbers are recorded.
- `docs/data-card-draft.md`, which covers:
  - the record fields
  - licenses (OpenAlex metadata CC0, CommAtlas tags CC BY 4.0, abstracts not ours)
  - the abstract options: store abstracts, IDs and tags only, a rebuild script, or a hybrid
  - the rule that authors' race, gender or other personal attributes are never inferred

