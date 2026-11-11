# Backfill estimate

Estimated on 2026-11-11 with `uv run commatlas estimate --from-date 2000-01-01 --to-date
2026-11-11`. Each journal is harvested on its own with cursor paging at 100 per page.

## The 22 seed journals, 2000-01-01 to 2026-11-11

| | Value |
|---|---|
| Works (core corpus) | **19,535** |
| Pages (requests) | **208**, the sum over journals of ceil(works / 100) |
| Cost | **208 credits = $0.0208**, which is 2.6% of the $0.80 daily cap |
| Request time | **about 2.3 min** at 0.67 s per page, the one smoke-run page. Pages of 100 works are larger, so allow 2.3 to 7 min (0.67 to 2 s per page) |
| Raw size | **about 345 MB** of JSONL, at the smoke run's 17.6 KB per work (uncompressed, all fields) |
| Days | One. The whole backfill fits in a single day's free budget |

The counts come from **one group-by call** (1 credit): works filtered by the seeds' 44 ISSNs,
grouped by `primary_location.source.id`. Every group maps to a listed source, so there are no
duplicate source records hidden behind an ISSN. Free alternatives were considered and
rejected:
- A source's own `works_count` mixes all years and both corpora.
- Its `counts_by_year` covers only recent years.

The group-by is therefore the cheapest exact count from 2000 onward.

| Journal | Works | Pages |
|---|---|---|
| Journalism & Mass Communication Quarterly | 3,000 | 30 |
| Journal of Communication | 1,820 | 19 |
| Journalism & Mass Communication Educator | 1,261 | 13 |
| Journal of Computer-Mediated Communication | 1,182 | 12 |
| Communication Teacher | 1,086 | 11 |
| Critical Studies in Media Communication | 1,078 | 11 |
| Quarterly Journal of Speech | 1,063 | 11 |
| Communication Education | 1,015 | 11 |
| Text and Performance Quarterly | 911 | 10 |
| Review of Communication | 904 | 10 |
| Journal of Applied Communication Research | 871 | 9 |
| Human Communication Research | 854 | 9 |
| Communication, Culture & Critique | 827 | 9 |
| Communication Theory | 823 | 9 |
| Communication and Critical/Cultural Studies | 729 | 8 |
| Communication Monographs | 719 | 8 |
| Annals of the International Communication Association | 508 | 6 |
| Journal of International and Intercultural Communication | 421 | 5 |
| Journalism & Communication Monographs | 276 | 3 |
| Communication and Democracy | 120 | 2 |
| Communication and Race | 46 | 1 |
| Global Perspectives in Communication | 21 | 1 |

**What the works are** (seeds, 2000 to today):

| Type | Works |
|---|---|
| article | 15,621 (80%) |
| book-review | 2,613 |
| paratext (front and back matter) | 580 |
| editorial | 476 |
| erratum | 119 |
| review | 107 |
| letter, other, retraction | 19 |

The tagging pass will likely keep `article` and `review` only. That decision belongs to S2
and S3.

**By year:** 503 to 903 works a year (2006 is the largest year). No work is dated after 2026,
so the end date excludes no forward-dated issues.

**Corpus:** `corpus=all` adds the expansion corpus, and it gives 19,556 works against core's
19,535. That is 21 more, or 0.1%. The harvester uses the default core corpus.

## If every pending journal with an ISSN were approved
The 85 pending journals that have an ISSN and an OpenAlex source add **65,981 works and 702
pages ($0.0702, about 8 to 25 min)**. Together with the seeds that makes 85,516 works, 910
pages and about $0.09, still one day. The raw size would be **about 1.5 GB**, more than the
1 GB above which the hub asks the maintainer first. Two ways to shrink it:
- `select=` the fields CommAtlas uses.
- Compress the JSONL (JSON typically shrinks 5 to 8 times).

## Smoke run (2026-11-11)
`uv run commatlas harvest --issn 0021-9916 --year 2024`

| | Value |
|---|---|
| Works fetched | 52 (52 unique; `meta.count` 52), every one from source S107737141 |
| Pages | 1 |
| Logged cost | 1 credit = $0.0001 |
| Time | 0.67 s for the request; 5.2 s for the whole harvest, mostly the first writes to the external data drive waking up; 5.3 s wall time including start-up |
| Output | 52 JSONL lines, 916 KB, SHA-256 matching the manifest; manifest `complete: true` |
| Content | 49 articles, 2 book reviews, 1 erratum; all English; 51 of 52 have an abstract inverted index |
| Corpus | core 52, all 52 |
