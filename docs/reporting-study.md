# The reporting study: what communication articles say about reliability, data, code and preregistration

**Status:** the plan, fixed on 2026-12-25, before anyone read a text. Changes are listed in
[section 10](#10-changes-to-this-plan) with their date and reason, and marked where they apply.

**The question.** Of the open-license, English-language empirical works in CommAtlas, how many
report the agreement between their coders, share their codebook, data and analysis code, check
their automated coding, and say that they were preregistered? How do these shares differ by kind
of study and by period?

**The result** will be a table with one row per work and one code per variable, and the shares
computed from it. No text of any work is published.

## 1. What was known when this plan was written
- **The tags.** CommAtlas's own tags, made from titles and abstracts, are public for every work
  in the frame. They define the groups below.
- **The texts.** The lists of works were public before the first download. The first downloads
  were the pilot's. A program had checked whether each could be used (section 4), and nobody had
  read one.
- **One rule changed on the pilot's first files,** before any text of the sample was downloaded.
  At first only the title had to match. Two texts with an empty title field failed, so a match
  with the published abstract now counts as well.
- **Earlier audits.** Of the audits in section 8, only Kruijt et al. (2026) had been read, its
  results included.

## 2. The population
**The frame** is every work in CommAtlas 1.2.0 that meets five conditions:
- it is tagged, and its tag `empirical` is `empirical`;
- `primary_license` is `cc-by`, `cc-by-sa` or `public-domain`;
- `record_status` is `current`;
- `language` is `en`.

That is **18,149 works in 333 journals**. **It is not the whole field.** Works that are closed,
under another license, or in another language are outside it, and so are journals that CommAtlas
does not cover. Every result is about this frame, and every report of it says so.

## 3. The sample
**Three groups,** from CommAtlas's tags, and five periods. The sample is 1,000 works:

| Group | 2000 to 2014 | 2015 to 2019 | 2020 to 2022 | 2023 to 2024 | 2025 to 2026 | Sample |
|---|---|---|---|---|---|---|
| Content analysis (`method_manual_content_analysis` = 1) | 100 of 131 | 100 of 363 | 100 of 611 | 100 of 690 | 100 of 939 | 500 |
| Computational (`primary_method` = `computational`, and not above) | 20 of 34 | 40 of 147 | 40 of 317 | 50 of 347 | 50 of 456 | 200 |
| Other empirical works | 60 of 959 | 60 of 2,093 | 60 of 3,178 | 60 of 3,348 | 60 of 4,536 | 300 |

- **Who can be drawn.** A work whose full text OpenAlex holds as TEI XML, and whose license was
  still open when it was read again on 2026-12-25. 16,519 works (91%) have a text, and 16,169
  were put in order.
- **The order.** In each of the 15 cells, works are ordered by the SHA-256 of `20261225:ID`.
  Anyone can compute it again.
- **The sample of a cell** is its first eligible works. An ineligible work is replaced by the
  next in the order. A cell with too few works is taken whole, and nothing moves to another cell.
- **The download list** joins the cells by (rank - 0.5) / the cell's sample. So any first part of
  the list is a stratified sample with the same shares.
- **The pilot** is 20 works from the ends of the orders, from 2015 on: 10 content analyses, 5
  computational and 5 other. A replaced pilot work gives way to the next from the end. No pilot
  work enters the sample, the gold set or an estimate.
- **The files:** `data/reporting/orders_v1.csv` (id, group, period, rank, place in the list, use)
  and `data/reporting/frame_v1.json` (counts by cell, seed, hashes). Both were public before the
  first download.

**Expected precision** (95%): ±4.5 points for a practice in half of the content analyses, and ±5
to 9 points in one period; ±7 points for the computational works; ±3 to 4 points over all works
for a practice in one of five or one of ten.

## 4. The texts, and who is eligible
- **The source** is OpenAlex's content address and nothing else. Its files are made from PDFs by
  a program (GROBID), so parts of an article can be missing or misplaced. Section 7 measures that.
- **What is read:** title, abstract, body with headings, tables with captions and cells, notes,
  and the back matter (availability, funding, acknowledgments, appendices). The reference list
  is left out. No text is cut.
- **Eligible** is a text that meets every condition, checked in this order. The first that fails
  is the recorded reason:
  1. the file can be read, and has a body;
  2. the body is in English by both methods of CommAtlas's language check;
  3. it is the work's text: its title matches the work's, or at least 30% of the five-word
     sequences of the published abstract stand in it (for abstracts with at least 20);
  4. the body has at least 1,500 words;
  5. no statement in it says that the article itself is under a NonCommercial or NoDerivatives
     license.
- **Each replaced work** keeps its id and its reason, and the results count them.
- **If more than 15% are ineligible,** the downloads stop and the maintainer decides (changed:
  [section 10](#10-changes-to-this-plan), 3).
- **The texts are read and never published** ([licenses.md](licenses.md)).

## 5. The codebook and the coding
**The codebook** is `codebooks/commatlas_reporting.yaml`, with fourteen variables. Version 1.1 is
the study's, fixed after the pilot (changed: [section 10](#10-changes-to-this-plan), 11 and 13). Its
content hash is recorded with every code.

**Four rules join the variables,** for the human coders and for the model alike:
1. when `empirical` is `not_empirical`, `human_coding` and `automated_coding` are `none`;
2. `coders`, `reliability_reported`, `reliability_sample` and `codebook_shared` are
   `not_applicable` if and only if `human_coding` is `none`;
3. `reliability_index`, `reliability_level` and `reliability_lowest` are `none` if and only if
   `reliability_reported` is not `figure`;
4. `automated_validation` is `not_applicable` if and only if `automated_coding` is `none`.

**The model** is Claude Sonnet 5.6 at medium effort (changed: [section 10](#10-changes-to-this-plan),
19; it was Claude Haiku 5.5). The rest is the set-up that CommAtlas's tags are made with: one call
for each work, with all variables and the four rules. It reads the whole text. The set-up is
frozen after the pilot in `data/reporting/`.

**The comparison** (added: [section 10](#10-changes-to-this-plan), 19) is Claude Haiku 5.5 at medium
effort, with the same prompt. It codes the same works. Its codes are not the study's.

**The human coders** read the same text as local pages, in which the terms of a fixed list
(`data/reporting/terms_v1.csv`) are highlighted. The list is the same for every work. The pages
never show a model's answer. Coders are named `coder_1` and `coder_2`. A second person first codes the
pilot's 20 works as training (changed: [section 10](#10-changes-to-this-plan), 22).

**The pilot,** in this order:
1. the coders code its 20 works alone;
2. the model reads them only after a complete sheet is back;
3. the maintainer decides each difference: the coder's slip, the model's error, or a gap in the
   codebook;
4. the codebook becomes 1.0, the model reads the 20 once more, and the set-up is frozen
   (changed: [section 10](#10-changes-to-this-plan), 13 to 19).

If the model and the decided codes still differ on more than 5 of the 20 works in a variable,
the work stops for the maintainer's decision. The pilot's figures are development. They decide
nothing else and are not results.

## 6. The gold set
**What it is.** Works of the sample, coded by hand, blind to the models' codes. No model reads any
work of the sample before the human sheets are back, checked and locked (changed:
[section 10](#10-changes-to-this-plan), 23 and 25).

**Its size** follows from the median minutes per work in the pilot, and from nothing else:

| Median minutes per work | Gold set | Content analysis | Computational | Other |
|---|---|---|---|---|
| up to 4 | 150 | 75 | 38 | 37 |
| more than 4, up to 6 | 120 | 60 | 30 | 30 |
| more than 6 | 100 | 50 | 25 | 25 |

**How it is drawn:**
- From the eligible works of the sample whose texts are there on the day of the draw. Any first
  part of the list has the sample's shares (section 3).
- In each group, half come from works where the word rule finds a term, and half from the others.
  An odd work goes to the first half. **The word rule:** at least one term with `gold_rule` = 1 in
  `data/reporting/terms_v1.csv` (terms on data, code and registration) stands in the text. So
  rare practices are in the gold set.
- In each half, works are ordered by the SHA-256 of `20261225:gold:ID`, and the first are taken.
  When a half has too few, the other fills the group.

**A second person** codes at least 50 of these works alone: the first 50 when the gold works are
put in the order of `20261225:second:ID`. If there is no second person, the first coder codes the
same 50 again at least two weeks later, without seeing the first codes, and every report says so.

**The gold codes.** Where two people coded a work, the cells on which they agree. A cell on which
they differ is left out, and counted. Elsewhere, the one coder's codes. The agreement between the
two is reported for each variable beside the model's.

**The bar** is that of the [validation plan](validation-plan.md): a variable passes when
Krippendorff's alpha (nominal) between the model and the gold codes is at least 0.70, on the point
estimate. When its interval (2,000 bootstrap resamples of works, seed 20261225) goes below 0.70,
the results say so. A gold work that a coder could not code is left out (added:
[section 10](#10-changes-to-this-plan), 24). There are three additions:
- **Works to which a variable does not apply.** A work that both sides call `not_applicable` does
  not count for that variable. For `reliability_index`, `reliability_level` and
  `reliability_lowest`, `none` has that role.
- **Too few works.** A variable is "not validated" when, among the works that count, fewer than 5
  on either side have a code other than that side's most common one. A single category with fewer
  than 5 gold works is marked in the results.
- **One coarser version of each variable,** named here. It is scored only if the full variable
  fails or is not validated, and it has to pass the same bar:

| Variable | The coarser version |
|---|---|
| `empirical` | none: if it fails, it is not used |
| `human_coding` | `quantitative`, or not (`qualitative`, `none`) |
| `coders` | `one`; `two_or_more` (`two`, `three_or_more`); `not_reported` |
| `reliability_reported` | `figure`, or no figure (`words_only`, `discussion_only`, `not_mentioned`) |
| `reliability_index` | a coefficient that corrects for chance (the first four), or not (`agreement_only`, `not_named`) |
| `reliability_level` | `every_variable`, or less (`some_or_range`, `overall`) |
| `reliability_lowest` | `below_70`, or .70 and higher |
| `reliability_sample` | a size (`size_and_how_chosen`, `size_only`), or `not_reported` |
| `codebook_shared` | `link_or_supplement`, or not (`on_request`, `not_mentioned`) |
| `automated_coding` | any, or `none` |
| `automated_validation` | `human_codes_with_figure`, or not (`other_check`, `none_reported`) |
| `data_sharing` | shared (`repository_or_link`, `in_article_or_supplement`), or not (the other three) |
| `code_sharing` | shared (`repository_or_link`, `in_article_or_supplement`), or not (the other two) |
| `preregistration` | reported (`link`, `claimed`), or `none` |

A variable that fails in both versions is not used in any result. The results say which. What that
means for each main figure is in [section 10](#10-changes-to-this-plan), 27.

**The gold set is scored once,** for the study's set-up and the comparison at the same time
(changed: [section 10](#10-changes-to-this-plan), 19). The bar is applied to the study's set-up alone:
it decides which variables are used, and in which version. The comparison's agreement stands
beside it. A set-up changed afterwards needs new gold codes, or its results are called exploratory.

## 7. The check of the source
The files are made from PDFs by a program, so a statement can stand in the article and be missing
in the text. **For 30 gold works,** the maintainer opens the article's own page and marks whether
something that a variable needs stands there and is missing in the text, and for which variable.
- **The draw:** the first 15 content analyses, 8 computational and 7 other gold works in the
  order of `20261225:source:ID`.
- **The share of such works** is reported with the results, with a 95% Wilson interval. No code is
  changed because of it.

## 8. The figures
**The main figures,** each overall and by period:
1. of the works with quantitative human coding: the share that gives a figure for the agreement
   between coders, and the share that gives one for every variable (changed:
   [section 10](#10-changes-to-this-plan), 1);
2. of the works with human coding: the share that says where its codebook is;
3. of the works with automated coding: the share that compares it with human codes and gives a
   figure;
4. of all empirical works: the share that shares its data (repository, link, article or
   supplement), the share that shares its code, and the share that reports a preregistration.

Every other table by group, period and category is descriptive.

**How a share is computed:**
- **The codes** are the study's model's, for every work of the sample. A work that the model calls
  `not_empirical` leaves the denominators and is counted. A code that the model could not give is
  missing, is left out, and is counted.
- **Weights** (changed: [section 10](#10-changes-to-this-plan), 2 and 31). Each work stands for
  (works of the frame in its cell) / (works coded in its cell).
  This takes works without an eligible text to be like the others in their cell. Their number by
  cell is reported.
- **Intervals** (changed: [section 10](#10-changes-to-this-plan), 30). 95% Wilson intervals with an
  effective sample size, n = p(1 - p) / v. Here v is the variance of the stratified estimate, with
  the finite population correction: the sum over cells of W²(1 - f) p(1 - p) / (n - 1), with W the cell's
  share of the frame, f its sampled share, and p and n its own share and number of works. For a
  share inside a subgroup, v is the linearized variance of the ratio. When p is 0 or 1, p(1 - p) is
  taken as equal in every cell, and it cancels.
- **Between periods,** the difference between the first and the last with its 95% interval (its
  formula: [section 10](#10-changes-to-this-plan), 28). There is no other test.

**Beside the main figures:**
- **the same main figures from the comparison's codes,** for the same variables in the same versions
  (added: [section 10](#10-changes-to-this-plan), 19);
- **main figure 1 for the works whose `automated_coding` is `none`** (added:
  [section 10](#10-changes-to-this-plan), 17);
- **the same without the largest journal** (1,893 works of the frame), taken out of both the
  sample and the frame's counts;
- **the same corrected for the model's errors** (changed: [section 10](#10-changes-to-this-plan),
  21): numerator and denominator of the model's share, each plus the weighted mean difference
  between gold and model codes on the gold works. Overall only, with main figure 1 also inside the
  content analyses and main figure 3 inside the computational works;
- **the abstract-based tags against the full-text codes:** `method_manual_content_analysis` with
  `human_coding` = `quantitative`, `primary_method` = `computational` with `automated_coding`
  other than `none`, and `empirical` with `empirical`;
- **earlier audits,** only beside the matching groups and years, and only after each has been
  read in full. Lovejoy et al. (2016) covers the reliability of content analyses to 2014 in three
  journals. Kruijt et al. (2026) covers data, code and preregistration in 20 journals in 2025.
  Their populations and definitions differ from this study's, so no difference is tested. The
  differences in definition, listed in the codebook's header, stand beside the figures they touch
  (added: [section 10](#10-changes-to-this-plan), 7).

## 9. What is published, and what is not
- **Published:** the ids, the codes with their provenance, the reliability table, the lists, the
  codebook, this plan and the code.
- **Not published:** the texts, any passage from them, and the reading pages.
- **Provenance.** A model's codes are `llm_generated_unreviewed`, with the model's name. The
  gold codes are `human_written`. The comparison's codes stand in a file of their own (added:
  [section 10](#10-changes-to-this-plan), 26).
- **What the codes are not.** They say what an article reports. They do not judge its quality, and
  an article that reports nothing may still have done the work.
- **People.** No author is named, and nothing is recorded about one.

## 10. Changes to this plan
**2026-12-25, before anyone read a text** (the maintainer's decisions). 46 texts of the sample had
been downloaded by then, and only a program had looked at them.
1. **One coder who coded twice.** A figure from one coder who coded the same material twice
   (`coders` = `one`) is counted apart. It is not in main figure 1, which is about agreement
   between coders. Those works stay in its denominator.
2. **Works outside the population.** A work whose text is not in English, or says that the article
   is NonCommercial or NoDerivatives, is outside the population by the definition in section 2,
   whatever its record says. So in the weights, "works of the frame in its cell" becomes that
   number times the share of the cell's tried texts that are inside. The same number replaces it
   in W and f. The interval takes this share as known. Texts that are unreadable, of another work
   or too short count as missing, as before.
3. **When the downloads stop.** The 15% is counted without the texts in another language. For
   these alone the limit is 25% of the texts tried. The results report them by cell and by journal.
4. **The shares corrected for the model's errors** get an interval too. Its formula is added here
   before any gold work is coded.
5. **The codebook** is version 0.2. `reliability_index` has a category of its own for a figure
   whose index is not named (`not_named`). In the coarser version it stands with `agreement_only`.
   A Cronbach's alpha or a correlation between coders is `agreement_only`. In
   `reliability_level`, facts copied from the material (date, outlet, length) need no figure.
6. **The second person.** Whether there is one is open. The pilot does not wait: `coder_1` codes it.
   A second person who joins later codes the same 20 works alone with version 1.0, as training
   before the gold set.

**2026-12-25, later that day,** when the pilot's sheet was out. No variable, code, figure or rule
changed.

7. **The sources.** Three more were read: Hardwicke et al. (2020), the definitions of the PLOS Open
   Science Indicators, and the preprint of TeBlunthuis et al. (2024). How this codebook differs from
   each is in its header. One difference with a source not read yet is known: in Lovejoy et al.
   (2014) a share of the material without a number did not count as a sample size. Here it does.

**2026-12-25, after `coder_1` had coded the pilot** and before a code of the model was seen (the
maintainer's decisions, for codebook 1.0):

8. **A classifier that only selects the sample.** `automated_coding` leaves out keywords that only
   select the sample. A trained classifier used only for that is left out too.
9. **The name of main figure 3.** The results say that automated coding was "compared with human
   codes", never that it was "validated". A reported comparison does not show that the codes are
   valid. The variable keeps its name, `automated_validation`, and its categories.

**2026-12-25, after the maintainer had decided the pilot's differences** and before the model's
second reading.

10. **The first comparison.** `coder_1` and the model differed in 14 cells that needed a decision, in
    10 of the 20 works. The maintainer, who is `coder_1`, decided 10 as errors of the model, 4 as
    gaps in the codebook and none as slips of the coder.
11. **Codebook 1.0** has a rule for each of the four gaps, and the rule of item 8. They are listed in
    its header. No variable and no category changed.
12. **The gold set has 150 works,** by the table in section 6: the median in the pilot was 3 minutes
    a work.

**2026-12-25, after the model's second reading** and before any text of the sample was read (the
maintainer's decisions). In that reading, with codebook 1.0, no variable differed from the decided
codes in more than 4 of the 20 works.

13. **People who name topics.** In codebook 1.1, people who only name the topics or clusters that a
    model found are not coding, also when they read top words or texts first, and also when the
    article reports how far several people agreed on the names. So the denominator of main figure 1
    never depends on what an article reports. People who then sort the topics into the study's own
    broader categories that are counted are coding: `quantitative`. The pilot's decided codes were
    checked against this rule and none changes: none of the 20 texts mentions a topic model, and
    the one work whose authors sorted a program's labels into counted categories is `quantitative`
    already.
14. **Lists that a program counts.** The model had missed `dictionary_or_rules` in two works. In one,
    the authors had made the search terms that a program then counted, and codebook 1.1 says that
    this is `dictionary_or_rules`. In the other, a program searched for a punctuation mark, a small
    step in a study coded by hand. No rule was added for it.
15. **A test of three set-ups before the freeze.** The gold set is scored only once, and another model
    after that would need new hand coding. So the 20 works are read with codebook 1.1 by:
    - **a:** Claude Haiku 5.5 as before, effort medium;
    - **b:** Claude Haiku 5.5, effort high;
    - **c:** Claude Sonnet 5.6, effort medium.

    For b and c an answer may have 8,000 tokens, for a 4,000 as before. Nothing else differs. All of
    the pilot's readings together may cost at most $2.00.
16. **The rule for choosing,** fixed before the three readings:
    - The maintainer first decides every new difference, on a sheet that does not say which set-up,
      or how many of them, gave a code. A difference is new when its code was not on the first sheet
      for that work and variable. A code that follows from another variable's is not asked.
    - Then, for each set-up, the works are counted that have at least one cell unlike the decided
      codes. All fourteen variables count, and so does a missing code.
    - b replaces a if it has fewer such works, or as many works and fewer such cells.
    - c replaces the better of a and b only if it has at least 2 fewer such works, and only after the
      maintainer has accepted its price for the 1,000 works.
    - If the chosen set-up differs in a variable on more than 5 of the 20 works, the work stops for
      the maintainer's decision.
    - After this there is no other model, no other setting and no other reading of the pilot. A gap
      in the codebook that shows up now is written down as a limit, and the codebook stays at 1.1.
17. **Main figure 1** is also given for the works whose `automated_coding` is `none`.

**2026-12-25, after the three readings,** before any text of the sample was read and before any
gold work was coded (the maintainer's decisions).

18. **The result of the test.** By the rule of item 16, **a stays.** The maintainer first decided the
    17 new differences without knowing which set-up gave a code: 11 as errors of a model, 3 as slips
    in the codes decided before, and 3 as gaps in the codebook. The counts were shown only then.
    - a differs from the decided codes in 4 works and 18 cells, b in 11 works and 16 cells, and c in
      5 works and 6 cells.
    - b has more such works than a, so it does not replace it. c has one more than a, and the rule
      asks for at least 2 fewer.
    - No set-up differs in a variable on more than 5 works.
    - The rule gives the same result with the codes decided before this sheet, and without the
      three cells that are gaps in the codebook.

    Works that differ / works that count. A work that both sides call `not_applicable` does not
    count, nor, for the three figure variables, one that both call `none`:

    | Variable | a: Haiku 5.5, medium | b: Haiku 5.5, high | c: Sonnet 5.6, medium |
    |---|---|---|---|
    | `empirical` | 0 / 20 | 0 / 20 | 0 / 20 |
    | `human_coding` | 1 / 20 | 2 / 20 | 0 / 20 |
    | `coders` | 2 / 15 | 0 / 15 | 0 / 15 |
    | `reliability_reported` | 3 / 15 | 2 / 15 | 1 / 15 |
    | `reliability_index` | 1 / 4 | 0 / 4 | 0 / 4 |
    | `reliability_level` | 2 / 4 | 2 / 4 | 1 / 4 |
    | `reliability_lowest` | 2 / 4 | 0 / 4 | 0 / 4 |
    | `reliability_sample` | 3 / 15 | 3 / 15 | 2 / 15 |
    | `codebook_shared` | 1 / 15 | 0 / 15 | 0 / 15 |
    | `automated_coding` | 1 / 20 | 3 / 20 | 0 / 20 |
    | `automated_validation` | 1 / 4 | 3 / 6 | 0 / 4 |
    | `data_sharing` | 1 / 20 | 1 / 20 | 1 / 20 |
    | `code_sharing` | 0 / 20 | 0 / 20 | 1 / 20 |
    | `preregistration` | 0 / 20 | 0 / 20 | 0 / 20 |
    | **Works that differ** | **4** | **11** | **5** |
    | **Cells that differ** | **18** | **16** | **6** |
    | **Price for 1,000 works** | **$1.31** | **$1.40** | **$25.37** |

19. **A departure from item 16: the study's set-up is c.** The rule keeps a. The maintainer takes c,
    Claude Sonnet 5.6 at medium effort with codebook 1.1, **after seeing the counts in item 18.**
    The reasons:
    - **What the rule counts.** It counts a work with one small difference like a work that is read
      wrong altogether. By cells, a differs three times as often as c. c has no difference in
      `human_coding` and `automated_coding`, the two variables that decide which others apply. a
      missed the human coding in one work and a reported alpha in another. The main figures use the
      model's codes directly, so such errors go straight into them.
    - **Haiku's answers vary.** Between two readings of the same 20 texts with the same settings, the
      second one and a, 28 of the 280 codes changed. The codebook changed between them too, from 1.0
      to 1.1, by the two rules in items 13 and 14, so not all of this need be chance. A difference of
      4 against 5 works is within such variation.
    - **The two possible mistakes don't cost the same.** c costs about $24 more. A model that misses
      the bar in the gold set would cost the hand coding of that set.

    **So that readers can judge this departure, a codes all 1,000 works too.** Its agreement with the
    gold codes and its main figures stand beside c's. Both are scored against the gold set at the
    same time, once. c stays the study's set-up whatever the gold set shows. The two readings of the
    1,000 works, about $25 for c and $1.31 for a, may cost at most $35 together.

    There is no other model, no other setting and no other reading of the pilot, and no further
    departure.
20. **Three gaps in the codebook, written down as limits.** The pilot's last sheet showed them, and
    the codebook stays at 1.1. Codes of such works can depend on the coder's or the model's reading,
    and the results say so beside these variables:
    - **`reliability_sample`:** several people rate the same material, and the mean of their ratings
      is used to check an automated method, but no agreement between them is tested. The codebook
      does not say whether such material is a reliability sample. In the pilot: `not_reported`.
    - **`reliability_lowest`:** an article gives figures for the whole material and also for parts of
      it. The codebook does not say which of them the lowest figure is taken from. In the pilot: from
      the parts, `below_70`.
    - **`reliability_reported`:** one coder looks at a few units again during the revision, settles
      some discrepancies without giving a figure, and says that this was no test of reliability. In
      the pilot: `discussion_only`.

**2026-12-29, before the gold set was drawn,** and before a person or a model read any text of the
sample (the maintainer's decisions). Only a program had looked at the texts that were there.

21. **The corrected shares** (item 4). They use the six strata of the gold set: the three groups, each
    in the two halves of the word rule.
    - **The estimate.** A main figure is a ratio. In each stratum, take the mean difference, gold
      minus model, over its gold works, each with its cell's weight. Do this for the numerator and
      for the denominator. Weight the six means with the strata's shares of the frame, estimated from
      all eligible works of the sample, and add the sum to the model's numerator or denominator. Then
      divide.
    - **Missing codes.** A gold work without a gold code, or without a code of the model, for a
      variable that the figure uses is left out of that figure's correction.
    - **The interval** is a bootstrap with 2,000 draws and seed 20261225. In each draw, works are
      drawn again within the 15 cells and, apart from that, gold works within the six strata, and
      everything above is computed again, the strata's shares included. The limits are the 2.5th and
      97.5th percentiles.
    - **The limits** and the estimate are cut at 0 and 100%.
    - **No corrected share** is given when the interval, so cut, is wider than 50 points, or when a
      draw has no denominator above zero. The text then says that the gold set is too small for it.
    - **Overall only,** never by period. Two more are given inside the groups where the gold set is
      densest: main figure 1 in the content analyses, and main figure 3 in the computational works.
      They use the two strata and the five cells of their group.
22. **The second person** (item 6) trains with codebook 1.1, not 1.0. The training's differences are
    shown to that person with the codebook's rules. They are no result. Once the person is named, this
    plan says whether it is the same `coder_2` as in the gold set of CommAtlas's tags.
23. **When the models read.** No model reads any work of the sample before both gold sheets, the first
    coder's 150 works and the second coding of the 50, are back, checked and locked. Then both set-ups
    read all 1,000 works in one go, so the gold works are read under the same conditions as the rest.
24. **A gold work that a coder cannot code** is not replaced. It stays in the sample, is left out of
    the scoring and of the correction, and is counted with its reason. A work that only one of two
    people can code is left out for every variable. With more than 8 such works, the study stops for
    the maintainer's decision.
25. **The lock.** When a sheet is complete, a read-only copy is made and its SHA-256 is made public
    here in the repository. After that no code changes.
26. **The comparison's codes** (Claude Haiku 5.5) are published too, in a file of their own that says
    what they are: the comparison, `llm_generated_unreviewed`, with the model's name.
27. **A figure whose variable is not validated.** Section 6 says that such a variable is not used. For
    the main figures this means:
    - A main figure is given only when every variable it uses has passed, in a version that still
      shows what the figure needs. Main figure 2 needs the full `human_coding`, because the coarser
      version puts `qualitative` and `none` together.
    - **`coders` is the one exception.** If it passes in neither version, main figure 1 is given
      without setting one coder who coded twice apart (item 1), and the results say so.
    - **`empirical`** will probably be "not validated", because the frame is empirical by its tags and
      hardly any gold work will be `not_empirical`. Then no work leaves the denominators of main
      figure 4 because of it. How many the model calls `not_empirical` is still counted.
28. **The difference between two periods** gets Newcombe's interval, made from the two periods' Wilson
    intervals: with shares p and q and limits (l, u) and (m, v), from
    p - q - sqrt((p - l)² + (v - q)²) to p - q + sqrt((u - p)² + (q - m)²).
29. **The word rule** of section 6 is applied to the text as the model gets it, with the title and the
    abstract. The pages show the same text.

**2026-12-29, after the gold set was drawn** and before a model read any work of the sample (the
maintainer's decisions):

30. **The interval for rare practices.** For every share of section 8, also one inside a subgroup, the
    effective sample size is now the smaller of two: p(1 - p) / v, and the one that section 8 uses
    when p is 0 or 1. The interval for the difference between two periods (item 28) follows from it.
    The corrected shares keep their bootstrap (item 21).
    - **Why.** When a practice is rare, a cell with much weight may hold no work that has it. Such a
      cell adds nothing to v, or next to nothing inside a subgroup, and the interval comes out too
      narrow.
    - **What showed it.** On invented studies whose true shares are known, section 8's intervals held
      the share in only 80 to 86% of the cases for two main figures in one period: agreement figures
      for every variable, and shared code. A second simulation with separate code, the real cells and
      20,000 draws a period agrees. In one period, section 8's rule holds the share in 74 to 94.5% of
      the draws, the new one in 95.5 to 99%.
    - **The extra misses lie on one side:** the true share is above the upper limit. A rare practice
      would look rarer than it is.
    - **When it was decided:** on invented studies only, before a model read any work of the sample,
      and without looking at a gold code.
31. **Two readings of this plan,** written down because its text leaves them open:
    - **The share of a cell's tried texts that are inside the population** (item 2) is taken from the
      tried texts of the sample. The pilot's texts do not count.
    - **A work that the first coder cannot code in a second pass** is left out for every variable, as
      it is with a second person (item 24).

## References
- Kruijt et al. (2026). *Media and Communication, 14*. https://doi.org/10.17645/mac.12178. The
  article was read; its codebook on OSF was not.
- Hardwicke et al. (2020). *Royal Society Open Science*. https://doi.org/10.1098/rsos.190806. The
  article was read; its coding form on OSF was not.
- PLOS Open Science Indicators, principles and definitions, version 1 (2022).
  https://doi.org/10.6084/m9.figshare.21640889. Read.
- TeBlunthuis et al. (2024). https://doi.org/10.1080/19312458.2023.2293713. The preprint
  (arXiv:2307.06483) was read in part: its review of published studies and its recommendations.
- Lovejoy et al. (2014). https://doi.org/10.1080/19312458.2014.937528. Not read yet.
- Lovejoy et al. (2016). https://doi.org/10.1177/1077699016644558. Not read yet. What is said of
  it above is only its scope.
