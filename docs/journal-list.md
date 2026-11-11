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
| `include` | `yes` (harvested), `pending` (waiting for the maintainer) or `no` |
| `reason` | Why the row is there, and the evidence for a proposal |

Only `include=yes` rows are harvested. The maintainer moves a `pending` row to `yes` or `no`;
nothing else changes `include`. `uv run commatlas journals validate` checks the file without
the network: the column names, the ISSN format and ISO 3297 check digit, that the ISSN-L
appears in `issns`, duplicates, and that `include=yes` rows have a source id.

Status on 2026-11-11: **187 journals**. 22 are seeds (`yes`) and 165 are `pending`: 147
OpenAlex proposals, 16 AEJMC division and interest-group journals, and 2 former titles of
seed journals.

## 1. Seeds: the ICA, NCA and AEJMC journals
The seeds are the journals that the three US-based communication associations publish. The
lists were read on 2026-11-11:

- **ICA (7).** ICA's site (icahdq.org) refuses scripted requests (HTTP 403), so the list comes
  from the Journals section of the Wikipedia article on ICA. It is cross-checked against
  Crossref, which names Oxford University Press for all seven.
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
fills `issn_l`, `issns` and `openalex_source_id` from OpenAlex.

| Association | Journal | OpenAlex | ISSN-L | Communication share since 2000 |
|---|---|---|---|---|
| ICA | Journal of Communication | S107737141 | 0021-9916 | 48% (796 of 1,663) |
| ICA | Human Communication Research | S195553305 | 0360-3989 | 24% (164 of 696) |
| ICA | Communication Theory | S103253184 | 1050-3293 | 47% (339 of 714) |
| ICA | Communication, Culture & Critique | S151949019 | 1753-9129 | 24% (186 of 777) |
| ICA | Journal of Computer-Mediated Communication | S30594836 | 1083-6101 | 24% (252 of 1,064) |
| ICA | Annals of the International Communication Association | S2764627845 | 2380-8977 | 45% (217 of 484) |
| ICA | Global Perspectives in Communication | S7407055778 | 2977-7496 | 48% (10 of 21) |
| NCA | Communication and Critical/Cultural Studies | S42986021 | 1479-1420 | 23% (163 of 717) |
| NCA | Communication and Democracy | S4210216945 | 2767-1127 | 41% (49 of 119) |
| NCA | Communication and Race | S4387997578 | 2834-6947 | 16% (7 of 45) |
| NCA | Communication Education | S68257882 | 0363-4523 | 19% (189 of 996) |
| NCA | Communication Monographs | S173776643 | 0363-7751 | 18% (125 of 707) |
| NCA | Communication Teacher | S126319040 | 1740-4622 | 43% (465 of 1,077) |
| NCA | Critical Studies in Media Communication | S4318504 | 1479-5809 | 27% (284 of 1,059) |
| NCA | Journal of Applied Communication Research | S18318442 | 0090-9882 | 24% (199 of 842) |
| NCA | Journal of International and Intercultural Communication | S67154361 | 1751-3057 | 25% (104 of 412) |
| NCA | Quarterly Journal of Speech | S196029703 | 0033-5630 | 71% (725 of 1,028) |
| NCA | Review of Communication | S99809581 | 1535-8593 | 49% (435 of 879) |
| NCA | Text and Performance Quarterly | S59699082 | 0734-0796 | 4% (32 of 878) |
| AEJMC | Journalism & Mass Communication Quarterly | S20010350 | 1077-6990 | 55% (1,547 of 2,819) |
| AEJMC | Journalism & Mass Communication Educator | S2764742061 | 0022-5517 | 63% (725 of 1,147) |
| AEJMC | Journalism & Communication Monographs | S172728280 | 1522-6379 | 60% (150 of 252) |

The "Communication share" is the share of a journal's works since 2000 that have a primary
topic in OpenAlex's Communication subfield (3315). The denominator is works with any primary
topic. Section 3 explains why this matters.

### What the verification found
- **OpenAlex's publisher is sometimes stale.** It lists HCR, Communication Theory and JCMC
  under Wiley, and the Annals under Taylor & Francis. Crossref, which reflects the current
  DOI owner, gives Oxford University Press for all four, so `publisher` uses Crossref's
  current publisher where Crossref matched the title exactly. Otherwise it uses OpenAlex's.
