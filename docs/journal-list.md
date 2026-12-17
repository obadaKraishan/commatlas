# The journal list

`data/journals.csv` decides which OpenAlex sources CommAtlas harvests. Each journal is one row,
with these columns:

| Column | Meaning |
|---|---|
| `name` | The journal's current title |
| `issn_l` | Its linking ISSN, as OpenAlex gives it |
| `issns` | Every ISSN, separated by `;` |
| `openalex_source_id` | The OpenAlex source, `S…` |
| `publisher` | The current publisher |
| `association` | The scholarly association it belongs to, if any |
| `origin` | Why the row is listed: `seed`, `aejmc_division`, `former_title`, `sjr` or `topic_share` |
| `sjr_edition`, `sjr_quartile`, `sjr_rank` | The journal's place in the SCImago Journal Rank (SJR) "Communication" category: the edition year, the quartile in that category and the rank in it, when it is there |
| `include` | `yes` (harvested), `pending` (waiting for the maintainer) or `no` |
| `tag_scope` | For an included journal, whether its works are tagged: `yes` or `no` (P15 D1). An out-of-scope journal is still harvested. Blank for the others |
| `tag_scope_reason` | Why a journal is out of the tagging scope |
| `harvest_by` | Blank: harvested by its ISSNs. `source_id`: harvested by its OpenAlex source id, for a source that lists no ISSN (P18) |
| `reason` | Why the row is there, and the evidence |

Only `include=yes` rows are harvested. `uv run commatlas journals validate` checks the file
without the network, and CI runs it on every push. The checks are:
- the column names
- the ISSN format and the ISO 3297 check digit
- the ISSN-L appears in `issns`
- duplicate ISSNs and source ids
- `include=yes` rows have an ISSN-L and a source id; a `harvest_by=source_id` row needs only
  the source id
- `harvest_by` is blank or `source_id`
- `origin` is one of the five values
- the quartile is Q1 to Q4 or blank
- the rank is a positive whole number, and the edition a year
- an `origin=sjr` row has an edition and a rank
- a `topic_share` row is never included
- every included row has `tag_scope` `yes` or `no`, no other row has one, and `no` needs a
  reason

**Status on 2026-11-11 (S3c): 627 journals, 491 included (405 in the tagging scope, 86 out of
it), 136 excluded, 0 pending.**
- **Out of the tagging scope, still harvested:** ION GNSS+ and Speech Communication (P15 D1),
  and the 84 journals the maintainer's low-share review took out (section 4).
- **Harvested by OpenAlex source id:** three included journals whose sources list no ISSN,
  *Reti Saperi Linguaggi*, *Comunicazione Politica* and *Visual Ethnography* (section 4).
  **All three stop in 2021 in OpenAlex**, which attaches no later work to them.
- **The low-share review is fully decided.** Its last row, *Visual Ethnography*, which joined
  the list once it was included, is `keep` (the maintainer, 2026-11-19; section 4).
