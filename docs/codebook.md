# The CommAtlas codebook (1.0)

**Status:** version 1.0, of 2026-11-19, final on 2026-11-21: the codebook for the gold set.
- **How it was written.** Versions 0 to 0.2 were drafted on 2026-11-11 with Claude Code (Claude
  Opus 5.5). The maintainer then read it by coding the pilot with it.
- **What 1.0 adds.** Its new rules are the two pilot coders' own decisions, in their words, and
  one rule that the maintainer extended from theirs to a method flag.
- **Provenance:** `llm_drafted_human_edited`.

**Version 1.0** (2026-11-19, after the pilot) adds nine decision rules. They come from the
coders' column "what the codebook should say" in the pilot's discussion workbook, one rule per
row, tidied only for grammar and for the codebook's terms.
- **Where they are:** the methods topic and the secondary topics (three rules), `empirical`
  (one), `primary_method` (four, on `other`, `secondary_archival`, `theoretical` and
  `mixed_methods`) and `method_other` (one). They are listed with the topics and the methods
  below.
- **What did not change:** no code, category or code list, and no earlier text was reworded.

**Two sentences on 2026-11-21,** before any gold sheet was made:
- **`method_secondary_archival`** gets a rule of its own, after the rule every flag has: "Mark
  method_secondary_archival present only for empirical analysis of existing datasets or of
  historical or archival records. An established approach not listed here, such as doctrinal
  legal analysis, is method_other." It is the maintainer's decision of 2026-11-19, which
  extends the coders' rule on `secondary_archival` to the flag. On the pilot work that raised
  the rule, both coders had ticked the flag under version 0.2, before this sentence existed.
- **`unit_of_analysis`** now says "articles and reviews with an English abstract" where it said
  "articles and reviews in English with an abstract". Since the language check, the abstract is
  what must be in English; the article itself may be in another language.
- **The version stays 1.0,** with a new content hash: the final 1.0 hash is
  `sha256:3741e213cb94bebaced3a1645ce1cd10626b82058862e31282195b6e08616d8a`. No sheet was made
  and nothing was coded under the first 1.0 hash,
  `sha256:e3b6f6c0b41b4d612f9b05267d38fc5a6146e8ed1c11c8f61a856e8c278181de`. Nothing else
  changed.

**Earlier versions,** all of 2026-11-11, before any coding:
- **v0.1** changes only ICA's unit names. They follow ICA's 34 units for ICA 2027, and Science
  Communication is mapped to `environment_science`. No code, category or decision rule changed.
- **v0.2** changes codes and rules:
  - **`not_communication`** is a new code for the main topic, for a work that is not
    communication research at all. `other` now means only communication research that fits no
    category. A `not_communication` work has `none` for both secondary topics.
  - **Two method flags are dropped,** `method_mixed_methods` and `method_theoretical`:
    `primary_method` and `empirical` already record them. `primary_method` is `theoretical` if
    and only if the work is `not_empirical`, and `mixed_methods` only when at least two flags
    are present and the work integrates their results.
  - **`media_effects`** is now "Media and message effects, and communication psychology". It
    takes persuasion and message effects outside a listed domain; persuasion studied as
    rhetoric stays in `rhetoric`.
  - **Misinformation** gets a decision rule (see the topics below).

| | |
|---|---|
| File | [`codebooks/commatlas_v0.yaml`](../codebooks/commatlas_v0.yaml), in reliacode's codebook format |
| Validated with | reliacode at commit `5fc23ba` (`uv run commatlas codebook`) |
| Content hash | `sha256:3741e213cb94bebaced3a1645ce1cd10626b82058862e31282195b6e08616d8a` (1.0, final on 2026-11-21; the first 1.0 hash, of 2026-11-19, under which nothing was coded, was `sha256:e3b6f6c0…278181de`; v0.2 was `sha256:974d23ab109dc5771820afff6f7c1ebb495d32fd69fca1c72b58d6075c1a3304`, v0.1 `sha256:998f1f6e…52e6654`, v0 `sha256:705c14f3…f52be`) |
| File name | `commatlas_v0.yaml` is kept: the loader and the docs use the path, and the version and the hash, not the name, identify the codebook. Version 0.2 is in the git history |
| Variables | 16: the main topic, two secondary topics, empirical or not, the main method, and 11 method flags |