- **Some ISSN-Ls are a predecessor's ISSN.** Text and Performance Quarterly has 0734-0796
  (from *Literature in Performance*), and JMC Educator has 0022-5517 (from *Journalism
  Educator*). These are valid ISSN-Ls, kept as OpenAlex gives them.
- **Renamed journals are handled two ways.**
  - Free Speech Yearbook and First Amendment Studies are a single OpenAlex source (S4210170864),
    while Communication and Democracy, their successor, is a separate source.
  - The advertising division's journal is in OpenAlex under its former title, *Journal of
    Advertising Education*.

## 2. Pending association rows
- **AEJMC divisions and interest groups (16)**, from aejmc.org/publications/aejmc-dig-journals.
  These journals belong to AEJMC units but are not published by AEJMC, so they wait for a
  decision.
  - 13 are verified in OpenAlex.
  - 3 are not in OpenAlex and have no ISSN that could be found: the Journal of Public
    Relations Education, the Community Journalism Journal, and Teaching Journalism and Mass
    Communication. A source search was tried on 2026-11-11.
- **Former titles (2).** These keep a seed journal's run complete from 2000:
  - First Amendment Studies, 2012 to 2022, which includes Free Speech Yearbook, the title to
    2011. It is now Communication and Democracy.
  - Communication Yearbook, to 2016, which was succeeded by the Annals of the ICA.

## 3. OpenAlex proposals (`include=pending`)
**Rule (P10):** propose an OpenAlex source when its works are mostly in the Communication
subfield and it has at least 200 works since 2000. Implemented by
`uv run commatlas journals propose`:

1. **Communication works per source.** Works published from 2000-01-01 to 2026-11-11 whose
   **primary topic** is in subfield 3315 "Communication" (Social Sciences), from sources of
   type `journal`, grouped by `primary_location.source.id`. This needs cursor paging over
   **50,037** sources.
2. **Two totals per candidate.** For each source with at least 101 Communication works (fewer
   could never pass both thresholds), there are two batched group-bys of 100 sources each:
   all works since 2000, and works with any primary topic (domains 1 to 4).
3. **The test.** A source is proposed when it has **at least 200 works since 2000** and **more
   than 50%** of its topic-classified works are in Communication. Seeds and rows already listed
   are left out.
4. **Metadata.** Names, ISSNs, publisher, country and DOAJ status come from a batched
   `/sources` list call.
5. **Tiers.** "strong" means a share of at least 75%; "majority" means more than 50% and less
   than 75%.

**Result:**
- 709 sources were checked, and 157 passed. 10 of those were already listed: 4 seeds (QJS,
  JMCQ, JMCE, JCM) and 6 AEJMC division journals.
- **147 proposals**: 46 strong and 101 majority.
- **77 have no ISSN in OpenAlex.** They are mostly Chinese, Japanese and Korean trade and
  practitioner titles such as 新闻战线 and 中国记者. An ISSN harvest cannot fetch them; the
  `reason` says so.
- **1 OpenAlex ISSN fails the check digit.** The International Journal of Press/Politics has
  ISSN-L 1040-1620 in OpenAlex (its real ISSNs are 1940-1612 and 1940-1620). The bad value is
  left out, and the row asks for the ISSN-L to be set by hand.
- The step cost 536 credits ($0.054). Almost all of it is the cursor walk over 50,037 groups.

The 30 largest proposals that have an ISSN, by Communication works since 2000:

