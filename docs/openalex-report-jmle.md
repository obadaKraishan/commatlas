# Draft report to OpenAlex: works attributed to the Journal of Media Literacy Education

**Status: a draft for the maintainer to send.** It has not been sent.

- **Where to send it:** OpenAlex's support or data-fix channel (help.openalex.org).
- **What is in it:** counts as of 2026-11-11, and work ids only. No titles are reproduced, and
  the ids can be looked up at `https://api.openalex.org/works/<id>`.

---

**Subject:** Repository items attributed to the source S2764761010 (Journal of Media Literacy
Education)

Hello,

The OpenAlex source **S2764761010**, *Journal of Media Literacy Education* (ISSN 2167-8715),
appears to hold many works that are not articles of that journal. They look like other
collections of the University of Rhode Island's DigitalCommons repository, where the journal
was once hosted.

**What we found** (works with a publication date from 2000-01-01 to 2026-11-11, queried by the
journal's ISSN on 2026-11-11):

| | Works |
|---|---|
| Attributed to the source | 4,066 |
| Plausibly the journal's own articles: dated 2009 or later (the journal began in 2009), with a DOI under the journal's prefix 10.23860 or a landing page on `digitalcommons.uri.edu/jmle/` | 557 |
| Probably not the journal's: dated before 2009, or without its DOI prefix and on another repository collection | 3,509 |
| … of those, without any DOI | 3,456 |

The 3,509 works sit on landing pages in **186 other collections** of `digitalcommons.uri.edu`.
The largest, with one example work id each, are:

| Repository collection (URL path) | Works | Example |
|---|---|---|
| `/srhonorsprog` (senior honors projects) | 842 | W101428307 |
| `/dissertations` | 262 | W100796279 |
| `/lib_cd_impct` | 177 | W100006686 |
| `/mechanical-engineering-capstones` | 156 | W7110463664 |
| `/glbtc` | 115 | W100928358 |
| `/textiles_seminar` | 103 | W113827482 |
| `/researchecondev_reports` | 100 | W7208856792 |
| `/idcr` | 81 | W7210309847 |

Could the works outside the journal's own collection be detached from S2764761010? We are glad
to send the full list of 3,509 work ids.

Thank you for OpenAlex.

---

**For CommAtlas.**
- **The list.** The 3,509 works are flagged in `data/exclusions.csv`, under the rules
  `jmle_before_2009` (587) and `jmle_not_journal_item` (2,922). Raw data is kept unchanged.
- **Regeneration.** `commatlas quality --write` regenerates the list from the harvested data.
- **The full id list for OpenAlex** is the `work_id` column of those rows.
- **Afterwards.** If OpenAlex fixes the source, a later harvest and `quality` run shrink the
  list on their own.
