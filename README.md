# CommAtlas

A living dataset of the works published in communication journals, built from
[OpenAlex](https://openalex.org) and updated monthly, with topic and method tags that are
validated against human coding.

## The dataset
CommAtlas gives meta-science research on communication a ready-made corpus. A study of the
field, for example of methods or topics over time, can start from it instead of rebuilding a
journal corpus from scratch. Version 1.2.0 (December 2026) holds:

- **the works:** the OpenAlex records of 351,576 works from 491 communication journals
  ([data/journals.csv](data/journals.csv)), from 2000 onward
- **the tags:** topic and method tags on 191,149 research articles and reviews. Each was
  checked against two people's coding of a gold set of 300 works, and a tag that does not reach
  Krippendorff's alpha of 0.70 is left out
- **the rest:** a reliability table per tag, the abstracts that have an open license, the
  changes since the version before, a data card and a codebook

**Where it is:**
- **Hugging Face:**
  [huggingface.co/datasets/obadakr/commatlas](https://huggingface.co/datasets/obadakr/commatlas),
  the working copy, updated monthly
- **Zenodo:** the archived versions. Version 1.2.0 is
  [10.5281/zenodo.25138315](https://doi.org/10.5281/zenodo.25138315), and the DOI of all
  versions is [10.5281/zenodo.24564817](https://doi.org/10.5281/zenodo.24564817)
- **Kaggle:** [a copy](https://www.kaggle.com/datasets/obadakraishan/commatlas)

Questions, corrections and removal requests are welcome in this repository's
[issues](https://github.com/obadaKraishan/commatlas/issues) or in the dataset's
[Community tab](https://huggingface.co/datasets/obadakr/commatlas/discussions).

## This repository
It holds the code that builds the dataset, and the records behind its decisions:

- **The journal list** ([docs/journal-list.md](docs/journal-list.md)): how the 491 journals were
  chosen. They are the journals of ICA, NCA and AEJMC, 13 AEJMC division journals, two former
  titles, and the SCImago (SJR) 2025 "Communication" category, matched to OpenAlex.
- **The harvester.** It uses cursor paging and writes gzip JSONL. It logs the cost of every
  request, stops before the day's spending passes a set cap, and resumes the next day.
  `commatlas check` verifies every harvest.
- **Normalization** to one Parquet row per work, with abstracts rebuilt from OpenAlex's
  inverted index, misattributed works flagged through `data/exclusions.csv`, and a language
  check on every abstract in the tagging scope (405 of the 491 journals).
- **The codebook** ([docs/codebook.md](docs/codebook.md)), in
  [reliacode](https://github.com/obadaKraishan/reliacode)'s format, and the coding kit the two
  human coders used: sheets, checks, agreement, and a guide
  ([docs/share/coder-guide.pdf](docs/share/coder-guide.pdf)).
- **The tagging** (`commatlas tag`) with Claude Haiku 5.5, and its scores against the gold
  set's agreed codes: the [validation plan](docs/validation-plan.md), fixed before any model
  tag, and [how the model was chosen](docs/tagging-model-options.md).
- **The release pack and the monthly update** (`commatlas release`, `commatlas monthly`): the
  tables, the card, the checks that every release must pass, and the report of what changed.
- **The licenses** of every part ([docs/licenses.md](docs/licenses.md)).

Harvested records, abstracts and coding sheets are never in this repository: tracked files hold
OpenAlex ids, journal names, codes and counts.

**Releases and commits.** The commit that each release from 1.1.0 to 1.2.0 names in its
`manifest.json` comes from the history before this repository was made public, so it is not
found here. Each version's tag (`v1.1.0`, `v1.1.1`, `v1.2.0`) marks the same code. Commit messages
from before this repository was made public (17 December 2026) name pull requests #1 to #29 of the
earlier private repository; GitHub links those numbers to this repository's own issues and pull
requests, which are different ones.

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

## License
- **The code** is licensed under Apache-2.0 ([LICENSE](LICENSE)), which covers the code only.
- **The data:** the OpenAlex metadata and CommAtlas's own columns in the journal list are
  CC0 1.0, and the CommAtlas tags are CC BY 4.0.
- **SCImago's values.** Some tracked files hold quartiles, ranks and other fields from
  SCImago's export of the SJR 2025 "Communication" category. They are SCImago's, used with its
  written permission for **non-commercial purposes only**, under
  [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). [NOTICE](NOTICE) names the
  files and gives the citation.

[docs/licenses.md](docs/licenses.md) gives the license of every part.