| Journal | OpenAlex | Communication works | Share | Works since 2000 | Tier |
|---|---|---|---|---|---|
| British Journalism Review | S103714085 | 2,173 | 91% | 2,411 | strong |
| Journalism | S111964278 | 2,142 | 81% | 2,688 | strong |
| Journalism Studies | S119437531 | 1,819 | 83% | 2,290 | strong |
| Public Relations Review | S193575162 | 1,816 | 78% | 2,561 | strong |
| Journalism Practice | S194402510 | 1,579 | 86% | 1,878 | strong |
| Publizistik | S179039853 | 1,306 | 61% | 2,428 | majority |
| Journal of International Communication | S2764993082 | 989 | 57% | 1,783 | majority |
| Digital Journalism | S2764497610 | 954 | 80% | 1,200 | strong |
| Rhetoric and Public Affairs | S2764771562 | 940 | 64% | 1,506 | majority |
| Medien & Kommunikationswissenschaft | S4210201457 | 890 | 59% | 1,992 | majority |
| Estudios sobre el Mensaje Periodístico | S989758024 | 839 | 53% | 1,586 | majority |
| Journal of International Students | S4210198367 | 807 | 62% | 1,362 | majority |
| Rhetoric Society Quarterly | S149994590 | 765 | 77% | 1,060 | strong |
| Political Communication | S27211427 | 689 | 54% | 1,318 | majority |
| Rhetoric Review | S184215881 | 643 | 73% | 901 | majority |
| Brazilian Journalism Research | S4210179985 | 608 | 78% | 795 | strong |
| 国际新闻界 | S4306546033 | 576 | 57% | 1,008 | majority |
| Pacific Journalism Review – Te Koakoa | S164037493 | 543 | 57% | 956 | majority |
| Estudos em Jornalismo e Mídia | S4210193993 | 522 | 71% | 740 | majority |
| Studia Medioznawcze | S4210208998 | 521 | 50% | 1,097 | majority |
| Comunicação & Sociedade | S2738919870 | 515 | 53% | 1,009 | majority |
| The International Journal of Press/Politics | S161861253 | 500 | 60% | 857 | majority |
| MedienJournal | S4210232216 | 491 | 53% | 1,168 | majority |
| Norsk medietidsskrift | S4210168631 | 490 | 54% | 929 | majority |
| Media & viestintä | S4210183123 | 489 | 51% | 1,006 | majority |
| Anais de Resumos Expandidos do Seminário Internacional de Pesquisas em Midiatização e Processos Sociais | S4306501715 | 483 | 52% | 935 | majority |
| Journal of Communication Management | S10496491 | 470 | 58% | 825 | majority |
| International Communication Gazette | S39920973 | 469 | 58% | 819 | majority |
| Explorations in Media Ecology | S2765033224 | 454 | 59% | 792 | majority |
| Frontiers: The Interdisciplinary Journal of Study Abroad | S2764537278 | 453 | 73% | 675 | majority |

### Caveats for the decision
- **The 50% rule is strict for this field.** OpenAlex assigns one primary topic per work, and
  much communication research lands in neighbouring subfields such as social psychology,
  political science, health, education and linguistics. Only **4 of the 22 seeds** pass the
  rule. The Journal of Communication is at 48%, Communication Monographs at 18%, and Text and
  Performance Quarterly at 4%. The rule therefore favours journalism, rhetoric and public
  relations titles. It misses general communication journals: *New Media & Society* is at
  35%, *Communication Research* 34%, *Journal of Broadcasting & Electronic Media* 47%, and
  *Health Communication* 20%.
- **It also admits some journals that are not communication journals.** Their works sit in
  intercultural-communication topics: *Journal of International Students*, *Frontiers: The
  Interdisciplinary Journal of Study Abroad*, and a conference-abstracts series. The list is
  for reading, not for accepting wholesale.
- **Other thresholds** (the same pool, at least 200 works since 2000):

  | Rule | Passing | Seeds among them | AEJMC division and former titles | New |
  |---|---|---|---|---|
  | more than 50% (P10) | 157 | 4 | 6 | 147 |
  | at least 40% | 264 | 9 | 7 | 248 |
  | at least 30% | 380 | 9 | 7 | 364 |
  | at least 25% | 429 | 11 | 8 | 410 |
  | at least 20% | 478 | 16 | 8 | 454 |

  Below 50%, these counts are lower bounds. The pool holds only sources with at least 101
  Communication works, so smaller journals at lower shares were not checked.

## 4. Reproducing the list
```bash
uv run commatlas journals verify --write --report verify.csv     # free lookups
uv run commatlas journals propose --evidence candidates.csv --pool pool.csv --write
uv run commatlas journals propose --from-evidence candidates.csv --write   # no API calls
uv run commatlas journals validate
```
Every call is logged in `data/usage_log.csv`. OpenAlex changes daily, so a re-run months
later will give slightly different counts.

**A note on group-by paging (checked live on 2026-11-11).**
- Without a cursor, a group-by returns only the top `per_page` groups by count.
- With `cursor=*`, it returns every group, in key order, not by count.

A complete list therefore needs the full cursor walk; it cannot stop early by count.
