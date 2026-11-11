# Ticket for OpenAlex: repository items attached to a journal source

**Status: a draft for the maintainer to file.** It has not been sent.

- **Where:** OpenAlex's contact form at <https://openalex.org/contact> (its designated channel
  for data issues), with a copy to support@openalex.org.
- **Attachment:** `results/openalex_report_jmle_works.csv`.
- **What is in it:** counts as of 2026-11-11, work ids and OAI ids only. No titles.

It reports one source.
- **Checked, and nothing to report:** two other journal sources with DOI-less copies on
  repository hosts.
  - **S2764677374** (*Communication Sciences and Disorders*): its copies are the journal's
    own pre-DOI articles on Korea's KCI repository.
  - **S2738974037** (*Journal of Transnational American Studies*): its copies are on
    eScholarship, the journal's own publishing platform.

---

**Subject:** University of Rhode Island repository items attached to the source S2764761010
(Journal of Media Literacy Education)

Hello OpenAlex team,

The OpenAlex source **S2764761010**, *Journal of Media Literacy Education* (ISSN 2167-8715),
holds several thousand works that are not articles of that journal. They are items from other
collections of the University of Rhode Island's Digital Commons repository, where the journal
was once hosted: senior honors projects, theses, dissertations, engineering capstones,
faculty publications and more.

**What is wrong.**
- **Many more works than the journal published.** The journal began in 2009 and publishes a
  few dozen items a year, but the source has 9,237 works over all years.
- **The wrong source.** Works from at least 186 other collections of
  `digitalcommons.uri.edu` are attached to the journal source.

**What is right.**
- **These items belong to the repository's source,** **S4377196359** (Digital Commons - URI,
  University of Rhode Island), not to the journal's.
- **What stays with S2764761010:** the journal's own items, with a DOI under its prefix
  `10.23860`, or a landing page under `digitalcommons.uri.edu/jmle/`.

**Evidence.**
- **The sources:**
  - <https://api.openalex.org/sources/S2764761010>: the homepage is
    `http://digitalcommons.uri.edu/jmle/`, and `works_count` is 9,237.
  - <https://api.openalex.org/sources/S4377196359>: the repository's source.
- **Five examples** (work, the collection on its landing page, year):

  | Work | Landing page | Year |
  |---|---|---|
  | [W101428307](https://api.openalex.org/works/W101428307) | <https://digitalcommons.uri.edu/srhonorsprog/95> (senior honors projects) | 2008 |
  | [W2397706929](https://api.openalex.org/works/W2397706929) | <https://digitalcommons.uri.edu/theses/652> | 2003 |
  | [W100796279](https://api.openalex.org/works/W100796279) | <https://digitalcommons.uri.edu/dissertations/AAI1501411> | 2011 |
  | [W100006686](https://api.openalex.org/works/W100006686) | <https://digitalcommons.uri.edu/lib_cd_impct/63> | 2011 |
  | [W7110463664](https://api.openalex.org/works/W7110463664) | <https://digitalcommons.uri.edu/mechanical-engineering-capstones/92> | 2020 |

**Counts** (works dated 2000-01-01 to 2026-11-11, as of 2026-11-11):

| | Works |
|---|---|
| Attached to S2764761010 | 4,066 |
| The journal's own: dated 2009 or later, with a `10.23860` DOI (531) or on the `/jmle/` pages (26) | 557 |
| **Not the journal's** | **3,509** |
| … dated before 2009, when the journal did not exist | 587 |
| … dated 2009 or later, without a DOI and not on the `/jmle/` pages | 2,883 |
| … dated 2009 or later, with another publisher's DOI and not on the `/jmle/` pages | 39 |

Over all years, the source holds 4,613 works without a DOI, so the problem also reaches works
dated before 2000.

**API queries that reproduce the sets** (counts checked on 2026-11-11):
- **All works dated before 2009, every one of them a repository item: 587.**
  <https://api.openalex.org/works?filter=primary_location.source.id:S2764761010,from_publication_date:2000-01-01,to_publication_date:2008-12-31>
- **Works dated 2009 or later without a DOI: 2,907.** That is the 2,883 repository items
  plus 24 of the journal's own items on its `/jmle/` pages.
  <https://api.openalex.org/works?filter=primary_location.source.id:S2764761010,from_publication_date:2009-01-01,to_publication_date:2026-11-11,has_doi:false>
- **All years, without a DOI: 4,613.**
  <https://api.openalex.org/works?filter=primary_location.source.id:S2764761010,has_doi:false>

The 39 items carrying other publishers' DOIs cannot be selected by a filter. They are in the
attached CSV.

**The list.** The attached CSV has the 3,509 work ids. 3,506 have their repository OAI
identifier, such as `oai:digitalcommons.uri.edu:srhonorsprog-1097`, which should make them
easy to reassign.

Thank you for OpenAlex. We use it to build CommAtlas, a dataset of communication research,
and we are glad to help check a fix.

Obada Kraishan

---

**For CommAtlas.**
- **Our exclusions.** The 3,509 works are flagged in `data/exclusions.csv` under
  `jmle_before_2009` (587) and `jmle_not_journal_item` (2,922). Raw data is unchanged.
- **Regenerating the list.** `commatlas quality --write` regenerates it.
- **After a fix.** If OpenAlex fixes the source, a later harvest and `quality` run shrink the
  list on their own.