- **The quartiles and ranks below are SCImago's.** They are here with SCImago's written
  permission (3 and 16 December 2026), for non-commercial use only, under CC BY-NC 4.0, with
  SCImago cited ([licenses.md](licenses.md#tracked-files-with-sjr-derived-values)). Releases of
  the dataset carry the Communication quartile in a table of its own, and never a rank.

| origin | yes | no | What it is |
|---|---|---|---|
| `seed` | 22 | 0 | Journals published by ICA, NCA and AEJMC (section 1) |
| `aejmc_division` | 13 | 3 | Journals of AEJMC divisions and interest groups (section 2) |
| `former_title` | 2 | 0 | Former titles of seed journals (section 2) |
| `sjr` | 454 | 14 | The SJR 2025 Communication category (section 3) |
| `topic_share` | 0 | 119 | S1 proposals from the dropped topic-share rule (section 5) |
| **Total** | **491** | **136** | |

The included journals by their SJR 2025 quartile in Communication:

| origin | Q1 | Q2 | Q3 | Q4 | not in SJR, or no quartile | Total |
|---|---|---|---|---|---|---|
| `seed` | 12 | 6 | 2 | 0 | 2 | 22 |
| `aejmc_division` | 3 | 4 | 2 | 2 | 2 | 13 |
| `former_title` | 0 | 0 | 0 | 0 | 2 | 2 |
| `sjr` | 110 | 114 | 120 | 105 | 5 | 454 |
| **All included** | **125** | **124** | **124** | **107** | **11** | **491** |
| In the tagging scope | 107 | 100 | 104 | 84 | 10 | 405 |

## The rule (decisions D1 to D3, prompt P12, 2026-11-11)
1. **D1, the seeds.** Keep all 22 ICA, NCA and AEJMC journals. They are defined by
   association membership, not topic share, so Text and Performance Quarterly stays.
2. **D2, the SJR category.** Add every journal in the SJR "Communication" subject category,
   all quartiles, from the latest edition, recording the edition. All of them are harvested.
   The tagging scope, for example Q1 and Q2 only, is decided at S4.
3. **D3, the pending rows.**
   - The 13 AEJMC division journals in OpenAlex: yes.
   - The 3 without an ISSN or OpenAlex source: no.
   - The 2 former titles: yes.
   - The 147 topic-share proposals: yes only if they are in the SJR category; the rest become
     no, "replaced by the SJR rule".

## 1. Seeds: the ICA, NCA and AEJMC journals
The seeds are the journals that the three US-based communication associations publish. The
lists were read on 2026-11-11:

- **ICA (7).** ICA's site (icahdq.org) refuses scripted requests (HTTP 403), so the list comes
  from the Journals section of the Wikipedia article on ICA. It is cross-checked against
  Crossref, which names Oxford University Press for all seven. The maintainer checks the list
  on icahdq.org in a browser (D7).
- **NCA (12).** From natcom.org/nca-journals ("NCA publishes 12 academic journals", with
  Routledge/Taylor & Francis).
- **AEJMC (3).** From aejmc.org/publications/aejmc-journals, which also gives the ISSNs.

Candidate ISSNs came from the association page or the Crossref journals API. Each was then
checked with **free OpenAlex single-record lookups** (`/sources/issn:<ISSN>`) by
`uv run commatlas journals verify --write`. A row passes when four things hold:

1. Every ISSN resolves to one and the same source.
2. That source's ISSN-L resolves back to it.
3. Its name matches the row's (normalized similarity at least 0.85).
4. Any ISSN-L or source id already in the row agrees with OpenAlex.

All 22 seeds pass. The lookups cost nothing (`X-RateLimit-Credits-Used: 0`). The command then
fills `issn_l`, `issns` and `openalex_source_id` from OpenAlex. 20 of the 22 are in the SJR
2025 Communication category. *Global Perspectives in Communication* and *Communication and
Race* are not; both are new journals.

| Association | Journal | OpenAlex | ISSN-L | SJR 2025 (quartile, rank) | Communication share since 2000 |
|---|---|---|---|---|---|
| ICA | Journal of Communication | S107737141 | 0021-9916 | Q1, 19 | 48% (796 of 1,663) |
| ICA | Human Communication Research | S195553305 | 0360-3989 | Q1, 24 | 24% (164 of 696) |
| ICA | Communication Theory | S103253184 | 1050-3293 | Q1, 6 | 47% (339 of 714) |
| ICA | Communication, Culture & Critique | S151949019 | 1753-9129 | Q1, 97 | 24% (186 of 777) |
| ICA | Journal of Computer-Mediated Communication | S30594836 | 1083-6101 | Q1, 8 | 24% (252 of 1,064) |
| ICA | Annals of the International Communication Association | S2764627845 | 2380-8977 | Q1, 25 | 45% (217 of 484) |
| ICA | Global Perspectives in Communication | S7407055778 | 2977-7496 | not in SJR | 48% (10 of 21) |
| NCA | Communication and Critical/Cultural Studies | S42986021 | 1479-1420 | Q2, 132 | 23% (163 of 717) |
| NCA | Communication and Democracy | S4210216945 | 2767-1127 | Q3, 280 | 41% (49 of 119) |
| NCA | Communication and Race | S4387997578 | 2834-6947 | not in SJR | 16% (7 of 45) |
| NCA | Communication Education | S68257882 | 0363-4523 | Q2, 147 | 19% (189 of 996) |
| NCA | Communication Monographs | S173776643 | 0363-7751 | Q1, 70 | 18% (125 of 707) |
| NCA | Communication Teacher | S126319040 | 1740-4622 | Q3, 291 | 43% (465 of 1,077) |
| NCA | Critical Studies in Media Communication | S4318504 | 1479-5809 | Q2, 203 | 27% (284 of 1,059) |
| NCA | Journal of Applied Communication Research | S18318442 | 0090-9882 | Q2, 158 | 24% (199 of 842) |
| NCA | Journal of International and Intercultural Communication | S67154361 | 1751-3057 | Q1, 57 | 25% (104 of 412) |
| NCA | Quarterly Journal of Speech | S196029703 | 0033-5630 | Q1, 87 | 71% (725 of 1,028) |
| NCA | Review of Communication | S99809581 | 1535-8593 | Q2, 191 | 49% (435 of 879) |
| NCA | Text and Performance Quarterly | S59699082 | 0734-0796 | Q2, 228 | 4% (32 of 878) |
| AEJMC | Journalism & Mass Communication Quarterly | S20010350 | 1077-6990 | Q1, 46 | 55% (1,547 of 2,819) |
| AEJMC | Journalism & Mass Communication Educator | S2764742061 | 0022-5517 | Q1, 48 | 63% (725 of 1,147) |
| AEJMC | Journalism & Communication Monographs | S172728280 | 1522-6379 | Q1, 121 | 60% (150 of 252) |

The "Communication share" is the share of a journal's works since 2000 whose OpenAlex primary
topic is in the Communication subfield (3315), out of works with any primary topic.

### What the verification found
- **OpenAlex's publisher is sometimes stale.** It lists HCR, Communication Theory and JCMC
  under Wiley, and the Annals under Taylor & Francis. Crossref, which reflects the current
  DOI owner, gives Oxford University Press for all four. So `publisher` uses Crossref's
  current publisher where Crossref matched the title exactly, and OpenAlex's otherwise.
- **Some ISSN-Ls are a predecessor's ISSN.** Text and Performance Quarterly has 0734-0796
  (from *Literature in Performance*), and JMC Educator has 0022-5517 (from *Journalism
  Educator*). These are valid ISSN-Ls, kept as OpenAlex gives them.
- **Renamed journals are handled two ways.**
  - Free Speech Yearbook and First Amendment Studies are a single OpenAlex source
    (S4210170864), while their successor, Communication and Democracy, is a separate source.
  - The advertising division's journal is in OpenAlex under its former title, *Journal of
    Advertising Education*.

## 2. AEJMC division journals and former titles (D3)
- **AEJMC divisions and interest groups.** The 16 journals come from
  aejmc.org/publications/aejmc-dig-journals.
  - 13 are in OpenAlex and are included. 11 of them are also in the SJR category; *Journal of
    Communication Technology* and *Journal of Public Relations Research* are not.
  - 3 have no ISSN that could be found and no OpenAlex source, so they are excluded: the
    Journal of Public Relations Education, the Community Journalism Journal, and Teaching
    Journalism and Mass Communication.
- **Former titles (2, included).** They keep a seed journal's run complete from 2000. Neither
  is in the SJR 2025 category, because neither still publishes.
  - First Amendment Studies, 2012 to 2022, with Free Speech Yearbook, its title to 2011. It is
    now Communication and Democracy.
  - Communication Yearbook, to 2016, which the Annals of the ICA succeeded.

## 3. The SJR 2025 Communication category (D2)
**The file.**
- **How it was downloaded.** By hand, on 2026-11-11, from scimagojr.com: Journal Rankings →
  Social Sciences → Communication → Journals → Download data. The site answers scripted
  requests with a Cloudflare challenge (HTTP 403).
- **Where it is.** `data/external/sjr_communication_2025.csv`, which is not committed.
  SHA-256: `e7259e6e553e554bea12cb64858e585fd1da4f8ce96946cf634345b36647fc26`.
- **What is in it.** 499 journals with ranks 1 to 499, all of type "journal", and 853
  distinct ISSNs. Every ISSN passes the check digit.
- **Quartiles.** The Communication quartiles are Q1 125, Q2 126, Q3 125, Q4 118, and 5
  journals without one. In this export, `SJR Quartile` is the quartile in the exported
  category: it agrees with "Communication (Qn)" in `Categories` for every journal, and for 198
  journals it is not their best quartile.
- **Discontinued titles.** Three titles are marked "(discontinued)":
  - *Profesional de la Información*
  - *Fonseca Journal of Communication*
  - *Evropsky Politicky a Pravni Diskurz*

  The mark is moved into the row's reason.

**The matching** (`uv run commatlas journals sjr`):
- **The lookups.** 879 free single-record lookups (853 ISSNs plus 26 ISSN-L checks), each
  logged in `data/usage_log.csv`: 0 credits, no retries.
- **482 matched:** every SJR ISSN that OpenAlex knows leads to one source, and its ISSN-L
  leads back to it.
  - In 6 of them, one of the two SJR ISSNs is not in OpenAlex.
  - In 67 the names differ (similarity under 0.85). All 67 were checked by hand, and each is
    a subtitle, a transliteration or a translation: "Voprosy Onomastiki" is "Вопросы
    ономастики", "Social Science Forum" is "Družboslovne razprave", and "SARE" is the
    *Southeast Asian Review of English*.
- **0 ambiguous.**
- **17 unmatched, excluded**: no SJR ISSN has an OpenAlex source. Three of them were later
  included by their OpenAlex source ids (section 4): *Reti Saperi Linguaggi*, which passed the
  identity check, and *Comunicazione Politica* and *Visual Ethnography*, by the maintainer's
  decision.

| SJR rank | Quartile | Journal | ISSN |
|---|---|---|---|
| 161 | Q2 | Documentation, Information and Knowledge | 1003-2797 |
| 179 | Q2 | ZTE Communications | 1673-5188 |
| 272 | Q3 | American Communication Journal | 1532-5865 |
| 389 | Q4 | International Conference on eDemocracy and eGovernment, ICED | 2573-1998; 2573-2005 |
| 401 | Q4 | Comunicazione Politica | 1972-5094; 1594-6061 |
| 411 | Q4 | Reti Saperi Linguaggi | 2279-7777; 1826-8889 |
| 419 | Q4 | Kodikas/Code | 0171-0834 |
| 427 | Q4 | International Journal of Marketing Semiotics and Discourse Studies | 2195-2280 |
| 445 | Q4 | International Conference on Social Networks Analysis, Management and Security | 2831-7351; 2831-7343 |
| 447 | Q4 | Literary Journalism Studies | 1944-897X; 1944-8988 |
| 461 | Q4 | Digital Icons | 2043-7633 |
| 464 | Q4 | Digital TV Europe | 2040-266X |
| 472 | Q4 | Mass Communication Research (Taiwan) | 1016-1007 |
| 474 | Q4 | Comunicazioni Sociali | 0392-8667; 1827-7969 |
| 481 | Q4 | Visual History | 2532-3504; 2421-5627 |
| 492 | Q4 | Publishing and Printing | 1007-1938 |
| 494 | Q4 | Visual Ethnography | 2499-9288; 2281-1605 |

**The merge:**
- 20 seeds and 11 division journals got their SJR fields.
- 27 S1 proposals were in the category and became `origin=sjr`, included, with their S1
  evidence kept in the reason.
- 424 journals are new rows, all included.
- The 17 unmatched journals are excluded rows.
- No two SJR entries share a source.

**What the category contains.** It follows Scopus's classification, so it holds more than
communication research in the narrow sense:
- translation and terminology (*Target*, *Babel*, *Terminology*)
- linguistics and onomastics
- film and television studies
- speech and hearing (*Communication Sciences and Disorders*)
- one conference series on satellite navigation, the ION GNSS+ proceedings (rank 224)

D2 harvests them all. Whether to tag all of them is the S4 scope decision.

## 4. S3: tagging scope, title searches, data quality (P15)
**Tagging scope (D1).** Two included journals are out of the tagging scope. Both stay
harvested.
- **ION GNSS+:** the proceedings of a satellite-navigation meeting; 6,107 works.
- **Speech Communication:** speech science and speech technology; 2,501 works.

**The low-share review (P18; decided and applied on 2026-11-11).**
`results/low_share_review.csv` lists every in-scope journal with under 1% of its works in
OpenAlex's Communication subfield (`commatlas quality --write --below 0.01`; `--top N` lists
the N lowest instead), and every journal with a typed decision. It listed 124 journals for the
review. It now has 125 rows: the 84 taken out of the scope and 41 kept, *Visual Ethnography*
among them.
- **Columns:**
  - the share, and the journal's works, articles and reviews, and years
  - its top three subfields, and the OpenAlex field of the first
  - its SJR categories and areas, and its publisher
  - its works in the gold-set population and in each drawn sample (`in_gold_v0`,
    `in_gold_v1` …)
  - `decision` and `note`
- **Ordering:** by the field of the top subfield, then by size.
- **What it held:** Scopus files some non-communication titles under Communication, for
  example *Learned Publishing*, *Digital Communications and Networks* and the *Journal of
  Visualized Surgery*.
- **The decisions.** The maintainer decided all 124: 40 `keep`, 84 `out_of_scope`, and none
  `exclude`. The notes give the planner's suggestions as the maintainer confirmed them. The one
  change is *Dialogue and Discourse*, which the maintainer keeps where the planner suggested
  out_of_scope; its note says so.
- **Applied** with `commatlas journals apply-review --write`. The 84 got `tag_scope=no`, with
  the reason "maintainer review 2026-11-11". They stay included and harvested, but their works
  are neither tagged nor in the gold-set population.
- **The decisions stay on record.** A later `quality --write` keeps every journal with a typed
  decision on the list, whatever its share or scope is now.
- **A later row: *Visual Ethnography*.** It joined the list once it was included on the
  maintainer's decision (below). None of its 126 topic-classified works is in the
  Communication subfield. Its top subfields are Sociology and Political Science, Visual Arts
  and Performing Arts, and Urban Studies.
  - **The decision:** `keep` (the maintainer, 2026-11-19). The journal works on visual
    research methods, close to visual communication. It was already in the tagging scope, so
    no data changed.
  - **The samples:** it has 85 works in the gold-set population, and none of them is in the
    v1 samples.

**The discontinued journals (D3).** The 3 titles SJR marks "(discontinued)" stay included.

**Title searches for the 17 unmatched journals (D4).** One OpenAlex source search per journal
was run, 170 credits in all, on 2026-11-11. A match needed the name, an ISSN and the publisher
to agree, and **none did**, so all 17 stay excluded.
- **Same-name candidates without ISSNs.** Five candidates have the exact name but are OpenAlex
  sources with no ISSN, so the ISSN check cannot pass. Taking any of them would need a harvest
  by source id, which is for the maintainer to decide:
  - *ZTE Communications*, a telecom engineering journal
  - *Comunicazione Politica*
  - *Reti, saperi, linguaggi*, whose publisher agrees
  - the SNAMS conference, which is computer science
  - *Visual Ethnography*
- **The evidence:** `results/title_search_unmatched.csv`.

**The ISSN-less candidates (P18).** The maintainer said no to ZTE Communications and SNAMS,
and yes to the other three if an identity check passes. Both answers are recorded in the
`decision` column of `results/title_search_unmatched.csv`.
- **The check.** `uv run commatlas journals identify` ran on 2026-11-11, at a cost of 7
  credits. For each source it made a free source lookup, then listed the source's works,
  keeping only their id, DOI, year and primary location.
- **The gate.** A source passes when three things hold:
  - at least 80% of its works share one DOI prefix
  - some of its works fall in the years SJR covers
  - its OpenAlex publisher agrees with SJR's; a missing publisher never agrees
- **The identity table:** `results/source_identity.csv`.

| Journal | Source | Works (years) | Top DOI prefix | Publisher, OpenAlex / SJR | Result |
|---|---|---|---|---|---|
| Reti Saperi Linguaggi | S4306525948 | 92 (2014 to 2021) | 10.12832, 100% | Il Mulino / Societa Editrice Il Mulino | **passes; included and harvested** |
| Comunicazione Politica | S4306506775 | 304 (1994 to 2021) | 10.3270, 78%; 22% no DOI | none / Societa Editrice Il Mulino | fails: prefix under 80%, no publisher. **Included by the maintainer's decision** |
| Visual Ethnography | S4306534401 | 138 (2013 to 2021) | 10.12835, 52%; 48% no DOI | none / Altrimedia Edizioni | fails: prefix under 80%, no publisher. **Included by the maintainer's decision** |

- **Reti Saperi Linguaggi.** It is included with `harvest_by=source_id` and was harvested by
  `uv run commatlas harvest --source-id S4306525948` (92 works, 1 credit).
- **The two that fail are included by the maintainer's decision** (2026-11-11), on the
  identity evidence. The gate stays as it is for any future source.
  - **The command.** `uv run commatlas journals include-source S4306506775 S4306534401
    --decided-on 2026-11-11 --write` included both with `harvest_by=source_id`. It makes no
    network call: it reads the identity table and the `decision=yes` rows of the title-search
    file, whose notes record the decision.
  - **A merged row.** Comunicazione Politica's source was also an S1 topic-share proposal on a
    row of its own (51% Communication share). That row is merged into its SJR row, with its
    evidence, so the list has 627 rows.
  - **Comunicazione Politica.** The source's homepage is `digital.casalini.it/19725094`,
    which carries SJR's ISSN. 71% of its landing pages are on rivisteweb.it and 18% on
    francoangeli.it.
  - **Visual Ethnography.** 93.5% of its landing pages are on vejournal.org. Every work with
    a DOI has the one prefix; the rest have no DOI.
  - **Harvested** on 2026-11-12 (UTC), in 6 credits, with `uv run commatlas harvest
    --source-id S4306506775 --source-id S4306534401 --from-date 2000-01-01 --to-date
    2026-11-11`. Both harvests are complete:
    - Comunicazione Politica: 303 works (the source's one work from before 2000 is outside
      the range)
    - Visual Ethnography: 138 works
- **All three sources stop in 2021.** OpenAlex attaches no later work to them, so a journal
  harvested this way has no works after 2021 unless OpenAlex adds them.

**The data-quality pass (D2).** `commatlas quality` checks every included journal.
- **JMLE.** The Journal of Media Literacy Education's source holds 4,066 works.
  - 3,509 of them are flagged in `data/exclusions.csv`: 587 dated before 2009, and 2,922 with
    neither JMLE's DOI prefix 10.23860 nor a page on the journal's own site. These are other
    items of the University of Rhode Island's DigitalCommons repository, in 186 collections
    (honors projects, dissertations…). The other 557 are kept.
  - A report for OpenAlex is in [openalex-report.md](openalex-report.md). The maintainer sent
    it on 2026-11-25, and OpenAlex answered on 2026-11-27 that the records reported are fixed.
    `data/exclusions.csv` stays as it is: the excluded works stay in the release, flagged, and
    the yearly full re-pull catches the older works.
- **The review signals.** `results/quality_review.csv` gives four signals per journal, for
  review only:
  - works before the SJR coverage start that lack the journal's main DOI prefix (46 journals)
  - a DOI-prefix mix, with the main prefix under 80% (57)
  - yearly volume outliers, above 3 × the median and 50 above it (43)
  - DOI-less copies on repository hosts (3)
- **Why the signals do not exclude.** SJR coverage often starts years after a journal's
  founding. Across 265 journals, 50,713 works predate their Scopus coverage, and nearly all are
  genuine: *Rhetoric & Public Affairs*, for example, has 700 such works, and all but one carry
  its own DOI prefix. A publisher change also produces a prefix mix. JMLE is the only clear
  misattribution found.
- **How exclusions are applied.** All exclusions go through `data/exclusions.csv`, and
  `normalize` flags the matching works.

## 5. The dropped topic-share rule (D2) and its evidence
In S1 a journal was proposed when it had at least 200 works since 2000 and more than 50% of
its topic-classified works were in OpenAlex's Communication subfield (3315). It is dropped
for two reasons.

**It misses the field's core journals.**
- Only 4 of the 22 seeds pass it.
- Of the 482 SJR journals matched to OpenAlex, only **36** pass it.
- **330** were not even in the S1 pool, which held only sources with at least 101
  Communication-subfield works since 2000, because OpenAlex files most of their work under
  other subfields.

| SJR 2025 journals (matched) | Count |
|---|---|
| In the S1 pool, share above 50% (pass) | 36 |
| In the pool, 40 to 50% | 44 |
| In the pool, 30 to 40% | 31 |
| In the pool, 20 to 30% | 29 |
| In the pool, under 20% | 12 |
| Not in the pool | 330 |
| **Total** | **482** |

By quartile, the rule would pass 17 of 125 Q1 journals, 11 of 124 Q2, 5 of 124 Q3 and 3 of
104 Q4.

Some core journals, measured in the S1 pool:

| Journal | Share since 2000 | Under the topic-share rule |
|---|---|---|
| New Media & Society | 35% | fails |
| Communication Research | 34% | fails |
| Health Communication | 20% | fails |
| Media, Culture & Society | 42% | fails |
| Information, Communication & Society | 30% | fails |
| Journal of Communication | 48% | fails |
| Political Communication | 54% | passes |
| Mass Communication and Society | 53% | passes (already listed in S1 as an AEJMC division journal) |
| Public Opinion Quarterly, Journal of Advertising, Communication Methods and Measures | not in the pool | never checked |

**It admits journals that are not communication journals, and many trade titles.**
- Of its 147 proposals, only 27 are in the SJR category.
- The other 120 are excluded, with the reason "replaced by the SJR rule". 77 of those 120
  had no ISSN in OpenAlex. Most are Chinese, Japanese and Korean trade and practitioner
  titles, along with intercultural-education journals such as the *Journal of International
  Students*.
- Their evidence stays in each row's reason and in
  `data/evidence/topic_share_candidates_2026-11-11.csv`.
- `data/evidence/topic_share_pool_2026-11-11.csv` holds the 709 sources that were checked.

## 6. Reproducing the list
```bash
uv run commatlas journals verify --write --report verify.csv     # free lookups (S1)
uv run commatlas journals sjr --csv data/external/sjr_communication_2025.csv \
  --report sjr_match.csv --write                                  # free lookups (S2)
uv run commatlas journals search-unmatched --report search.csv   # title searches (S3)
uv run commatlas journals identify --report results/source_identity.csv --write   # P18
uv run commatlas journals include-source S4306506775 S4306534401 \
  --decided-on 2026-11-11 --write                     # the maintainer's decision (S3c)
uv run commatlas harvest --source-id S4306525948 --source-id S4306506775 \
  --source-id S4306534401 --from-date 2000-01-01 --to-date 2026-11-11
uv run commatlas journals validate
uv run commatlas quality --write --below 0.01   # exclusions and review lists (normalized table)
uv run commatlas journals apply-review --write  # the maintainer's low-share decisions (S3c)
```
- **What is logged.** Every call is logged in `data/usage_log.csv`.
- **What a re-run changes.** `journals sjr` is idempotent: a second run changes nothing.
- **Drift.** OpenAlex changes daily, and SJR publishes a new edition each year, so a later
  run can differ.

**A note on group-by paging (checked live on 2026-11-11).**
- Without a cursor, a group-by returns only the top `per_page` groups by count.
- With `cursor=*`, it returns every group, in key order, not by count.

A complete list therefore needs the full cursor walk; it cannot stop early by count.
