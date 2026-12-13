# Licenses

This page lists the license of each part of CommAtlas, and the license decisions that are
still open.

## The parts
| Part | License | Notes |
|---|---|---|
| Software (`src/`, `tests/`) | Apache-2.0 | [LICENSE](../LICENSE) and [NOTICE](../NOTICE) |
| OpenAlex metadata in each record | CC0 1.0 | OpenAlex releases all of its data under CC0 |
| The journal list, `data/journals.csv` | CC0 1.0 for CommAtlas's own columns | The SJR quartile and rank come from SCImago. Public releases carry neither in this table (see below) |
| Each journal's membership in the SJR 2025 Communication category and its quartile in that category | CC BY-NC 4.0, with SCImago's citation | SCImago agreed in writing on 2026-12-03 (see below). Only in the SJR table (`sjr.parquet`, `sjr.csv.gz`), from version 1.2.0 on; its identifiers, copied from the journals table, stay CC0 1.0 |
| Abstract text | Not CommAtlas's | It belongs to the publisher or the authors. A shipped abstract keeps its own license; the release follows the abstract policy below |
| CommAtlas tags, the codebook, the reliability table and the data card | CC BY 4.0 | Tags start at S4 |
| The rebuild scripts, `scripts/rebuild_abstracts.py` and `scripts/rebuild_sjr.py` | Apache-2.0 | They ship in the dataset too, so they work while the code repository is private |

## The release pack, version 1.0.0 (built 2026-11-25, not published)
`commatlas release build` writes it to `data/release/1.0.0/` (gitignored). Each table's license,
and each column's in `fields.csv`; `LICENSES.md` in the pack says the same:

| Table | License |
|---|---|
| `works` | CC BY 4.0 as a whole; its OpenAlex fields, the journal-list columns and the harvest's bookkeeping CC0 1.0, marked per column |
| `abstracts` | Each row's own license for its text (`cc-by`, `cc-by-sa` with its share-alike terms, or `public-domain`); its other columns CC0 1.0 |
| `journals`, `exclusions` | CC0 1.0 (OpenAlex's identifiers and the journal list's own columns, as above) |
| `reliability`, `gold` (built, switched off), `fields.csv`, `codebook.csv`, the card | CC BY 4.0 |
| `rebuild_abstracts.py`, `rebuild_sjr.py` | Apache-2.0 |

- **Hugging Face's card** declares `license: other`, `license_name: commatlas-per-table`,
  `license_link: LICENSES.md`. Its documentation shows one license identifier per card, and
  `license: other` with a `license_name` for anything else ("In case of `license: other` please
  add the license's text to a `LICENSE` file inside your repo ... and set a name for it in
  `license_name`", huggingface.co/docs/hub/repositories-licenses, read 2026-11-25); it does not
  document a list. No single identifier is true of every table.
- **Kaggle** takes "exactly one entry" in `licenses`, and offers "`other`: Other (specified in
  description)" (Kaggle's dataset-metadata documentation, read 2026-11-25). The Kaggle copy uses
  `other`, and its description gives each table's license; no single license is claimed for
  the third-party abstracts.
- **Open abstracts left out:** 8 open-license abstracts whose text writes out an SJR quartile or
  rank beside the words SJR or SCImago (studies of journals, for example) are not in the
  `abstracts` table, since the release carries no SJR value, third-party text included.
  `rebuild_abstracts.py --abstracts abstracts.csv.gz` rebuilds them.

## Abstracts: D4, decided on 2026-11-11
The public release uses a hybrid of options A and C from the
[data card draft](data-card-draft.md):
- **Shipped with the text (A).** A work's abstract is shipped only when its license is CC BY,
  CC BY-SA, CC0 or public domain. There are no NC or ND licenses in that set.
  - **The license basis (D5, P15):** the license OpenAlex gives for the work's **primary
    location**, the version of record, whose abstract OpenAlex usually holds
    (`primary_location.license`). It is held in the `license_group` column.
  - The normalized table also keeps the best open-access location's license, the S2 basis.