The hash identifies what the codebook says, whatever the YAML layout (reliacode's hash recipe,
version 1). Any change to a definition, rule, example, code or the order of variables and
categories changes it. A test checks that this page records the current hash, and the coding
sheets carry it in a column.

## Unit and scope
- **The unit:** one work's **title and abstract**, as OpenAlex gives them. Coders read
  nothing else: not the full text, not the journal, and not the authors.
- **The works coded in v1:**
  - articles and reviews
  - with an English abstract, by the language check below (works without an abstract get no
    v1 tags)
  - in an included journal with `tag_scope=yes`
  - not excluded in `data/exclusions.csv`
- **How many.**
  - **By the declared language:** 184,339 works, counted on 2026-11-12 (UTC) with the
    maintainer's low-share review applied. The v1 samples were drawn from them.
  - **With the language check:** 189,516, counted on 2026-11-19 from the check's results and
    confirmed on 2026-11-21, when `normalize` wrote the checked languages into the works
    table. Sample v2 is drawn from them.
- **An English abstract is enough.** A work whose title is not in English is coded from its
  English abstract. This is a rule about the coding unit; it changes no definition.
- **A work that cannot be coded** keeps every code at its start and gets a reason in the
  sheet's `cannot_code` column: `not_english` (the abstract is not in English),
  `no_usable_abstract`, or `other` (with a note). The mark is a sheet column, not a codebook
  variable.
- **The tags describe works, never people.** Nothing about an author is recorded or inferred.

### The language check
OpenAlex's declared language is sometimes wrong, so "in English" is checked on the abstract,
by two methods that must agree (`commatlas language`, in `src/commatlas/language.py`).

| | |
|---|---|
| Method A | The share of the abstract's words that are common English function words: English at 0.15 or more, not English at 0.05 or less |
| Method B | py3langid 0.4.0 (the optional extra `language`): English when it gives English a probability of 0.90 or more, not English at 0.10 or less |
| Sure | Both methods agree, on an abstract of at least 20 words that does not carry two languages |
| Unsure | Fewer than 20 words; a mixed abstract (in blocks of 40 words, both methods find one block English and another not); or the methods disagree |
| Effect | A sure result that crosses the English line changes the work's `tag_language`: a declared-English work found not English leaves the population, and a work declared in another language, or none, found English joins it. An unsure work keeps its declared language. No work leaves the dataset |
| Naming | A work found not English gets py3langid's label only for a language that OpenAlex declares for at least 100 of the works the check reads; otherwise its `tag_language` is `und` (undetermined). The rule (2026-11-21) changes no verdict |

- **The thresholds** were fixed on 2026-11-19 on invented sentences and on the hand-checked
  sample of 50, before the batch ran. On the 43 hand-checked works with an abstract, Method
  A's share is 0.193 to 0.353 for the English abstracts and 0.000 to 0.011 for the others, and
  py3langid gives English 1.000 or 0.000. The check is sure on 40 of them and unsure on 3.
- **Why a language is named only when the corpus holds it.** py3langid has no model for some
  languages and then names another one. The maintainer's look at 40 changed works found all 40
  right on English against not English, and one language name wrong. Of the 810 works that
  leave, 487 keep a name and 323 are `und`; `commatlas language names --write` applies the
  rule to the batch's results without running the check again.
- **Where it is stored.** The works whose language changes are listed in
  `data/language_changes.csv` (ids and codes), and `normalize` reads them into the
  `tag_language` and `language_source` columns. The file also keeps py3langid's label, as
  `library_language`: a guess. `data/exclusions.csv` is not used for this: every exclusion
  takes a work out of the dataset, and a language change must also be able to bring a work
  into the population.
