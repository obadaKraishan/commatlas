# The validation plan for the model's tags

Fixed on 2026-11-24, before any model tag exists. It says how the tags will be scored, against
what, and what follows from the score. A change to this plan after the first model tag is seen
is recorded here with its date and its reason, and the change is reported with the results.

## 1. The gold standard
- **What it is.** Two coders coded the gold set: 300 works drawn by seed, stratified by SJR
  quartile and decade (sample v2), under codebook 1.0 (`sha256:3741e213…08616d8a`).
  - Each coder coded alone, in one sitting, on 2026-11-21 and 2026-11-22.
  - Both left out the same 6 works, so 294 works are compared.
  - Hand coding is finished. The coders' own consistency was not measured.
- **The gold codes** are the cells on which the two coders agree. A cell on which they differ
  is left out (the maintainer's decision, 2026-11-22). `commatlas coding gold-standard` writes
  them, in reliacode's long form, to `data/interim/gold/gold_v2_agreed.csv` and
  `gold_v2_agreed_topics.csv` (ids and codes only, gitignored). The topics file reads the topics as
  a set: a topic is present or absent where both coders' sets agree on it.
- **The works per variable.** Each variable is scored on the works with an agreed code: 294
  less the works where the coders differ.

| Variable | Works with an agreed code | Variable | Works with an agreed code |
|---|---|---|---|
| `primary_topic` | 280 | `method_computational` | 292 |
| `secondary_topic_1` (diagnostic) | 273 | `method_interviews_focus_groups` | 294 |
| `secondary_topic_2` (diagnostic) | 277 | `method_ethnography_observation` | 294 |
| `empirical` | 291 | `method_case_study` | 287 |
| `primary_method` | 268 | `method_rhetorical_critical_textual` | 289 |
| `method_survey` | 292 | `method_meta_analysis_review` | 294 |
| `method_experiment` | 294 | `method_secondary_archival` | 291 |
| `method_manual_content_analysis` | 290 | `method_other` | 294 |

The topic indicators have 289 to 294 agreed works each (`identity` 289, `rhetoric` 291,
`political` 292, `journalism` and `popular_culture` 293, all others 294).

- **A known bias.** The cells on which the coders differ are often the harder works, so a
  model's agreement with these gold codes can be higher than its agreement would be on every
  work. The reliability table says so.

## 2. What is scored, and how
- **The tags scored:**
  - `primary_topic`
  - the topics as a set, one present/absent indicator per topic
  - `empirical`
  - `primary_method`
  - the eleven method flags

  `secondary_topic_1` and `secondary_topic_2` are scored for diagnosis only, since their order
  is arbitrary. They are released only as part of the topic set.
- **The figures**, all from reliacode's `codebook_reliability`, with the model as one coder
  (`model`) and the gold codes as the other (`gold`):
  - Krippendorff's alpha (nominal), with a 95% percentile bootstrap interval over works
    (2,000 resamples, **seed 20261124**)
  - Cohen's kappa, with its interval
  - the percent agreement and the works compared
  - each side's count of every code
- **A code the model could not give** (no usable answer after reliacode's second ask) is a
  missing value. It is left out of that variable's figures, and the count of missing values is
  reported beside them.
- **The rule of few positives.** A flag or topic marked present on fewer than 5 works, by
  either side, gets its counts and no alpha. It cannot pass the bar; it is reported as "not
  validated". On the gold codes this already covers `method_other` (2 works) and the topics
  `not_communication` (2) and `other` (0).

## 3. The bar, and what follows from it
- **Passing.** A tag passes when its alpha against the gold codes is **at least 0.70** (the
  point estimate). When the interval's lower end is under 0.70, the reliability table marks the
  tag "passes, interval below 0.70".
- **Failing.** A tag below 0.70, or not validated, is not released as it is. For each one, the
  report makes proposals only, and the maintainer decides:
  - **a flag or a topic:** drop it, or merge it into a broader one;
  - **`primary_method` or `primary_topic`:** merge the categories that the confusion table
    shows the model mixing up.
- **A merge** is scored again on the same tags and the same gold codes, mapped to the merged
  categories. No new model call is made, and the merged figure is reported as decided after
  the scoring.

### The decisions on the gold run (the maintainer, 2026-11-25)
Recorded on 2026-11-25, after the gold run's scoring (`results/gold_v2_scores.json`) and before
the merged figure was computed. The plan's text is unchanged.
- **The rule of few positives is read as written:** fewer than 5 works marked present by either
  side, the gold codes or the model's. The scoring code had counted the works marked by one
  side or the other; it now counts each side apart. `method_other`, `topic_other` and
  `topic_not_communication` are "not validated". The gold scoring stays as written, and no
  figure changes.
- **One merge, its rule fixed before its figure:** `method_computational` and
  `method_secondary_archival` become `method_existing_data`, the analysis of existing data or
  records by computational or archival methods, present when either flag is present.
  - Its gold cell is rebuilt from each coder's own codes, and it is kept only where the two
    coders' merged values agree.
  - It is scored once against the gold run's codes.
  - It is released only if its alpha is at least 0.70; otherwise both flags are dropped.
- **The merged figure:** alpha 0.71 [0.58, 0.82] on 290 works (38 gold and 37 model
  positives), so `method_existing_data` is released, marked "passes, interval below 0.70"
  (`results/gold_v2_existing_data.json`). The two flags it merges are not released.
- **Dropped:** `method_case_study`, `topic_media_effects`, `topic_global` and
  `topic_theory_critique` (each fails the bar), and the three tags not validated.
  `not_communication` stays a code of `primary_topic`.
- **The model still codes every variable,** since its prompt is frozen. The internal table keeps
  every column, and the release leaves the dropped ones out (`results/release_tags_v1.json`).
- **`primary_topic` and `primary_method` keep every category.** Their agreement per category is
  a diagnostic only (`results/gold_v2_main_by_category.json`).

## 4. The order of the work
1. **Development on the pilot only.**
   - **The works.** The pilot's 29 works are the development set. They are none of the gold
     works, and no gold work is ever used for development.
   - **Their codes.** Where the two pilot coders agreed, their code. On the 4 works where they
     differed, the code they agreed on afterwards (`results/pilot_v1_consensus.csv`). The pilot
     was coded under codebook v0.2. Version 1.0 changed no code list, but it added decision
     rules, so the pilot is a rough guide, not a score.
   - **What may change.** The codebook stays 1.0, because the gold set was coded under it.
     Development may change only:
     - the model and its settings (temperature, seed, structured output, the second ask)
     - the framing of the unit (`Title:` / `Abstract:`)
     - whether a call asks for one variable or for all of them
2. **The freeze.** Before the gold run, a tracked file records:
   - the model and its pinned revision, the endpoint and the settings
   - the prompt hash of every variable and the codebook hash
   - the commits of reliacode and CommAtlas

   It is `data/gold/freeze_<date>.json`.
3. **The gold run, once.**
   - **The run.** `commatlas tag --works gold` codes the 300 gold works under the frozen
     set-up, in one run id. A resume after a stop keeps the same manifest, so it is the same
     run.
   - **The scoring.** The 294 compared works are scored once, by this plan, and the result is
     tracked in `results/`.
   - **After the scoring.** A set-up changed afterwards cannot be scored on this gold set
     again as a confirmation. It would need new gold codes, or be reported as exploratory.
4. **The second coder.** Claude Haiku codes the same gold works under the same codebook, if
   the maintainer chooses it. It is scored against the gold codes, and against the open model
   (model against model), with the same figures. It is reported beside the open model, and it
   is not a release gate.
5. **The batch.** The released tags come from one run over the population under the frozen
   set-up. For the 294 gold works, the batch's tags are compared with the gold run's, as a
   check that the model gives the same codes twice (alpha and percent agreement).

## 4a. If the frozen model is retired
Added on 2026-11-24, before any gold run.
- **The successor is frozen on the pilot.** Its prompt and settings are developed on the
  pilot's 29 works only, and frozen in a new freeze file.
- **It is scored once on the gold set**, by this plan, and reported as a separate test beside
  the first model's score. It never replaces that score.
- **Every row keeps the model that made it.** The tags already released are not re-coded and
  not relabelled. A monthly update coded by the successor carries the successor's model and
  provenance, and its reliability is the successor's gold score.

## 4b. The re-tagging rule (the maintainer, 2026-11-25)
Fixed for version 1.0.0 and the monthly updates, before any update runs:
- **A work's codes come from one run,** and later versions keep them.
- **A work is tagged again only when its tagged input changes** (the hash of its title or of
  its abstract; since 2026-12-01 the normalized text key, below), by the frozen set-up, and its
  old codes go into the changes table.
- **New works are tagged by the same frozen set-up.**
- **Re-tagging the whole population would be a new tag version,** scored on the gold set first.

The repeatability check shows why codes are kept rather than drawn again: a second run of the
same model and set-up changed about 7% of `primary_topic` codes and 10% of `primary_method`
codes on the gold works (`results/population_v1_repeatability.json`).

**Before the monthly update switches the rule on (the maintainer, 2026-11-26).** In the live check of
`rebuild_abstracts.py`, 2 of 10 sampled abstracts had changed within two weeks of the harvest
(a Wilson 95% interval of 6% to 51%). So, before the first monthly update re-tags anything:
- about 200 seeded free single-record lookups measure the rate at which abstracts change;
- the kinds of change are counted without printing any text: spacing or word order only,
  against different words;
- if most changes are formatting, the rule hashes a normalized form of the abstract (and the
  title), so that a formatting change does not re-tag a work.

**The rule for the decision, fixed before the lookups (the maintainer, 2026-11-26).** Each
change of a title or an abstract is one of four kinds: (a) formatting only, equal after Unicode
NFKC, lower case, punctuation removed and spacing collapsed; (b) the same words in another
order; (c) different words; (d) a text added or removed. Over every change, title and abstract
pooled: if (a) is more than half, the rule hashes the normalized form; if (b) is more than half,
the measurement stops for the maintainer's decision; otherwise the plain hash stays.

**The measurement (2026-11-26, `commatlas drift`, `results/abstract_drift_2026-11-26.json`).**
- **The sample:** 200 works of the tagging population of version 1.0.0 (189,516), seeded (seed
  20261126) and drawn in proportion to their publication years. Each was read again by one free
  single-record lookup: 200 calls, 0 credits, every call logged with the work id masked. No
  work was merged or gone.
- **The works:** 44 of 200 had a changed title or abstract, 15 days after the harvest: 22%
  (Wilson 95% interval 17% to 28%). By group of years: 4 of 37 from the 2000s, 19 of 81 from
  the 2010s, 21 of 82 from 2020 on, and 7 of the 26 dated in the update's window (from
  2024-11-26). OpenAlex's `updated_date` had changed for 198 of the 200.
- **The fields:** 32 abstracts changed (16%, 12% to 22%) and 14 titles (7%, 4% to 11%); 2 works
  had both.
- **The kinds of the 46 changes:**

  | Kind | Titles | Abstracts | All | Share [Wilson 95%] |
  |---|---|---|---|---|
  | (a) formatting only | 0 | 4 | 4 | 9% [3%, 20%] |
  | (b) word order | 0 | 0 | 0 | 0% [0%, 8%] |
  | (c) different words | 14 | 23 | 37 | 80% [67%, 89%] |
  | (d) added or removed | 0 | 5 | 5 | 11% [5%, 23%] |

- **The decision:** neither (a) nor (b) is more than half of the changes, so **the plain hash
  stays**: a work is tagged again when the SHA-256 of its title or of its abstract changes. The
  key the monthly update compares is the SHA-256 of the text the model reads
  (`tagging.unit_text`: the title, then the abstract).
- **What it means for the monthly update:** a fifth of the works changed text in 15 days, so a
  month may change as many or more of the works in the 24-month window, and each is tagged
  again. The monthly diff also
  counts, for every change of kind (c), how many words it adds and removes, so the next look at
  this rule can see whether the different words are small (markup, a subtitle) or large.

**The first monthly run (2026-11-26, delivered nowhere).** It ran the rule as fixed above,
against version 1.0.0, 15 days after 1.0.0's harvest. Counts only; the rule is unchanged.
- **The changes:** 1,866 titles and 7,505 abstracts of the 39,943 works in the window (from
  2024-11-26).
  - Abstracts: 1,589 of kind (a), none of kind (b), 3,954 of kind (c), and 1,962 of kind (d)
    (199 added, 1,763 removed).
  - Titles: 395 of kind (a), none of kind (b), 1,469 of kind (c), and 2 added.
  - Pooled, (a) is 21% of the 9,371 changes and (c) 58%, so the plain hash stays, as the rule
    says.
- **The different words are mostly small:**
  - 3,157 of the 3,954 abstract changes of kind (c) change one or two words. In 3,131 of them,
    the only change is a heading word ("Abstract", "Summary" and the like) removed at the start
    of the abstract.
  - Markup or an HTML entity is on either side of 1 of the 3,954. 43 are equal but for spacing
    once the markup is removed.
  - 1,422 of the 1,469 title changes of kind (c) are the old title extended, a subtitle added.
- **The abstracts removed:** 1,763, in 125 journals, of works published in 2024 (60), 2025
  (930) and 2026 (773). The works stay in the release, without the abstract.
- **`updated_date`:** it moved for 37,576 works, 28,489 of them with no other change. That is
  not a change of the tagged input, so none of those works is tagged again.
- **The works tagged:** 5,804 of the 189,843 works of the tagging population: 707 new, 184 that
  entered the population and 4,913 whose text changed. The other 184,039 kept their codes.
  - Of the 4,913, 1,588 changed only by kind (a), in the title, the abstract or both.
  - Another 2,051 changed only by a heading word removed from the abstract.
- **The cost:** $1.50 by Message Batches, in 14 slices, with the frozen set-up; none was left
  waiting.

**The rule changed after the first run (the maintainer, 2026-12-01).** The rule above was
fixed before the first monthly run; this change was made after it, on its evidence, and
applies from the first delivered monthly version (1.1.0) on. No other drift look was made: the
first run's 4,913 re-tags, sorted by kind, are 25 times the 200-work sample.
- **The key is the normalized text.** A work is tagged again when its **text key** changes:
  the SHA-256 of the text the model reads (`tagging.unit_text`) after the abstract is
  normalized as for kind (a) (Unicode NFKC, lower case, punctuation removed, spacing
  collapsed), its first word dropped if it is a heading word, and the whole text normalized the
  same way (`codestore.input_key`). The heading words are `abstract`, the only leading word
  the first run found removed (3,131 abstracts), and `summary`, named by the maintainer. Only
  one word is dropped, and only at the start of the abstract; a heading word elsewhere stays.
- **A work whose text key is unchanged keeps its codes** from the earliest version that has
  them. The codes store was re-keyed by this key, every set of codes in it kept; when a work
  has two sets for one key (the first run's re-tags of formatting-only changes), the earlier
  set is used, and the later one stays in the store, unreleased.
- **The counts behind it.** Of the first run's 4,913 re-tags, 3,639 changed only in
  formatting (1,588) or only by a heading word removed from the start of the abstract (2,051),
  74%. Under the key as built, 3,663 keep their codes: those 3,639, and 24 works whose abstract
  lost its leading "Abstract" while the title changed in formatting only. A second run of the
  frozen set-up on the same text changes about 7% of `primary_topic` codes and 10% of
  `primary_method` codes (`results/population_v1_repeatability.json`), so re-tagging those
  works would have changed roughly 250 to 370 codes with no change in their text.
- **The reason:** the rule keeps codes stable when the text has not changed in substance.
- **What the sample had missed.** The 200-work sample counted a heading word removed from the
  start of an abstract as "different words", kind (c), so its (a) share (9%) understated the
  changes that do not touch the substance.

**A work that leaves the tagging population (the maintainer, 2026-12-01).**
- **If only because its abstract is gone, or its abstract is no longer English**
  (`no_abstract`, `not_english`), it keeps its last codes, with `codes_kept_reasons` and
  `codes_from_version` (the last version in which it was in the population). It counts as
  tagged, and the changes table records the change (the abstract removed, or the language).
- **For any other reason** (its type, its journal's scope, or its record merged, moved or
  deleted: the untagged reason `record_not_current`), its codes are dropped, and the changes
  table keeps them in an `untagged` row. Until 2026-12-01 a merged or moved record stayed in
  the population with its codes.
- **In the first run's terms:** of its 564 untagged works, 563 would keep their codes (529 no
  abstract, 32 not English, 2 both) and 1 would not (its type changed). Its 95 merged and 46
  moved records would leave the population; 63 merged and 31 moved of them were tagged.

**The first delivered monthly run (2026-12-01, version 1.1.0).** Against version 1.0.0, from
`main` after the change, with the codes store re-keyed first (195,320 rows before and after,
every stored plain key checked against its text). Counts only.
- **The window:** 2024-12-01 to 2026-12-01, 39,657 works. Titles changed for 1,877 works (407
  formatting, 1,468 different words, 2 added) and abstracts for 8,748 (2,678 formatting, 4,039
  different words, 203 added, 1,828 removed).
- **Under the normalized key:** of 1.0.0's tagging population, 5,356 works have a changed
  text as the model reads it. 4,073 of them changed only in formatting or by a leading heading
  word, and keep 1.0.0's codes. 1,283 changed in substance and carry new codes: the first run
  had already coded 1,237 of them, and this run tagged 46.
- **The selection:** 221 of the 189,886 works of the population: 171 new, 46 changed in
  substance and 4 that entered it. The plan before any call projected $0.06 (the first run's
  mean cost a work), with a worst case of $0.82. The tagging cost $0.0652, in one slice, with
  no failed request.
- **The codes released:** 190,479 works. 188,132 of their codes come from version 1.0.0's
  population run, 2,126 from the first run and 221 from this one.
- **Codes kept outside the population:** 593 works (528 without an abstract now, 33 no longer
  English, 32 both).
- **Codes dropped:** 101 works: 96 merged or moved records (`record_not_current`) and 5
  whose type changed.

## 5. Prevalence
Prevalence estimates are corrected later with reliacode's prediction-powered inference, its
next module (from 2026-12-01). Version 1.0.0 does not wait for them (the maintainer,
2026-11-25); the card says they come later. The inputs are:
- the gold codes;
- the model's tags on the gold works;
- the model's tags on the population;
- the design weights of sample v2 (15 cells, `data/gold/samples_v2.csv`).

**Open question for that module.** Prediction-powered inference needs gold labels on a random
sample. The agreed cells are not one, since the differing cells are left out, and those are
not left out at random. The choices, for the maintainer when the module comes:
- (a) use only variables with few differing cells, and report the bias bound;
- (b) count a differing cell as half each coder's code;
- (c) estimate prevalence on the agreed cells and say what is left out.