- **Not shipped (C).** Every other work ships its OpenAlex id, its metadata and its tags,
  without the abstract. A rebuild script (planned for S5) fetches those abstracts from OpenAlex
  and rebuilds them from the inverted index. It checks each one against the SHA-256 that the
  release ships, so a user can see which abstracts changed after tagging.
- **Each record keeps its own license.** A shipped abstract carries its license string, and
  the license of the dataset as a whole does not replace it. A `cc-by-sa` abstract keeps its
  share-alike terms, so it is shipped under CC BY-SA, never relicensed under CC0 or CC BY.
- **Kept locally either way.** Abstracts are kept locally for tagging, in
  `data/interim/works.parquet`, which is never committed.
- **What D4 and D5 mean after S3c** (348,931 works, the 3,509 excluded works left out):
  - **54,792 works (15.7%) are open** by the primary location: `cc-by` 50,881, `cc-by-sa`
    2,842 and `public-domain` 1,069. By the best open-access location, the S2 basis, 57,762
    would be.
  - **36,211 works in the tagging scope** (articles and reviews in the 405 in-scope
    journals) have an abstract under an open license, so the release could ship that many
    abstracts.
  - OpenAlex uses no `cc0` string; CC0 appears as `public-domain`.

## The model behind the released tags (Claude Haiku 5.5, frozen on 2026-11-25)
The rule is that published outputs come from Apache-2.0 or MIT models unless this file says
otherwise. The decision is made at S4, from reliability against the human gold set. The
default plan:
- **Released tags** come from an Apache-2.0 model, run on Kaggle.
- **Agreement check.** Claude Haiku, through Anthropic's Batch API, codes the same items as a
  second coder, and the agreement between the two is reported. Any spending on this needs the
  maintainer's approval first.
- **Provenance.** Every tag records its provenance, its model name and the model's license.

**The exception (2026-11-24).** The pilot made Claude Haiku 5.5 (`claude-haiku-5-5`) the
planned tagger. It is not frozen until the one-call-per-work recipe has its own pilot.
- **The terms.** If Haiku's tags are released, they carry Anthropic's terms, not an open
  model's license. This is the exception to the rule that published outputs come from
  Apache-2.0 or MIT models.
- **What every tag records:** the model, its license as "Anthropic commercial terms", the
  prompt and codebook hashes, and the provenance `llm_generated_unreviewed`.
- **An open challenger.** The recipe's pilot (2026-11-25) also ran `openai/gpt-oss-120b`
  (Apache-2.0). It would have been preferred, making this exception unneeded, under the rule
  fixed before the runs. It fell short of that rule:
  - 8 fewer works matched on `primary_topic`, and 6 fewer on `primary_method`;
  - its two runs agreed on 25 and 26 of 29 works.

  So the exception stands. Haiku was frozen on 2026-11-25 (`data/gold/freeze_2026-11-25.json`),
  after its own pilot on Anthropic's Messages API. See
  [tagging-model-options.md](tagging-model-options.md).
- **The provenance value.** A model's tag on a work no person looked at is
  `llm_generated_unreviewed` (the maintainer, 2026-11-24): a model's output on a row no person
  reviewed, whose validity is the tag's score on the gold set.

## Where the texts went, and the terms read
The titles and abstracts of the 29 pilot works, the 294 gold works and the whole tagging
population (189,516 works, the gold works among them) have been sent to hosted models.

**Anthropic** (Claude Haiku 5.5, 2026-11-24 to 2026-11-26).
- **The pilot works** went through its API: the OpenAI-compatible endpoint (2026-11-24 and
  2026-11-25), then its own Messages API by Message Batches (runs c and d, 2026-11-25).
- **The 294 gold works** went once, on 2026-11-25, through its own Messages API by Message
  Batches, under the frozen set-up (`data/gold/freeze_2026-11-25.json`). Each warm-up sent only
  an invented text.
