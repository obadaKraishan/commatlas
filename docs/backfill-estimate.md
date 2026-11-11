# Backfill estimate

## S2: every included journal, 2000-01-01 to 2026-11-11
Estimated on 2026-11-11 for the 488 `include=yes` journals of the S2 list
([journal-list.md](journal-list.md)) with:

```bash
uv run commatlas estimate --from-date 2000-01-01 --to-date 2026-11-11 \
  --limit-works 600000 --limit-gzip-gb 12
```

| | Value |
|---|---|
| Works (core corpus) | **351,885** |
| Pages (requests) | **3,765**, the sum over journals of ceil(works / 100) |
| Cost | **3,765 credits = $0.3765**, which is 47% of the $0.80 daily cap |
| Request time | **about 42 to 126 min**, at 0.67 to 2 s per page |
| Raw size | **about 6.2 GB** of JSONL, uncompressed, and **about 1.1 GB gzip** |
| Limits set by P12 (600,000 works, 12 GB gzip) | **Within** |
| Days | One. The day's remaining budget was about 6,844 credits |
| The estimate's own cost | 20 credits ($0.0020) |

**How it is computed.**
- **Counts.** They come from ten group-by calls, each over at most 100 ISSNs (906 in all),
  grouped by `primary_location.source.id`. Calls are batched by journal, so no journal's
  ISSNs are split between two calls.
- **No hidden sources.** No group came back under a source id outside the list, and no listed
  source came back twice. So no second OpenAlex source shares one of these ISSNs.
- **Size.** It uses the S1 smoke run's 17,614 bytes per work and its gzip ratio of 5.71
  (level 6). Those are 2024 records, the largest kind, so the size is an upper estimate.

**By origin**

| origin | Journals | Works | Pages | Cost | Minutes | GB raw | GB gzip |
|---|---|---|---|---|---|---|---|
| seed | 22 | 19,535 | 208 | $0.0208 | 2 to 7 | 0.34 | 0.06 |
| aejmc_division | 13 | 7,925 | 85 | $0.0085 | 1 to 3 | 0.14 | 0.02 |
| former_title | 2 | 341 | 4 | $0.0004 | 0 to 0 | 0.01 | 0.00 |
| sjr | 451 | 324,084 | 3,468 | $0.3468 | 39 to 116 | 5.71 | 1.00 |
| **Total** | **488** | **351,885** | **3,765** | **$0.3765** | **42 to 126** | **6.20** | **1.09** |

**By SJR 2025 quartile in Communication**

| Quartile | Journals | Works | Pages | Cost | GB gzip |
|---|---|---|---|---|---|
| Q1 | 125 | 144,299 | 1,504 | $0.1504 | 0.45 |
| Q2 | 124 | 89,324 | 957 | $0.0957 | 0.28 |
| Q3 | 124 | 64,894 | 711 | $0.0711 | 0.20 |
| Q4 | 104 | 48,076 | 536 | $0.0536 | 0.15 |
| Not in SJR, or no quartile | 11 | 5,292 | 57 | $0.0057 | 0.02 |

**The largest journals**

| Journal | Works | Note |
|---|---|---|
| Proceedings of the International Technical Meeting of the Satellite Division of The Institute of Navigation, ION GNSS+ | 6,107 | Satellite navigation, filed by Scopus under Communication. In by D2, and a candidate to drop at the S4 scope decision |
| Journal of Media Literacy Education | 4,066 | Large for a journal founded in 2009; check its work types after normalization |
| New Media & Society | 3,866 | |
| Health Communication | 3,760 | |
| International Journal of Communication | 3,734 | |
| Media International Australia | 3,178 | |
| Information, Communication & Society | 3,173 | |
| Interface: Communication, Health, Education | 3,046 | |
| Journalism & Mass Communication Quarterly | 3,000 | Seed |
| Journalism | 2,688 | |

The median journal has 553 works since 2000, and 11 have fewer than 50. Two have none under
their ISSNs: *Paralleles* and *Global Media Journal, Canadian Edition*. Each still costs one
call.

## S1: the 22 seed journals (for the record)
- **The estimate.** Made on 2026-11-11 for the seeds alone: 19,535 works, 208 pages, $0.0208.
- **Work types.** 80% articles: 15,621 articles, 2,613 book reviews, 580 paratext, 476
  editorials, 119 errata, 107 reviews and 19 others. No work was dated after 2026.
- **Corpus.** `corpus=all` adds 21 works (0.1%) to the default core corpus, which the
  harvester uses.

## Smoke run (S1, 2026-11-11)
`uv run commatlas harvest --issn 0021-9916 --year 2024`

| | Value |
|---|---|
| Works fetched | 52 (52 unique; `meta.count` 52), every one from source S107737141 |
| Pages | 1 |
| Logged cost | 1 credit = $0.0001 |
| Time | 0.67 s for the request; 5.2 s for the whole harvest, mostly the first writes to the external data drive waking up |
| Output | 52 JSONL lines, 916 KB uncompressed (160 KB with gzip level 6), SHA-256 matching the manifest; manifest `complete: true` |
| Content | 49 articles, 2 book reviews, 1 erratum; all English; 51 of 52 have an abstract inverted index |
