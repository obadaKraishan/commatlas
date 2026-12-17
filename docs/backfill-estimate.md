# Backfill estimate

## Every included journal, 2000-01-01 to 2026-11-11
Estimated on 2026-11-11 for the 488 `include=yes` journals of the list as it was then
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
| Limits set beforehand (600,000 works, 12 GB gzip) | **Within** |
| Days | One. The day's remaining budget was about 6,844 credits |
| The estimate's own cost | 20 credits ($0.0020) |

**How it is computed.**
- **Counts.** They come from ten group-by calls, each over at most 100 ISSNs (906 in all),
  grouped by `primary_location.source.id`. Calls are batched by journal, so no journal's
  ISSNs are split between two calls.
- **No hidden sources.** No group came back under a source id outside the list, and no listed
  source came back twice. So no second OpenAlex source shares one of these ISSNs.
- **Size.** It uses the smoke run's 17,614 bytes per work and its gzip ratio of 5.71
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
| Proceedings of the International Technical Meeting of the Satellite Division of The Institute of Navigation, ION GNSS+ | 6,107 | Satellite navigation, filed by Scopus under Communication. In by the SJR rule; harvested, but later left out of the tagging scope |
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

## The backfill as run (2026-11-11)
`uv run commatlas harvest --all --from-date 2000-01-01 --to-date 2026-11-11`, then
`uv run commatlas check --from-date 2000-01-01 --to-date 2026-11-11 --deep`.

| | Estimate | Harvest (latest run per journal) |
|---|---|---|
| Journals | 488 | **488, all complete** |
| Works | 351,885 | **351,907** (OpenAlex added 22 in the hour between) |
| Pages and credits | 3,765 | 3,777 in the first run, plus 171 for the re-runs below = **3,948 credits, $0.3948** |
| Time | 42 to 126 min | **44 min 26 s** (12:32 to 13:16 UTC), median 0.63 s per page |
| Raw size | 6.20 GB, 1.09 GB gzip | **4.98 GB uncompressed, 0.74 GB gzip** (14,145 bytes per work, gzip ratio 6.75); 0.94 GB on disk with the superseded runs |
| Errors | | 3 HTTP 504s on one journal, each retried with backoff (0 credits) |

**The manifest check.** For each journal's latest run, the check confirms four things:
- the run is complete
- works equal `meta.count`
- unique ids equal works
- the file's size and SHA-256 match, and every line reads back

The first run passed for 477 journals. **11 came back one work short of `meta.count`**,
although the count did not change between their pages:

| Journal | Works | `meta.count` |
|---|---|---|
| Social Semiotics | 1,184 | 1,185 |
| Cultural Trends | 1,151 | 1,152 |
| Journal of Empirical Research on Human Research Ethics | 1,173 | 1,174 |
| Journal of Intercultural Communication Research | 544 | 545 |
| International Journal of Performance Arts and Digital Media | 579 | 580 |
| ION GNSS+ | 6,106 | 6,107 |
| Cuadernos.info | 779 | 780 |
| Interface | 3,045 | 3,046 |
| Doxa Comunicación | 631 | 632 |
| Journal of Autoethnography | 358 | 359 |
| Perspectivas em Ciência da Informação | 1,025 | 1,026 |

**Finding and fixing the gap.**
- **The diagnosis.** Offset paging (`page=`, `select=id`, 4 credits) of the Journal of
  Autoethnography returned all 359 works, including W7125947956, a 2026 article that the
  cursor had skipped. It is an ordinary record: a single lookup returns it.
- **The fix.** One `--redo` of each of the 11 journals (171 credits) returned every work. After
  that, **all 488 journals pass**. The cursor skips were transient.
- **The old runs stay.** The 11 superseded runs stay on the drive, because runs are never
  overwritten.

**Lesson for the monthly update:** run `commatlas check` after every harvest, and redo
any journal whose works fall short of `meta.count`.

## The 22 seed journals (for the record)
- **The estimate.** Made on 2026-11-11 for the seeds alone: 19,535 works, 208 pages, $0.0208.
- **Work types.** 80% articles: 15,621 articles, 2,613 book reviews, 580 paratext, 476
  editorials, 119 errata, 107 reviews and 19 others. No work was dated after 2026.
- **Corpus.** `corpus=all` adds 21 works (0.1%) to the default core corpus, which the
  harvester uses.

## Smoke run (2026-11-11)
`uv run commatlas harvest --issn 0021-9916 --year 2024`

| | Value |
|---|---|
| Works fetched | 52 (52 unique; `meta.count` 52), every one from source S107737141 |
| Pages | 1 |
| Logged cost | 1 credit = $0.0001 |
| Time | 0.67 s for the request; 5.2 s for the whole harvest, mostly the first writes to the external data drive waking up |
| Output | 52 JSONL lines, 916 KB uncompressed (160 KB with gzip level 6), SHA-256 matching the manifest; manifest `complete: true` |
| Content | 49 articles, 2 book reviews, 1 erratum; all English; 51 of 52 have an abstract inverted index |