- **The counts** are in `results/language_check.json` and `results/language_names.json`; the
  per-work results, without text, are in `data/interim/language_results.parquet` (their
  `tag_language` is the batch's, from before the naming rule).

## Procedure
**No gold coding happens before step 5.** The gold set comes from the final population, and
the pilot revises the codebook first.

1. **Settle the scope.** The maintainer's decisions in `results/low_share_review.csv` are
   applied with `commatlas journals apply-review --write`. Any newly included journal is
   harvested, and `check --deep`, `normalize` and `quality --write` are run again.
   - **Done** on 2026-11-11, with the last harvest on 2026-11-12 (UTC): 405 journals are in
     the tagging scope.
2. **Draw the v1 samples.** `commatlas sample-gold --version v1 --force` draws the 300 gold
   works and a 30-work pilot from the population, with seed 20261111 and the same allocation
   rules as v0.
   - **Done** on 2026-11-12 (UTC): 184,339 works in 15 cells. Each cell gets at least 10 gold
     works and 2 pilot works.
   - **What it writes:** `data/gold/samples_v1.csv` (ids, cells and weights), and the blank
     sheets `pilot_v1.csv` and `gold_v1.csv` in `data/interim/coding/`.
   - **v0.** `data/gold/samples_v0.csv` stays as the record of the first draw. Its sheets were
     never coded, and they go to `data/interim/coding/obsolete/`.
   - **The redraw, v2.** The language check changed the population (2026-11-19), so the gold
     set is drawn again as v2, with the same seed and allocation rules. The 30 pilot works stay
     the pilot and are left out of the draw: `commatlas sample-gold --version v2 --keep-pilot
     v1`, after `normalize` has written the checked languages. `samples_v1.csv` stays as the
     record; its gold set was never coded.
   - **Drawn on 2026-11-21.** `normalize` wrote the checked languages (189,516 works in 15
     cells), and the v2 draw gave, cell by cell, the allocation computed beforehand from the
     language check's counts. The 29 pilot works still in the population are left out of the
     frame (189,487 works), and each cell has at least 10 gold works.
   - **What it writes:** `data/gold/samples_v2.csv` (300 gold works and the 30 pilot works of
     v1, with ids, cells and weights) and the blank sheet `gold_v2.csv`.
3. **The pilot.**
   - **Coding.** Both coders code the 30 pilot works on their own sheets, made with
     `commatlas coding sheet --sample pilot --version v1 --coder XX`. They code
     independently and do not talk about codes.
   - **Checking.** `commatlas coding check FILE --version v1` checks each returned sheet.
   - **Agreement.** `commatlas coding agree SHEET_1 SHEET_2 --version v1` measures it and
     writes the discussion workbook.
   - **Discussion.** The coders then compare and discuss their differences, in the workbook.
   - **Done (2026-11-19).**
     - **The sheets.** Both are back, coder_1's on 2026-11-12 and coder_2's on 2026-11-19, and
       both pass `coding check --complete`. Both left out the same work, whose abstract is not
       in English.
     - **The agreement** on the 29 works both coded is in `results/pilot_v1_agreement.json`.
       The figures stand as they came, and they are provisional until reliacode can compute
       them. On 29 works every figure is rough: the pilot tests the codebook, it does not pass
       or fail it.
     - **The discussion.** The two coders talked through the 9 differences on 4 works and
       wrote an agreed code, why they differed, and what the codebook should say for each.
     - **The consensus.** Their agreed codes are in `results/pilot_v1_consensus.csv`
       (`commatlas coding consensus`).
4. **Codebook 1.0.** The pilot's lessons go into the codebook.
   - **Done (2026-11-19).** The nine rules are the coders' own, one per row of the discussion
     workbook (see the versions at the top). No code list changed.
   - **Provenance:** `llm_drafted_human_edited`, with a new hash. The file name is kept.
   - **The guide** is regenerated from it (`docs/share/coder-guide.pdf`, 13 pages); the 0.2
     guide is in `docs/share/obsolete/`.
   - **Final (2026-11-21).** Two sentences were added before any gold sheet was made (see the
     top), and the guide was regenerated from the final codebook (13 pages).
5. **Gold coding.**
   - **The sheets: made on 2026-11-21.** The v2 draw wrote the blank gold sheet, `gold_v2.csv`,
     under the final codebook 1.0. `commatlas coding sheet --sample gold --version v2 --coder
     XX` then wrote each coder's xlsx, with the same 300 works in the same order and the
     `cannot_code` column. Both blank sheets pass `coding check`.
   - **Final unless the population changes:** the gold sheets are final unless the population
     changes again.
   - **Coding.** Both coders code the 300 gold works independently.
   - **Checking.** `commatlas coding check FILE --version v2 --complete` checks each.
   - **Returned on 2026-11-22.**
     - **How it was coded.** Each coder coded the 300 works alone, in one long sitting. That is
       a fact about this gold set: a long sitting can leave a trace along the order, and a
       coder's own consistency caps any agreement measured against that coder. Hence the
       order check and the recheck in step 6.
     - **The check.** Both sheets pass `coding check --version v2 --complete`: every cell is
       coded and there is no problem. They hold the same 300 works, in the same order, under
       the final 1.0 hash.
     - **The works left out.** Both coders marked the same 6 works in `cannot_code`, with the
       same reasons: 4 `no_usable_abstract`, 1 `not_english` and 1 `other`. So 294 works are
       compared, and no work was marked by one coder and coded by the other.
     - **The returned sheets are never changed.** Their SHA-256 hashes are recorded when they
       come back and checked again after each step.
6. **Reliability.** Krippendorff's alpha (nominal), through reliacode.
   - **For now, provisional.** reliacode has no reliability module yet, so `coding agree`
     computes agreement inside CommAtlas (`src/commatlas/agreement.py`, no new dependency):
     percent agreement, nominal alpha and a seeded bootstrap 95% interval over works. When
     reliacode can compute these, every figure is computed again with it, and the two must
     match.
   - **Every variable but the secondary topics gets its own alpha:** `primary_topic`,
     `empirical`, `primary_method` and each of the 11 method flags.
   - **The secondary topics are analyzed as a set.** Their order is arbitrary, so
     `secondary_topic_1` and `secondary_topic_2` get no alpha of their own. A topic counts as
     present for a work when it appears anywhere in the three topic variables, and agreement
     is measured on those sets. reliacode has no multi-label variable yet (draft 1 in
     [reliacode-gaps/](reliacode-gaps/README.md)), so the sets are built outside it, for
     example as one present-or-absent indicator per topic.
   - **The threshold.** A variable or a method flag below alpha 0.70 is dropped or merged,
     the roadmap's rule. The bar applies to the model's tags against the final gold codes. The
     two coders' own agreement is reported with its interval, without a pass or a fail, and
     the maintainer decides what a low figure means for a variable (2026-11-22).
   - **Estimates.** The weights in `data/gold/samples_v2.csv` give population estimates with
     prediction-powered inference.
   - **The gold agreement (2026-11-22), provisional and blind.** It is measured on the 294
     works both coders coded, with `commatlas coding agree SHEET_1 SHEET_2 --version v2
     --blind --blocks 3 --beside results/pilot_v1_agreement.json --seed 20261122`. The command
     writes `results/gold_v2_agreement.json`: codes and counts, no work id. It holds:
     - per variable, the percent agreement, the nominal alpha and a bootstrap 95% interval
       (2,000 resamples)
     - the flags and the topics as a set, per topic where at least five works carry it
     - the percent agreement with the design weights
     - the pair tables of `primary_topic` and `primary_method`
     - both coders' code counts
     - how the differing cells spread over works
     - the pilot's figures beside
     - **Blind** means that neither coder learns which works differ until both recheck copies
       are scored. So the agreement step makes no discussion workbook and no list of differing
       works.
   - **The order check.** The two sheets hold the works in the same order. `--blocks 3` splits
     it into three blocks of 100 and gives, per block:
     - the agreement on `primary_topic`, `primary_method`, `empirical` and the topics as a set
     - each coder's share of `other`, the share with no secondary topic, the mean number of
       flags present, and the `cannot_code` count
     - **"More than the noise"** is a permutation test of the range across blocks, with the
       p-values Holm-adjusted over the 16 figures tested.
     - **The result.** No figure moves by more than the noise. The one pattern is
       `primary_topic`: agreement is 90%, 97% and 99% in the three blocks, lowest in the first
       100 works (raw p 0.009, Holm-adjusted 0.14).
   - **The recheck: not before 2026-11-28.** `commatlas coding recheck SHEET_1 SHEET_2
     --version v2` draws 30 works with seed 20261122 from the works both coders coded with no
     problem in either sheet. It gives each coder a blank copy of those works in a new order,
     a different one for each, under the final codebook:
     - **The copy.** It is named `DO-NOT-OPEN-BEFORE-2026-11-28_gold_v2_recheck_XX.xlsx`, in
       `data/interim/coding/recheck/`.
     - **The design.** The ids, the seed and each coder's order are tracked in
       `data/gold/recheck_gold_v2.csv`.
     - **The coding.** Each coder codes the 30 works alone, as any others, without looking at
       the gold sheet; nobody is graded. Whether the second coder codes the copy is that coder's
       and the maintainer's choice.
     - **The score.** `commatlas coding recheck-score GOLD_SHEET RECHECK_SHEET --coder
       coder_1` sets each coder's first pass against the same coder's second: the percent
       agreement and the alpha per variable.
   - **Then:**
     - the discussion workbook for all 300 works (`coding agree` without `--blind`) and the
       coders' talk
     - the consensus codes (`coding consensus`) and the final gold file
     - every figure computed again with reliacode's reliability module, which must match

## The coding kit
The sheets hold titles and abstracts, so they live in `data/interim/coding/` (gitignored) and go
to the coders **as files, by email, never through the repository**.

| Command | What it does |
|---|---|
| `commatlas coding sheet --sample pilot\|gold --coder XX --version v1` | Writes `data/interim/coding/<sample>_v1_<XX>.xlsx`, with the rows and the order of the CSV sheet |
| `commatlas coding check FILE --version v1 [--complete]` | Checks a returned .xlsx or .csv. It prints problems by work id and variable, never a title, an abstract or a note, and exits 1 when there are problems |
| `commatlas coding consensus WORKBOOK --sheets SHEET_1 SHEET_2` | Reads the agreed codes of a filled discussion workbook (ids, variables and codes only), checks them against the codebook and, with both sheets, each work's full consensus row against the rules. It writes `results/<sample>_<version>_consensus.csv` |
| `commatlas coding agree SHEET_1 SHEET_2 --version v1` | Agreement between two coders' sheets (provisional; see the reliability step). It writes `results/<sample>_<version>_agreement.json` (ids, codes and counts) and the coders' discussion workbook, `data/interim/coding/<sample>_<version>_differences.xlsx`, which it never replaces without `--force` |
| `commatlas coding agree SHEET_1 SHEET_2 --blind [--blocks 3] [--beside JSON]` | The same figures, with no work id in the JSON or the printout and no discussion workbook: for the time before the coders may see where they differ. `--blocks` adds the order check, and `--beside` an earlier record, such as the pilot's. The JSON also holds the weighted percent agreement, both coders' code counts and the spread of differences |
| `commatlas coding recheck SHEET_1 SHEET_2 [--n 30] [--seed 20261122] [--not-before DATE]` | Draws the recheck works from those both coders coded with no problem in either sheet, writes the tracked design file `data/gold/recheck_<sample>_<version>.csv` (ids, seed, each coder's order, the date) and one blank copy per coder in `data/interim/coding/recheck/`, in a new order with a read-me line. It never replaces a copy that holds a code |
| `commatlas coding recheck-score GOLD_SHEET RECHECK_SHEET --coder coder_1\|coder_2` | One coder's first pass against the second, on the recheck works: percent agreement and alpha per variable, and the topics as a set. It writes `results/recheck_<sample>_<version>_<coder>.json` (figures and counts) and refuses two sheets of different coders, or a copy in another coder's order |
| `commatlas coding check FILE --design data/gold/recheck_gold_v2.csv` | Checks a recheck copy against the recheck's design file |
| `commatlas coding guide` | Writes [`docs/share/coder-guide.html`](share/coder-guide.html) from the codebook, and prints [`coder-guide.pdf`](share/coder-guide.pdf) on US Letter paper with headless Chrome |
| `commatlas coding csv --version v1 [--sample …] --force` | Rewrites blank CSV sheets with the current codebook: the same works, in the same order. It never replaces a sheet that holds a code |

The coding commands default to the newest design file in `data/gold/` (`samples_v2.csv` since
2026-11-21); pass `--version` for another, such as `--version v1` for the pilot.

**The xlsx sheet**
- **Visible:** `id`, `title`, `abstract`, the 16 variables, `cannot_code` and `notes`.
- **Hidden:** `journal` and `year`. Coders see only the unit the codebook defines, the title
  and the abstract, which is also all the model will see. `coder` (prefilled with the
  initials), `provenance` (`human_written`) and `codebook` (name, version and hash) are
  hidden too.
- **Dropdowns.** Each variable has a dropdown of its codes. The codes are on a hidden `codes`
  sheet, and the dropdowns are range validations (`codes!$A$2:$A$25`), not inline lists:
  Excel caps an inline list at 255 characters, and Google Sheets keeps range validations on
  import.
- **Prefill.** The 11 method flags start as `absent`.
- **`cannot_code`** has a dropdown of its three reasons. Sheets made before it existed, the two
  pilot v1 sheets, are never rewritten: on a sheet without the column, a blank row whose note
  says the work is not in English counts as `not_english`.
- **Layout.** The header row and the id column are frozen, and the title, abstract and notes
  wrap. An `about` sheet names the sample, the coder and the codebook, and repeats the rules
  for the main method.

**What `coding check` checks**
- **Ids.** Each id is an OpenAlex work id from one sample of the design file, and it appears
  once. No work of that sample is missing.
- **Codes.** Each filled cell is a code of its variable. A blank cell counts as not coded; with
  `--complete` it is a problem too.
- **The cannot-code mark.** A row marked in `cannot_code` keeps every content cell at its start
  and is accepted, even with `--complete`. A row with both codes and a mark is a problem, and
  `other` needs a note.
- **The cross-variable rules,** which reliacode cannot express yet:
  - the secondary topics differ from the primary topic and from each other, unless `none`
  - `secondary_topic_2` is `none` when `secondary_topic_1` is
  - a `not_communication` work has `none` for both secondary topics
  - `primary_method` is `theoretical` if and only if the work is `not_empirical`
  - `primary_method` is `mixed_methods` only when at least two method flags are `present`
  - any other `primary_method` is a method whose flag is `present`
  - a `primary_method` of `other` has a note (which names the method; the check only sees that
    there is a note)
- **Bookkeeping.** A coder on every row, `human_written` provenance, and the current
  codebook's name, version and hash.

**How to fill a sheet** (the coder guide says the same, at more length)
- Fill one row at a time, with codes from the dropdowns. Mark every method used as `present`.
- A work whose title is not in English is coded from its English abstract. A work that cannot
  be coded keeps its codes at their start and gets a reason in `cannot_code`.
- **`notes`:** "thin abstract", the name of an `other` method, or any doubt.
- **Never** edit the id, title or abstract cells, or add, delete or reorder rows.
- **Independence.** Do not discuss codes with the other coder until both have finished.

## Topics
**`primary_topic`** is required, with one code. **`secondary_topic_1`** and
**`secondary_topic_2`** take another topic each, or `none`. They are filled in order, and each
must differ from the topic before.

The categories collapse ICA's divisions and interest groups into 22 topics plus `other`, and
the main topic also has `not_communication`. Every one of ICA's 34 units maps to exactly one
topic, and a test checks this. One topic, `rhetoric`,
is not an ICA unit, and three topics add areas beyond their ICA units; both are marked in the
table.
- **The source of the names.** ICA's 28 divisions and 6 interest groups for ICA 2027 come from
  [ICA's 2027 calls for papers](https://www.icahdq.org/mpage/ICA27-calls-for-papers), read on
  2026-11-11 through search captures; the call-for-papers PDF itself was not read.
- **The spellings.** Names are spelled as ICA spells them, with "&". The "and" spellings and
  the former names are aliases, listed after the table.

| Code | Topic | ICA units (ICA 2027) |
|---|---|---|
| `political` | Political communication | Political Communication; Activism, Communication & Social Justice |
| `journalism` | Journalism and news | Journalism Studies |
| `media_effects` | Media and message effects, and communication psychology | Mass Communication; Information Systems; Communication Science & Biology (IG) |
| `health` | Health communication | Health Communication |
| `interpersonal` | Interpersonal communication | Interpersonal Communication |
| `organizational` | Organizational communication | Organizational Communication |
| `strategic` | Strategic communication | Public Relations (plus advertising and marketing communication) |
| `technology` | Communication technology and digital media | Communication & Technology; Mobile Communication; Human-Machine Communication |
| `intercultural_intergroup` | Intercultural and intergroup communication | Intercultural Communication; Intergroup Communication (IG) |
| `identity` | Identity, difference and power | Feminist Scholarship; Ethnicity & Race in Communication; Lesbian, Gay, Bisexual, Transgender & Queer (LGBTQ Studies) |
| `language_discourse` | Language, discourse and social interaction | Language & Social Interaction (plus translation, interpreting, linguistics) |
| `rhetoric` | Rhetoric and argumentation | *Not an ICA unit* (for the NCA rhetoric journals and others) |
| `education` | Communication education and development | Instructional & Developmental Communication |
| `children_youth` | Children, adolescents and media | Children, Adolescents & the Media |
| `popular_culture` | Popular culture, entertainment, games and sport | Popular Media & Culture; Game Studies; Sport Communication (IG) |
| `visual_film` | Visual communication, film and performance | Visual Communication Studies (plus film, cinema, performance) |
| `industries_policy` | Media industries, law and policy | Media Industry Studies (IG); Communication Law & Policy |
| `global` | Global communication and development | Global Communication / Social Change; Public Diplomacy & International Relations (IG) |
| `history` | Communication and media history | Communication History |
| `theory_critique` | Communication theory, philosophy and critique | Philosophy, Theory & Critique |
| `environment_science` | Environmental, science and risk communication | Environmental Communication; Science Communication (IG, new in 2025) |
| `methods` | Research methods and measurement | Computational Methods |
| `other` | Other: communication research that fits no category | |
| `not_communication` | Not communication research (the main topic only) | |

(IG) marks the 6 interest groups; the other 28 units are divisions.

**Science Communication** goes to `environment_science`. That topic's definition already
covered science communication and the public understanding of science, so only the unit name
was added.

**Aliases.** These are names a coder may meet in older sources, such as ICA's 2017 newsletter.

| ICA 2027 name | Aliases |
|---|---|
| Activism, Communication & Social Justice | Activism, Communication and Social Justice |
| Children, Adolescents & the Media | Children, Adolescents and the Media |
| Communication & Technology | Communication and Technology |
| Communication Law & Policy | Communication Law and Policy |
| Communication Science & Biology | Communication Science and Biology |
| Ethnicity & Race in Communication | Ethnicity and Race in Communication |
| Global Communication / Social Change | Global Communication and Social Change |
| Instructional & Developmental Communication | Instructional and Developmental Communication |
| Language & Social Interaction | Language and Social Interaction |
| Lesbian, Gay, Bisexual, Transgender & Queer (LGBTQ Studies) | LGBTQ Studies; Lesbian, Gay, Bisexual, Transgender and Queer Studies |
| Philosophy, Theory & Critique | Philosophy, Theory and Critique |
| Popular Media & Culture | Popular Communication (its former name) |
| Public Diplomacy & International Relations | Public Diplomacy (its former name) |
| Sport Communication | Sports Communication (its former name) |

The full definitions, with what each includes and leaves out, and one or two **invented**
example descriptions per topic, are in the YAML file. These are the decision rules:
- **The question decides the topic.** Code the topic of the research question or argument, not
  the setting, the platform or the data source. A study of journalists' use of a platform is
  `journalism`, unless the platform itself is studied.
- **Ties.** When two topics are equally central, the one the title names first is primary.
- **Methods papers.** A work whose main contribution is a method, a measure or a dataset is
  `methods`.
- **Misinformation** is coded by its domain: `political`, `health`, `environment_science` and
  so on. When the work studies no domain:
  - belief in misinformation and its sharing: `media_effects`
  - fact-checking: `journalism`
  - the systems platforms use to detect and moderate it: `technology`
- **Persuasion and message effects** outside a listed domain are `media_effects`; persuasion
  studied as rhetoric is `rhetoric`.
- **`other`** is for communication research with no fit, never for two fits.
- **`not_communication`** is for a work that is not communication research at all, such as an
  engineering paper in a broad journal. Its secondary topics are `none`, and its methods are
  still coded.
- **The work, not the journal,** decides the topic.
- **A new measure, index or technique** (1.0): when a work's main contribution is proposing or
  validating a new measure, index or analytic technique, even if it is applied to a
  substantive domain, code `primary_topic` as `methods` and put the domain in the secondary
  topics.
- **The secondary topics of a methods work** (1.0):
  - When `primary_topic` is `methods`, record the substantive domain or domains of the
    application in `secondary_topic_1` and `secondary_topic_2`.
  - Keep all substantial domain topics in the secondary topics, rather than dropping one, when
    `primary_topic` is `methods`.

## Methods
- **Level 1, `empirical`:**
  - `empirical`: the work analyzes data or texts it collected or assembled. Rhetorical,
    critical and textual analyses of particular texts count, and so do systematic reviews and
    meta-analyses.
  - `not_empirical`: theory, essays, narrative reviews and commentary.
  - (1.0) When a conceptual work mentions empirical testing or illustrative examples only in
    passing, without specifying data, sample or analysis procedures, code `empirical` as
    `not_empirical`.
- **Level 2, multi-label:** for each of the 11 methods with a flag, `method_<name>` is
  `present` or `absent`. Mark every method that produces findings.
- **`primary_method`,** one code:
  - `theoretical` if and only if the work is `not_empirical`
  - `mixed_methods` only when at least two flags are `present` and the work integrates their
    results
  - otherwise one of the methods whose flag is `present`: the one that produces the main
    findings
- **The rules added in 1.0:**
  - When a work's primary method is an established approach not listed here (such as
    doctrinal legal analysis), code `other`. Use `secondary_archival` only for empirical
    analysis of existing datasets or of historical or archival records.
  - When `primary_method` is `other`, mark `method_other` present and name the specific method
    in the notes column.
  - When a work is coded `not_empirical` because testing or examples are only mentioned in
    passing, code `primary_method` as `theoretical`.
  - Code `primary_method` as `mixed_methods` only when a work deliberately integrates both
    quantitative and qualitative methods. If it combines two qualitative (or two quantitative)
    methods, mark both flags present and code as `primary_method` the method that produces the
    main findings.
  - `method_other`: do not mark it present for unspecified or passing mentions of testing in a
    primarily theoretical work.
- **The rule added on 2026-11-21,** the maintainer's: mark `method_secondary_archival` present
  only for empirical analysis of existing datasets or of historical or archival records. An
  established approach not listed here, such as doctrinal legal analysis, is `method_other`.

| Method (`primary_method` code; its flag is `method_<code>`) | What counts |
|---|---|
| `survey` | Questionnaires or polls, including panels |
| `experiment` | Random assignment to conditions (lab, online, field, in a survey) |
| `manual_content_analysis` | Human coders with a coding scheme, including qualitative content analysis with a stated procedure |
| `computational` | Automated text, image or network analysis; language models used as instruments; large digital trace data |
| `interviews_focus_groups` | In-depth interviews or focus groups |
| `ethnography_observation` | Ethnography, observation, fieldwork |
| `case_study` | An in-depth study of one or a few cases, framed as such |
| `rhetorical_critical_textual` | Rhetorical criticism, critical discourse analysis, close reading, semiotic analysis |
| `meta_analysis_review` | A meta-analysis or systematic review with a stated method |
| `secondary_archival` | Data collected by others, archives, historical documents |
| `mixed_methods` | Integrated quantitative and qualitative methods (`primary_method` only; no flag) |
| `theoretical` | A theoretical or conceptual argument without new data (`primary_method` only; no flag) |
| `other` | Anything else, named in the notes |

## What reliacode's format cannot express yet (for reliacode issues)
The codebook is valid reliacode, but several of its rules live only in decision-rule text, and
`commatlas coding check` enforces some of them. For each gap below, the closest valid form is
used. The issue drafts for reliacode are in [reliacode-gaps/](reliacode-gaps/README.md).

1. **No multi-label variable** (draft 1). The methods are 11 separate binary variables
   (`present` or `absent`) instead of one variable that allows several codes. The secondary
   topics are two ordered variables, analyzed as a set (see the reliability plan).
2. **No optional variables or cardinality** (draft 2). "Up to two secondary topics" is two
   nominal variables with a `none` category. Nothing can mark them optional, or say that
   `secondary_topic_2` needs `secondary_topic_1`.
3. **No constraints across variables** (draft 3). These are stated as decision rules, and only
   `commatlas coding check` checks them:
   - a secondary topic differs from the primary one
   - `not_communication` implies `none` for both secondary topics
   - `theoretical` if and only if `not_empirical`
   - `mixed_methods` needs at least two flags marked present; any other `primary_method` is a
     flag marked present
4. **No hierarchy or conditional variables** (draft 3). Method level 2 depends on level 1, but
   the format holds only flat variables.
5. **No shared category sets** (draft 4). The three topic variables repeat one category list.
   YAML anchors work, because reliacode expands them, but a whole list cannot be extended (the
   secondary topics add `none`, and only the main topic has `not_communication`). So each
   category is anchored and listed again.
6. **No per-category notes** (draft 5). There is no field for the ICA units a category maps
   to, for where their names come from, or for a category added beyond ICA. These sit inside
   definitions, so renaming a unit changes the hash, as it did for v0.1.
7. **No eligibility or scope fields** (draft 5). English only, articles and reviews only, and
   an abstract required: all of these are free text in `unit_of_analysis` and `instructions`.
8. **The codebook's own provenance** (draft 5) is a YAML comment, which is outside the hash.
   A `provenance` field (`llm_drafted…`, reviewer, date) would make it part of the record.

A boolean type is not requested: a two-category nominal variable covers it.
