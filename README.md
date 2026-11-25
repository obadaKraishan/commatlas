# CommAtlas

A living dataset of the works published in communication journals, built from
[OpenAlex](https://openalex.org) and updated monthly, with topic and method tags that are
validated against human coding.

## Goal
CommAtlas gives meta-science research on communication a ready-made corpus. A study of the
field, for example of methods or topics over time, can start from it instead of rebuilding a
journal corpus from scratch. v1 will hold:

- the OpenAlex records of works in a reviewed list of communication journals
  ([data/journals.csv](data/journals.csv)), from 2000 onward
- topic and method tags for each work, with a reliability table per tag: a tag that does not
  reach Krippendorff's alpha of 0.70 against the human gold set is dropped
- a data card, a codebook and a monthly update log

The dataset will be published on Hugging Face and Zenodo with a DOI.

## Status
Pre-release; the repository is private until v1. Sessions 1 to 3 (November 2026) built the
following:

- **The journal list** ([docs/journal-list.md](docs/journal-list.md)). It includes 491
  journals:
  - the 22 journals of ICA, NCA and AEJMC
  - 13 AEJMC division journals
  - two former titles
  - the SCImago (SJR) 2025 "Communication" category, matched to OpenAlex by ISSN, and three
    journals by their OpenAlex source ids
- **An OpenAlex harvester.** It uses cursor paging and writes gzip JSONL. It logs the cost of
  every request, stops hard before the day's spending passes a set cap, and resumes the next
  day. `commatlas check` verifies every harvest.
- **A backfill** of 352,440 works published from 2000 to November 2026. It is kept locally
  and is not released.
- **Normalization** to one Parquet row per work, with abstracts rebuilt from OpenAlex's
  inverted index, and a seeded sample for checking declared languages by hand.
- **A language check** on every in-scope abstract: two methods must agree before a work's
  language for tagging differs from the one OpenAlex declares.
- **Data quality and scope (S3).**
  - 3,509 works that OpenAlex misattributes to one journal are flagged through
    `data/exclusions.csv`.
  - 86 journals are harvested but out of the tagging scope: two by decision, and 84 from the
    maintainer's review of the journals with under 1% of their works in OpenAlex's
    Communication subfield. 405 journals are in it.
  - Review lists for the maintainer are in `results/`.
- **Codebook 1.0** ([docs/codebook.md](docs/codebook.md)), in
  [reliacode](https://github.com/obadaKraishan/reliacode)'s format: topics collapsed from ICA's
  divisions, and methods. Its version 1.0 adds the decision rules the two pilot coders agreed
  on.
- **A gold set** of 300 works and a 30-work pilot, seeded and weighted. Two coders have coded
  the pilot, and their agreement is measured. The gold set was drawn again (v2) on the
  population the language check settled.
  - **Coding.** Both coders have coded it, and hand coding is finished. Their agreement is
    measured with reliacode (alpha, kappa and intervals, per variable).
  - **The gold standard** for scoring model tags is the cells on which the two coders agree.
- **A coding kit** for the coders (S3b): spreadsheet sheets with a dropdown per variable, a
  check for returned sheets, a measure of two coders' agreement, a blind recheck, and a coder
  guide
  ([docs/share/coder-guide.pdf](docs/share/coder-guide.pdf)).
- **A tagging script** (`commatlas tag`): reliacode's `code()` through any OpenAI-compatible
  endpoint, with a ledger, a budget on calls, tokens and cost, checked parts and resume. A
  private Kaggle kernel (`kaggle/tag/`) runs open models with vLLM, and `commatlas score`
  scores runs by the [validation plan](docs/validation-plan.md).
- **A pilot on 29 works** (S4b) made Claude Haiku 5.5 the planned tagger. It is not frozen
  until a one-call-per-work recipe has its own pilot
  ([docs/tagging-model-options.md](docs/tagging-model-options.md)).
- **A draft data card** ([docs/data-card-draft.md](docs/data-card-draft.md)) and the license
  plan ([docs/licenses.md](docs/licenses.md)).

No tags exist yet. The plan is in [docs/roadmap.md](docs/roadmap.md).

## Use
```bash
uv sync
uv run commatlas journals validate          # check data/journals.csv
uv run commatlas usage                      # today's logged OpenAlex cost
uv run commatlas estimate                   # works, pages, cost and size of a backfill
uv run commatlas harvest --all --from-date 2000-01-01 --to-date 2026-11-11   # resumes
uv run commatlas check --from-date 2000-01-01 --to-date 2026-11-11          # verify it
uv run commatlas normalize --from-date 2000-01-01 --to-date 2026-11-11      # Parquet
```
The harvester needs a free OpenAlex API key in the `OPENALEX_API_KEY` environment variable.
It sends the key in the `Authorization` header, never in a URL, and never prints or logs it.
Each response's cost is appended to `data/usage_log.csv`. A run stops before the day's logged
cost (UTC) would pass $0.80, prints how to resume after midnight UTC, and skips the journals
it already finished. Raw records are written as gzip JSONL under `data/raw/`, and the
normalized table goes to `data/interim/`. Neither is ever committed.

## AI-use disclosure
CommAtlas is developed with [Claude Code](https://claude.com/claude-code), an AI coding
assistant. The author directs the work, reviews the changes, and is responsible for the code and
its correctness. Commits made with Claude Code carry a `Co-Authored-By: Claude` trailer, so the
history shows which changes were AI-assisted.

Claude Code writes the software and the documentation, and runs the harvest and
normalization commands; it does not tag records. The tags will come from a separate batch
pipeline that records the model used for every tag, and they are checked against human coding
before release.

The [prompts/](prompts/) and [reports/](reports/) folders hold the session-by-session record of
the AI-assisted development.

## License
The software is licensed under Apache-2.0 ([LICENSE](LICENSE), [NOTICE](NOTICE)). The OpenAlex
metadata is CC0, and the CommAtlas tags will be released under CC BY 4.0. See
[docs/data-card-draft.md](docs/data-card-draft.md).