- **The population, 189,516 works,** went once, from 2026-11-25 20:10 UTC to 2026-11-26 01:33
  UTC, through its own Messages API by Message Batches. It ran in 19 slices under the same
  frozen set-up, with the maintainer's approval and a $100 cap; $46.29 was spent. Each warm-up
  sent only an invented text. Each work's text went once, apart from the 75 works whose first
  answer broke a rule, which were asked again in the same run.
- **The terms read:**
  - Anthropic does not use API data for training without permission (its data-retention page,
    read 2026-11-24);
  - the Message Batches page (read 2026-11-25): "Batch results are available for 29 days after
    creation." The run's own state files hold only batch ids, custom ids and counts, and they
    stay local and untracked.

**OpenRouter, then Parasail** (gpt-oss-120b, 2026-11-25). Every request named one endpoint
(`parasail/fp4`), with no fallback. It also required OpenRouter's data-collection setting
"deny" ("use only providers which do not collect user data") and zero data retention ("no
routine storage of prompts or responses after processing"). The terms were read on
2026-11-25:
- **Parasail, Inc.** (San Mateo, California):
  - its privacy policy (8 September 2026): "We do not store or log any personal data you send
    as Input" to the serverless service, and "We will not use your Input, or your Output ...
    to train our own models";
  - its terms (10 November 2025): serverless inputs are kept only "for the time it takes to
    generate Output and deliver that Output".
- **OpenRouter:**
  - its privacy policy (last updated 31 August 2026): "OpenRouter does not use your Inputs or
    Outputs for model training";
  - its zero-data-retention page: OpenRouter screens all inference requests, ZDR traffic
    included, for child sexual abuse material.
  - Its own prompt logging is an account setting, which the maintainer checks.
- **The Texas prohibited-technology list** (DIR, last updated 4 February 2026) names neither
  company.

The texts are abstracts from published journals, not participant data.

## SCImago Journal Rank (SJR): D6 of P15, settled by P18
**What the list takes from SJR.** The list includes every journal in SJR's "Communication"
subject category, from the 2025 edition (decision D2 of P12). For each journal it records the
edition, the quartile in that category and the rank in that category.

**SCImago's terms, as the planner read the pages on 2026-11-25.** SCImago's site refuses
scripted requests, so the pages were read in a browser by the planner. They replace the grant
quoted here before ("can be used for non-commercial purposes as long as it is cited"), which
came from a search capture and is on none of SCImago's pages now.
- **scimagolab.com/faqs-2/:** "All the information shown on our website can be used as long as
  the SJCR's website is cited." and "All information contained in the SCImago rankings is open
  access."
- **scimagojr.com/aboutus.php:** "If you use the information contained in this website in a
  scientific paper or report, please include cite as follows:", followed by the citation, which
  CommAtlas uses: SCImago, (n.d.). SJR - SCImago Journal & Country Rank [Portal]. Retrieved
  (date), from https://www.scimagojr.com. The page also gives "Contact e-mail:
  contact@scimago.es".
- **scimagojr.com/legal-notice.php:** "Regardless of their intended purpose, the total or
  partial reproduction, use, exploitation, distribution and commercialisation, requires in any
  case the prior written authorisation from the CONTROLLER." The controller is SCImago Research
  Group, S.L.
- **scimagojr.com/help.php?q=FAQ:** nothing on reuse or distribution.
- **Scopus.** SJR is computed from Scopus data. Elsevier's policy for journal metrics also
  bars any commercial use of them without its written permission
  (<https://dev.elsevier.com/journal_metrics.html>). CommAtlas is non-commercial.

**The rule for CommAtlas (since SCImago's answer of 2026-12-03, below).**
- **Two fields, in a table of their own.** A public release may carry each journal's
  membership in the SJR 2025 Communication category and its quartile in that category, only
  in a separate table under CC BY-NC 4.0, with the SCImago citation above. The other tables
  keep their own licenses.
- **Never ranks or SJR values,** in any table, nor any other column of the export.
- **What versions 1.0.0 to 1.1.1 carry.** Only each journal's identifiers (name, ISSNs,
  OpenAlex source id) and its inclusion reason, for example "in the SJR 2025 Communication
  category", with the SCImago citation above.
- **The SJR table, from version 1.2.0 on.** One row per row of the journals table:
  - **SCImago's fields, CC BY-NC 4.0:** `in_sjr_communication` (1 for the 499 journals in the
    2025 Communication category), `sjr_quartile` (for the 494 of them that SCImago gives one)
    and `sjr_edition` (2025);
  - **the identifiers, CC0 1.0,** copied from the journals table: `name`, `journal_key`,
    `openalex_source_id`, `issn_l`.

  The card has a section on it with the citation, and `LICENSES.md` a row. Every release
  builds it, the monthly ones included; another edition needs SCImago's permission again, and
  the build refuses one.

  **Version 1.2.0, released on 2026-12-12, is the first with the table:** on Hugging Face
  (the configuration `sjr`) and on Zenodo (`10.5281/zenodo.25138315`), whose record lists
  CC BY-NC 4.0 beside CC BY 4.0, CC0 1.0 and Apache-2.0.
- **CommAtlas's own selection rule stays CC0 1.0.** The journals table's `inclusion_reason`
  and the works table's `journal_origin` (`sjr`) say that a journal is listed because it is in
  the SJR 2025 Communication category, and cite SCImago. That is the journal list's own rule,
  not SCImago's data, so those columns keep CC0 1.0.
- **The release check refuses** a quartile in any other table, a rank or an SJR value in any
  table (the SJR table included), and the SJR table's SCImago fields under any license but
  CC BY-NC 4.0, in `fields.csv` or in `LICENSES.md`.
- **The Kaggle copy leaves the SJR table out.** A Kaggle dataset takes one license; its
  description says the table is on Hugging Face and Zenodo.
- **Regenerating the SJR fields.** `scripts/rebuild_sjr.py`, which also ships in the dataset,
  adds the edition, quartile and rank columns, and from version 1.2.0 on the SJR value
  (`sjr_value`), to the released journals table from the user's own SCImago export.
  - It checks the export against the SHA-256 that CommAtlas records: `e7259e6e…fc26` for the
    2025 Communication export, given in full in [journal-list.md](journal-list.md).
  - It then matches the journals by ISSN, as `commatlas journals sjr` does. Run on 2026-11-25
    with the 2025 export on the released table, it gave the same edition, quartile and rank as
    `data/journals.csv` for all 627 rows (499 matched, 128 without an SJR entry).
- **The SJR export is not redistributed.** It lives in `data/external/`, which is gitignored.
- **Internal use.** The quartile stratifies the gold set and helps scope tagging. Inside the
  private repository that is the non-commercial, cited use the grant allows.
- **The permission request.** The maintainer sent it to contact@scimago.es on 2026-11-25
  ([drafts/scimago-permission.md](drafts/scimago-permission.md), with the one sentence changed
  before sending). It asks to redistribute category membership and quartiles under CC BY 4.0,
  or else under a non-commercial license.

**SCImago's answer (received 2026-12-03).** The SCImago Team answered by email; the
maintainer keeps the email. Its key sentences:
- **What it allows:** "We are pleased to confirm that you may incorporate and redistribute the
  two requested fields (journal membership in the Communication subject category and its
  corresponding quartile for 2025) as part of the CommAtlas dataset, provided that the
  information is used exclusively for non-commercial purposes and SCImago is properly cited."
- **The license:** "Accordingly, redistribution under the Creative Commons
  Attribution-NonCommercial 4.0 International (CC BY-NC 4.0) license is acceptable for the
  requested information."
- **The citation:** "The proposed citation is correct", that is, the citation above, as the
  request gave it.

So CommAtlas may redistribute, for non-commercial purposes and with SCImago cited, each
journal's membership in the SJR 2025 Communication category and its quartile in that
category, under CC BY-NC 4.0.

**What the answer does not cover:**
- the ranks, which the request did not ask for;
- SJR values, or any other column of the export;
- quartiles in other SJR categories;
- any commercial use;
- CC BY 4.0, which the request asked for first: the answer accepts CC BY-NC 4.0 only.

### Tracked files with SJR-derived values
Found on 2026-11-11 with `git grep` over the tracked files and `git log -G` over the history,
for quartiles, ranks, SJR values and the gold set's cell labels; refreshed on 2026-11-25 by a
scan of every commit of every ref (14 refs, 206 commits). The repository is private.

**What SCImago's answer covers (2026-12-03).** The quartiles in the Communication category,
the quartile groups and the counts by quartile are covered. Two kinds of values are not:
- the ranks: in `data/journals.csv`, in `docs/journal-list.md` and in the history of this file;
- the quartiles in other SJR categories: in `results/low_share_review.csv` (`sjr_categories`).

The maintainer has asked SCImago about both, and the repository stays private until SCImago
agrees. Without that, the files that hold them need a decision before the repository is made
public: remove the values, aggregate them, or rewrite the history.

| File | What it holds | Where | Covered by the answer |
|---|---|---|---|
| `data/journals.csv` | `sjr_quartile` and `sjr_rank` for each SJR journal. The `reason` of an SJR row repeats them (a quartile and "rank N of 499") | now and in history | The quartiles; **not the ranks** |
| `docs/journal-list.md` | The quartile and rank of the seeds and of the 17 unmatched journals, and the included journals by quartile | now and in history | The quartiles and the counts by quartile; **not the ranks** |
| `results/low_share_review.csv` | `sjr_quartile` for each journal, and `sjr_categories`, which gives the quartile in every SJR category | now and in history | `sjr_quartile`; **not the other categories' quartiles** in `sjr_categories` |
| `data/gold/samples_v0.csv`, `data/gold/samples_v1.csv`, `data/gold/samples_v2.csv` | `quartile_group`, the gold-set cell label of each sampled work (v2: the 330 works of the gold set and the pilot) | now and in history | Yes |
| `docs/backfill-estimate.md` | Journals, works and credits by quartile (aggregates) | now and in history | Yes |
| `reports/2026-11-11_R12_…md` | The export's journals by quartile, and the included journals and works by quartile (aggregates) | now and in history | Yes |
| `reports/2026-11-11_R15_…md`, `reports/2026-11-11_R21_…md` | The gold-set allocation by quartile group and decade: the cell labels and sizes. R21 also gives the included journals by quartile | now and in history | Yes |
| `reports/2026-11-19_R74_…md`, `reports/2026-11-21_R77_…md` | The gold set's cells by quartile group and decade, with their sizes and weights | now and in history | Yes |
| `docs/licenses.md` (this file) | One real journal's quartile and rank, quoted as an example of a `reason` | history only; replaced by a generic example on 2026-11-25 | The quartile; **not the rank** |
| `docs/data-card-draft.md` | Works by quartile, in its S2 version (aggregates) | history only; removed in `f1f3cac` | Yes |

- **Names only, no values:** `CHANGELOG.md` (the check "Q1 to Q4"), the P12 and P15 prompts
  (column names and the design's quartile by decade) and R18 (a file list). `src/` names the
  columns, and the tests use invented values.

- **The maintainer's private workspace repository** holds copies of the R12, R15 and R21
  reports, with the same aggregates.
- **Other SJR-export fields,** which are not quartiles, ranks or SJR values:
  - `results/quality_review.csv`: `sjr_coverage_start`
  - `results/source_identity.csv`: `sjr_coverage` and `sjr_publisher`
  - `results/title_search_unmatched.csv`: `sjr_publisher` and the SJR ISSNs
  - `data/journals.csv`: `sjr_edition`, and the names, ISSNs and publishers of the SJR rows
    that OpenAlex did not match
- **Not SCImago data.** The prompt files only name the quartile groups of the gold-set design.
  `src/` names the columns, and the tests use invented values.
- **Gitignored, never published:**
  - `data/external/` (the export)
  - `data/interim/works.parquet` (the `journal_sjr_quartile` column)
  - `data/interim/works_summary.json` (counts by quartile and by gold-set cell)
  - the report bundles
