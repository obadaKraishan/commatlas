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
Pre-release; the repository is private until v1. Session 1 (November 2026) set up the
following:

- **The journal list.** It holds journals published by ICA, NCA and AEJMC, plus proposed
  additions that are awaiting review ([docs/journal-list.md](docs/journal-list.md)).
- **An OpenAlex harvester.** It uses cursor paging, logs the cost of every request, and stops
  hard before the day's spending passes a set cap.
- **A draft data card** ([docs/data-card-draft.md](docs/data-card-draft.md)).

No tags exist yet. The plan is in [docs/roadmap.md](docs/roadmap.md).

## Use
```bash
uv sync
uv run commatlas journals validate          # check data/journals.csv
uv run commatlas usage                      # today's logged OpenAlex cost
uv run commatlas harvest --issn 0021-9916 --year 2024
```
The harvester needs a free OpenAlex API key in the `OPENALEX_API_KEY` environment variable.
It sends the key in the `Authorization` header, never in a URL, and never prints or logs it.
Each response's cost is appended to `data/usage_log.csv`. A run stops before the day's logged
cost (UTC) would pass $0.80. Raw records are written as JSONL under `data/raw/`, which is never
committed.

## AI-use disclosure
CommAtlas is developed with [Claude Code](https://claude.com/claude-code), an AI coding
assistant. The author directs the work, reviews the changes, and is responsible for the code and
its correctness. Commits made with Claude Code carry a `Co-Authored-By: Claude` trailer, so the
history shows which changes were AI-assisted.

Claude Code writes the software and the documentation; it does not tag records. The tags will
come from a separate batch pipeline that records the model used for every tag, and they are
checked against human coding before release.

The [prompts/](prompts/) and [reports/](reports/) folders hold the session-by-session record of
the AI-assisted development.

## License
The software is licensed under Apache-2.0 ([LICENSE](LICENSE), [NOTICE](NOTICE)). The OpenAlex
metadata is CC0, and the CommAtlas tags will be released under CC BY 4.0. See
[docs/data-card-draft.md](docs/data-card-draft.md).
