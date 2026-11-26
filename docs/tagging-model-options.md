# The tagging model: the options, the pilot, and the choice

**Status (2026-11-25): Claude Haiku 5.5 is the tagger, frozen on Anthropic's own API by
Message Batches.** The native set-up and the rule that accepts it are in section 00, fixed
before any of its calls. The pilot repeated on it (runs c and d) met the rule, the set-up was
frozen (`data/gold/freeze_2026-11-25.json`), and the gold set was tagged once and scored once:
29 tags meet the bar (9 with the interval below it), 6 fail, and 3 are not validated. The
maintainer then decided the failing tags (one merge, which passes; the rest dropped), and the
whole population was tagged on the frozen set-up: 189,516 works for $46.29 (section 000).
- **The one-call-per-work pilot** (sections 0a and 0b) ran Haiku and the open-weight challenger
  `openai/gpt-oss-120b` twice each on the 29 pilot works, through Anthropic's
  OpenAI-compatible endpoint and OpenRouter.
- **By the rule of that pilot,** fixed before any call, Haiku is the choice. gpt-oss matched the
  pilot codes on 8 fewer works on `primary_topic` and 6 fewer on `primary_method`, and its two
  runs agreed on 25 and 26 of 29 works, under the 27 the rule asks.

The first pilot (section 0, 2026-11-24) asked one variable a call. It made Haiku the planned
tagger: Haiku cleared the bar on the main variables where neither open model did, and it
agreed with itself on both.

**The rule for the choice (fixed on 2026-11-25, before any call of the next pilot).** The
one-call-per-work pilot (section 0a) runs Claude Haiku 5.5 and one open-weight challenger,
`openai/gpt-oss-120b` (Apache-2.0), twice each (runs a and b) on the same 29 works, scored
against the pilot codes. **gpt-oss-120b is preferred if all three hold:**
1. **Agreement.** On `primary_topic` and on `primary_method`, the mean of its two runs'
   matches is at most 2 works below the mean of Haiku's two runs. A match is a work whose code
   equals the pilot code; a missing code is no match.
2. **Rule breaks.** The mean number of works breaking a rule is no higher than Haiku's. A work
   breaks a rule when its final codes break one of the cross-variable rules, or when a code is
   missing because the last answer broke one. Breaks in a first answer, which reliacode asks
   again, are reported but do not decide.
3. **Repeatability.** Its two runs give the same code on at least 90% of the works, so at least
   27 of 29, on `primary_topic` and on `primary_method`. A missing code in either run is a
   disagreement.

**Otherwise Haiku is the choice.** These are development figures (29 works, coded under
codebook 0.2), and they are reported as such. `commatlas score --champion … --challenger …`
applies the rule (`score.choice_rule`). The rule makes precise the one recorded after the
first pilot: gpt-oss is preferred if it "matches Haiku on `primary_topic` and
`primary_method`, with no more works breaking the cross-variable rules". Its license is open,
and its weights never retire.

**Nothing is frozen by the pilot.** The frozen set-up must be the one the population runs on:
- **If Haiku is chosen,** reliacode first gains Anthropic's native API (prompt caching,
  batches, their prices), and the pilot is repeated there.
- **If gpt-oss is chosen,** the maintainer picks where its population runs, and the pilot is
  repeated there unless it is the same pinned provider.

Then come the freeze and the gold set, scored once.

**The plan of record** (when the project started): released tags from an Apache-2.0 model on
Kaggle, with Claude Haiku as a second coder. The pilot moved it, and `docs/licenses.md` records
the exception.

## 000. The failing tags decided, and the population run (2026-11-25 and 2026-11-26)
**The decisions** (the maintainer, 2026-11-25; recorded in the
[validation plan](validation-plan.md), section 3):
- **The rule of few positives is the plan's text:** fewer than 5 works marked present by either
  side. `method_other`, `topic_other` and `topic_not_communication` are not validated. The
  scoring code counts each side apart since this session; the gold scoring stays as written.
- **One merge, fixed before its figure:** `method_computational` and
  `method_secondary_archival` become `method_existing_data`.
  - Its rule and code were pushed at 19:56:52Z, and it was scored at 19:56:59Z.
  - Its figures: **alpha 0.71 [0.58, 0.82]**, 93.4% agreement on 290 works, 38 gold and 37
    model positives (`results/gold_v2_existing_data.json`).
  - So it is released, marked "passes, interval below 0.70".
- **Dropped:** `method_case_study`, `topic_media_effects`, `topic_global` and
  `topic_theory_critique`, and the three not validated. 30 tags are released
  (`results/release_tags_v1.json`).
- **The main variables by category** (a diagnostic, `results/gold_v2_main_by_category.json`):
  - on `primary_topic`, 219 of 280 works agree. The weakest one-vs-rest figures are
    `technology` (0.60), `popular_culture` and `theory_critique` (0.69);
  - on `primary_method`, 219 of 268 agree. The weakest are `secondary_archival` (0.48),
    `case_study` (0.58) and `mixed_methods` (0.61).

  Both variables pass as a whole and keep every category.

**The population run** (`results/population_v1_plan.json`, `results/population_v1_run.json`):
- **The set-up.** 19 slices of 10,000 works in id order, the last 9,516, one after another.
  - Each slice ran `commatlas tag --works population --slice K --same-as` the gold run
    `--freeze` the freeze file, so it was refused if any fixed setting differed. None did.
  - Each warm-up was 1.35 times the slice's longest text. The largest real prompt stayed 332 to
    1,914 tokens under its warm-up's; the largest answer went 445 to 1,211 tokens past it.
- **The cost limits** were set at the reserve reliacode keeps back before the first round,
  $34.31 to $36.67 a slice.
  - Every request is taken at the warm-up's predicted prompt and an answer of `max_tokens`.
  - The budget file's $26 to $28 assumed the gold run's largest answer; the warm-up's own answer
    sets the reserve, and it is not known before the call.
- **The stop rule after each slice:**
  - the spend plus the works left at the mean cost per work, against the $100 cap;
  - a slice under 80% of cache reads reported;
  - and the spend plus the next slice's limit within the cap.

  It never stopped. The projection stayed between $45.53 and $46.29.
- **The result:**

| | |
|---|---|
| Works, codes | 189,516 works, 3,032,256 codes, 0 missing |
| Requests | 189,591 by batch (189,516 first asks, 75 second asks for a broken rule: rule 7 44, rule 6 20, rule 1 7, rule 5 5), 0 failed, 0 resubmitted, 0 cut off; 38 warm-ups |
| Batches | 76 (57 for the first asks, 19 for the second) |
| The 1-hour cache | read by 189,590 of 189,591 batch requests; only slice 1's first warm-up and one of its requests wrote it |
| Tokens | 3,213,740,090 read from the cache, 72,661,720 plain input, 106,139,384 output (65,117,665 thinking) |
| Cost | **$46.29** of the $100 cap ($0.000244 a work; the warm-ups $0.050) |
| Time | 2026-11-25 20:10 to 2026-11-26 01:33 UTC (5.4 hours); 12 to 19 minutes a slice |

- **The repeatability check** (plan step 5; `results/population_v1_repeatability.json`). The 294
  gold works were tagged again inside the run and compared with the gold run:
  - `primary_topic` 92.9% (alpha 0.92 [0.89, 0.95]), `empirical` 95.9% (0.88 [0.81, 0.94]),
    `primary_method` 89.5% (0.88 [0.84, 0.92]);
  - `method_existing_data` 97.3% (0.88 [0.78, 0.95]);
  - the other released flags and topics 95.9% to 100%, alpha 0.82 to 1.00;
  - the diagnostic secondary topics 78.6% and 73.1%.

  It gates nothing.
- **The table** of the model's codes, one row per work with the merged flag
  (`data/interim/tags/population-v1/population_v1_tags.parquet`, gitignored), holds every
  population id once. Its counts are `results/population_v1_summary.json`.

## 00. The native set-up (2026-11-25): fixed before its calls
reliacode (commit `b73f389`) now speaks Anthropic's own Messages API (`AnthropicBackend`) and
its Message Batches API (`code_in_batches`). The gold set and the population both run on this
set-up; the pilot is repeated on it first.

**The set-up** (`commatlas tag --backend anthropic --batches`):

| Setting | Value |
|---|---|
| Model | `claude-haiku-5-5` (Anthropic's model id; there is no separate revision) |
| Endpoint | `https://api.anthropic.com/v1/messages/batches` for every real work; `/v1/messages` for the warm-ups only |
| API version | `2026-10-21` (`anthropic-version`, as reliacode pins and records it) |
| `max_tokens` | 4,000; every answer cut off by the limit (`stop_reason` `max_tokens`) is counted |
| Thinking | `{"type": "adaptive", "display": "omitted"}`, sent. Anthropic's docs, as read on 2026-11-25, give these as Haiku 5.5's defaults, which the one-call-per-work pilot ran under. If the API refuses `display`, only `display` is dropped, and the change is reported |
| Effort | `medium` (`output_config.effort`), sent; the docs give it as the default |
| Structured output | on: `output_config.format` with the JSON Schema reliacode builds |
| Temperature | not sent (API version 2026-10-21 refuses it), recorded as not sent |
| Prompt cache | `1h` on the shared system prompt (the unit prompt), as Anthropic's batch page advises for batches |
| Recipe | one call per work (`per_unit`) with the codebook's seven rules, unchanged; the second asks go as a second round of batches, and the last answer decides |
| Prices | Haiku 5.5's, read on 2026-11-25 (`data/evidence/anthropic_prices_2026-11-25.json`): per million tokens up to 100,000 prompt tokens, $0.10 in, $0.125 for a 5-minute cache write, $0.20 for a 1-hour write, $0.01 for a cache read and $0.50 out; the higher prices above 100,000 tokens; 50% off in a batch. The budget stop is on |

**A warm-up before each round.** Just before a round of batches is sent (the first asks, the
second asks, or the one resubmission), one synchronous call codes an invented text, at least as
long as the run's longest text, through the same backend and the same system prompt.
- It writes the 1-hour cache, so that the batch's requests can read it.
- It gives the ledger the size of a call, from which reliacode keeps back the round's worst
  case: every request as large as the largest call so far, all its input written to the cache,
  at the batch price.
- Its codes are discarded. Its ledger line is kept, and the run's records name it as a warm-up.

**Each run has its own run id and state file.** A request that expires or fails has no codes;
it is sent again once, in the same run, and counted. Nothing else is sent again. The same
command resumes a run after any stop, and never pays twice.

**Caching changes no answer.** Anthropic's prompt-caching page: "Prompt caching has no effect
on output token generation. The response you receive is identical to what you would get if
prompt caching were not used." The cache's time to live is therefore a cost setting. It is
recorded with every run, but it sits outside the frozen method, and it may be chosen again for
the population from the measured hit rate.

**The rule for accepting the native set-up (fixed on 2026-11-25, before any call).** Runs c and
d are the 29 pilot works, twice, each by batch with its own warm-up, scored with `commatlas
score` against the pilot codes (development figures, codes made under codebook 0.2). The set-up
is accepted if all three hold (`commatlas score --accept C D`, `score.acceptance_rule`):
1. **Agreement.** The mean of runs c and d's matches with the pilot codes is at least 23 of 29
   works on `primary_topic` and at least 24.5 on `primary_method`: 2 works below the Haiku means
   of the one-call-per-work pilot (25 and 26.5), as that pilot's rule allowed. A missing code is
   no match.
2. **Rule breaks.** No run has more than 1 work breaking a rule after its last answer.
3. **Repeatability.** Runs c and d give the same code on at least 27 of 29 works, on
   `primary_topic` and on `primary_method`. A missing code is a disagreement.

**If any of these fails, nothing is frozen and no gold work is sent.** Runs c and d are also
reported beside runs a and b, as counts of matching cells per tag.

### The pilot repeat on the native set-up: the results (2026-11-25)
**The rule holds: the native set-up is accepted** (`results/pilot_v1_native_development_scores.json`;
development figures, 29 works, codes made under codebook 0.2).

| Condition | Runs c, d | Holds? |
|---|---|---|
| 1. `primary_topic`: matches with the pilot codes, mean at least 23 | 25, 24 (mean 24.5) | yes |
| 1. `primary_method`: mean at least 24.5 | 27, 26 (mean 26.5) | yes |
| 2. Works breaking a rule, at most 1 a run | 0, 0 | yes |
| 3. The runs agree, `primary_topic`, at least 27 | 28 of 29 | yes |
| 3. The runs agree, `primary_method`, at least 27 | 28 of 29 | yes |

**Beside runs a and b** (the one-call-per-work pilot, through the compatibility endpoint):

| Tag (% agree / alpha with the pilot codes) | a | b | c | d | Same cells, c and d | Same cells, a and b |
|---|---|---|---|---|---|---|
| `primary_topic` | 86% / 0.85 | 86% / 0.85 | 86% / 0.85 | 83% / 0.81 | 28 | 29 |
| `empirical` | 97% / 0.91 | 93% / 0.83 | 97% / 0.91 | 93% / 0.83 | 28 | 28 |
| `primary_method` | 93% / 0.92 | 90% / 0.88 | 93% / 0.92 | 90% / 0.88 | 28 | 28 |
| `method_survey` | 100% / 1.00 | 100% / 1.00 | 100% / 1.00 | 100% / 1.00 | 29 | 29 |
| `method_secondary_archival` | 90% / 0.52 | 90% / 0.52 | 90% / 0.52 | 93% / 0.76 | 26 | 29 |
| `topic_political` | 93% / 0.79 | 93% / 0.79 | 90% / 0.67 | 93% / 0.79 | 28 | 27 |
| `topic_technology` | 90% / 0.77 | 90% / 0.77 | 86% / 0.70 | 86% / 0.70 | 25 | 29 |
| `topic_visual_film` | 97% / 0.89 | 97% / 0.89 | 97% / 0.89 | 100% / 1.00 | 28 | 29 |
| `topic_industries_policy` | 100% / 1.00 | 100% / 1.00 | 100% / 1.00 | 100% / 1.00 | 29 | 29 |
| `secondary_topic_1` (diagnostic) | 55% / 0.48 | 52% / 0.44 | 38% / 0.30 | 48% / 0.41 | 21 | 21 |
| `secondary_topic_2` (diagnostic) | 59% / 0.32 | 55% / 0.28 | 55% / 0.26 | 66% / 0.43 | 19 | 23 |
| Works breaking a rule | 0 | 0 | 0 | 0 | | |

Every other flag and topic has fewer than 5 positives in 29 works, so it is not validated
here. Runs c and d each match runs a and b on 26 to 29 works of every main variable and flag.

**The settings, as every ledger line records them** (30 lines a run: 1 warm-up, 29 batch
requests): API version `2026-10-21`; thinking `{"type": "adaptive", "display": "omitted"}`
(the API took `display`); effort `medium`; structured output on; temperature not sent (None);
seed not sent; `max_tokens` 4,000; cache `1h`. All 58 answers ended with `end_turn`: none was
cut off, and no answer needed a second ask.

**The tokens, per work:** 17,412 in (16,951 the cached system prompt, 461 plain), 568 and 563
out, of which 353 and 349 are thinking tokens (the native API reports them).

**The cache and the batches:**

| | Run c | Run d |
|---|---|---|
| Warm-up | 20,477 in (16,951 written to the 1h cache), 442 out; $0.0040 | 20,477 in (16,951 written), 777 out; $0.0041 |
| Batch (ask 1) | 29 requests: 29 read the cache, 0 wrote it | 29 requests: 28 read it, 1 wrote it |
| Batch cost | $0.0072 ($0.00025 a request) | $0.0088 ($0.00030 a request) |
| Creation to end | 5 min 53 s | 5 min 44 s |
| Second round | none (no second ask) | none |
| Worst case kept back | $0.0626 | $0.0650 |
| Run cost (ledger) | $0.0112 | $0.0130 |

**How far the real calls went past the warm-up.** The warm-up text (13,634 characters) is as
long as the longest pilot text in characters, but invented plain prose has fewer tokens a
character than real abstracts: the largest real prompt was 924 tokens larger than the warm-up's
(21,401 against 20,477). The largest real completion went 571 tokens (run c) and 25 tokens
(run d) past its warm-up's. So the worst case kept back was a little under the true worst case;
the cost limits had ample room.

### The freeze and the gold run (2026-11-25): tagged once, scored once
**The freeze.** `data/gold/freeze_2026-11-25.json` records the set-up above, the model id and
the API version, the codebook hash, the unit prompt's hash and version, the rules' text and
hash, the reliacode commit (`b73f389`), the price table's date, the batch route and the gold
run's id (`gold-v2-claude-haiku-5-5`). Its commit (`477413a`, which adds only that file) was
pushed at 16:10:42Z, and the gold batch was created at 16:11:34Z (the API's time). Before the
run, its manifest was written from the freeze's own settings, so a command with any other
setting would have been refused before a call.

**The run.** The 294 compared gold works (the 6 both coders left out were not sent), by batch:
- a warm-up (18,178 tokens in, 16,951 of them **read** from the cache that the pilot runs had
  written less than an hour before), then one batch of 294 requests: all succeeded in 5 min
  54 s, and all 294 read the cache;
- one answer broke rule 7, so a second warm-up and a batch of 1 followed (1 min 47 s); its
  second answer followed the rule;
- no request expired or failed, so nothing was sent again; no answer was cut off; no code is
  missing;
- per work: 17,390 tokens in (16,951 cached, 381 plain on average), 578 out, of which 362 are
  thinking tokens;
- the largest real completion went 595 tokens past the warm-up's, and the largest prompt 330
  tokens past it;
- cost by the ledger: **$0.0742** ($0.0729 the first batch, $0.0002 the second, $0.0011 the
  two warm-ups).

**The scores** (`results/gold_v2_scores.json`, scored once at 16:20:11Z by the validation plan:
the agreed cells, bootstrap of 2,000 resamples with seed 20261124, the bar 0.70):

| Tag | Works | % agree | Alpha [95% interval] | Kappa [95% interval] | Present: gold / model | Verdict |
|---|---|---|---|---|---|---|
| `primary_topic` | 280 | 78.2% | 0.77 [0.72, 0.82] | 0.77 [0.72, 0.82] |  | passes |
| `secondary_topic_1` | 273 | 57.9% | 0.54 [0.48, 0.61] | 0.54 [0.48, 0.61] |  | diagnostic |
| `secondary_topic_2` | 277 | 60.6% | 0.38 [0.31, 0.46] | 0.39 [0.32, 0.47] |  | diagnostic |
| `empirical` | 291 | 94.8% | 0.84 [0.75, 0.91] | 0.84 [0.75, 0.91] |  | passes |
| `primary_method` | 268 | 81.7% | 0.79 [0.73, 0.84] | 0.79 [0.73, 0.84] |  | passes |
| `method_survey` | 292 | 98.6% | 0.95 [0.89, 0.99] | 0.95 [0.89, 0.99] | 43 / 47 | passes |
| `method_experiment` | 294 | 99.3% | 0.95 [0.85, 1.00] | 0.95 [0.85, 1.00] | 21 / 19 | passes |
| `method_manual_content_analysis` | 290 | 96.6% | 0.82 [0.70, 0.92] | 0.82 [0.70, 0.92] | 33 / 31 | passes |
| `method_computational` | 292 | 97.9% | 0.69 [0.38, 0.91] | 0.69 [0.38, 0.91] | 12 / 8 | fails |
| `method_interviews_focus_groups` | 294 | 99.0% | 0.95 [0.88, 1.00] | 0.95 [0.88, 1.00] | 34 / 33 | passes |
| `method_ethnography_observation` | 294 | 97.6% | 0.78 [0.58, 0.92] | 0.78 [0.59, 0.92] | 20 / 13 | passes, interval below 0.70 |
| `method_case_study` | 287 | 93.4% | 0.66 [0.50, 0.79] | 0.66 [0.50, 0.79] | 31 / 32 | fails |
| `method_rhetorical_critical_textual` | 289 | 93.1% | 0.80 [0.72, 0.88] | 0.80 [0.72, 0.88] | 70 / 60 | passes |
| `method_meta_analysis_review` | 294 | 99.3% | 0.83 [0.49, 1.00] | 0.83 [0.49, 1.00] | 7 / 5 | passes, interval below 0.70 |
| `method_secondary_archival` | 291 | 93.8% | 0.67 [0.50, 0.80] | 0.67 [0.50, 0.80] | 29 / 31 | fails |
| `method_other` | 294 | 96.9% | 0.29 [-0.02, 0.62] | 0.30 [0.00, 0.62] | 2 / 11 | not validated (fewer than 5 gold positives); the code's label: fails |
| `topic_political` | 292 | 95.2% | 0.83 [0.74, 0.91] | 0.83 [0.74, 0.91] | 49 / 53 | passes |
| `topic_journalism` | 293 | 97.6% | 0.89 [0.81, 0.97] | 0.89 [0.81, 0.96] | 38 / 37 | passes |
| `topic_media_effects` | 294 | 94.6% | 0.65 [0.47, 0.80] | 0.65 [0.47, 0.80] | 19 / 31 | fails |
| `topic_health` | 294 | 99.0% | 0.95 [0.87, 1.00] | 0.95 [0.87, 1.00] | 29 / 32 | passes |
| `topic_interpersonal` | 294 | 97.3% | 0.81 [0.67, 0.92] | 0.81 [0.67, 0.92] | 23 / 23 | passes, interval below 0.70 |
| `topic_organizational` | 294 | 97.6% | 0.81 [0.65, 0.94] | 0.81 [0.65, 0.94] | 22 / 17 | passes, interval below 0.70 |
| `topic_strategic` | 294 | 98.0% | 0.89 [0.79, 0.96] | 0.89 [0.79, 0.96] | 30 / 30 | passes |
| `topic_technology` | 294 | 94.2% | 0.87 [0.80, 0.92] | 0.87 [0.80, 0.92] | 94 / 89 | passes |
| `topic_intercultural_intergroup` | 294 | 96.9% | 0.74 [0.54, 0.89] | 0.74 [0.54, 0.89] | 15 / 22 | passes, interval below 0.70 |
| `topic_identity` | 289 | 95.8% | 0.85 [0.75, 0.92] | 0.84 [0.75, 0.92] | 46 / 46 | passes |
| `topic_language_discourse` | 294 | 98.0% | 0.85 [0.70, 0.95] | 0.85 [0.71, 0.95] | 25 / 19 | passes |
| `topic_rhetoric` | 291 | 97.9% | 0.82 [0.65, 0.95] | 0.82 [0.65, 0.95] | 20 / 16 | passes, interval below 0.70 |
| `topic_education` | 294 | 99.0% | 0.95 [0.87, 1.00] | 0.95 [0.87, 1.00] | 31 / 32 | passes |
| `topic_children_youth` | 294 | 98.6% | 0.77 [0.49, 0.95] | 0.77 [0.49, 0.95] | 11 / 7 | passes, interval below 0.70 |
| `topic_popular_culture` | 293 | 98.6% | 0.92 [0.84, 0.98] | 0.92 [0.84, 0.98] | 30 / 28 | passes |
| `topic_visual_film` | 294 | 97.6% | 0.89 [0.79, 0.96] | 0.89 [0.79, 0.96] | 35 / 36 | passes |
| `topic_industries_policy` | 294 | 94.9% | 0.77 [0.65, 0.88] | 0.77 [0.65, 0.88] | 34 / 41 | passes, interval below 0.70 |
| `topic_global` | 294 | 93.5% | 0.62 [0.45, 0.76] | 0.62 [0.45, 0.76] | 25 / 30 | fails |
| `topic_history` | 294 | 96.6% | 0.82 [0.70, 0.92] | 0.82 [0.70, 0.92] | 29 / 33 | passes |
| `topic_theory_critique` | 294 | 92.2% | 0.60 [0.44, 0.73] | 0.60 [0.44, 0.73] | 27 / 38 | fails |
| `topic_environment_science` | 294 | 98.6% | 0.87 [0.72, 0.97] | 0.87 [0.72, 0.97] | 17 / 15 | passes |
| `topic_methods` | 294 | 98.0% | 0.74 [0.49, 0.92] | 0.74 [0.49, 0.92] | 13 / 11 | passes, interval below 0.70 |
| `topic_other` | 294 | 96.9% | -0.01 [-0.02, -0.01] | 0.00 [0.00, 0.00] | 0 / 9 | not validated (fewer than 5 gold positives); the code's label: fails |
| `topic_not_communication` | 294 | 97.3% | 0.32 [-0.02, 0.66] | 0.33 [0.00, 0.66] | 2 / 10 | not validated (fewer than 5 gold positives); the code's label: fails |

**The tally:** 20 tags pass; 9 pass with the interval's lower end under 0.70; 6 fail; 3 are not
validated; 2 are diagnostic. All three main variables pass: `primary_topic` 0.77 [0.72, 0.82],
`empirical` 0.84 and `primary_method` 0.79. No work breaks a rule.

**The few-positives rule, as written and as computed.** The plan says a flag or topic "marked
present on fewer than 5 works, by either side" is not validated, and that "on the gold codes
this already covers `method_other` (2 works) and the topics `not_communication` (2) and
`other` (0)". `commatlas score` counts instead the works on which either side marked it
present, so the model's own marks (9 to 11 works) lifted these three past 5, and it labels them
"fails". By the plan's text they are "not validated". The figures are the same either way, and
either way the three are not released as they are. The code is unchanged and the gold set was
not scored again; which reading stands is for the maintainer.

**Proposals for the tags that fail** (for the maintainer and the planner; no prompt change and
no new call). A merge is scored again on the same gold codes, mapped to the merged categories,
once it is decided (`results/gold_v2_failing_tags.json` has the counts behind these):
1. **`method_computational`** (0.69 [0.38, 0.91]; 12 gold positives, 8 model): the model missed
   5 of the 12, and on 3 of them it marked `method_secondary_archival`. (a) Merge it with
   `method_secondary_archival` into one flag for the analysis of existing data or records,
   computational or archival; or (b) drop it.
2. **`method_secondary_archival`** (0.67 [0.50, 0.80]; 29 and 31): 8 works the coders marked and
   the model did not, 10 the other way; on those 10 the coders marked rhetorical/critical
   analysis (3), case study (3) and computational (2). (a) The merge in item 1; or (b) drop it.
3. **`method_case_study`** (0.66 [0.50, 0.79]; 31 and 32): 9 one way, 10 the other; on the 10 the
   coders marked rhetorical/critical analysis (5), interviews (3) and ethnography (2). (a) Drop
   it; or (b) merge it with `method_ethnography_observation` (which passes, interval below
   0.70) into one flag for case studies and fieldwork.
4. **`topic_media_effects`** (0.65 [0.47, 0.80]; 19 and 31): the model marks it on 14 works the
   coders did not (they marked technology on 7, health on 4, strategic on 4). Drop it: no
   neighbouring topic takes its place.
5. **`topic_global`** (0.62 [0.45, 0.76]; 25 and 30): 7 one way, 12 the other. (a) Drop it; or
   (b) merge it with `topic_intercultural_intergroup` (which passes, interval below 0.70); on 2
   of the 7 works the model missed, it marked intercultural.
6. **`topic_theory_critique`** (0.60 [0.44, 0.73]; 27 and 38): the model marks it on 17 works the
   coders did not (they marked identity on 5, visual and film on 5, rhetoric on 4). (a) Drop
   it; or (b) merge it with `topic_rhetoric` (which passes, interval below 0.70).
7. **Not validated:** `method_other` (2 and 11), `topic_other` (0 and 9) and
   `topic_not_communication` (2 and 10). Drop them as released flag and topics.
   `not_communication` stays a code of `primary_topic`, which passes.

### The population's budget (2026-11-25), for the maintainer
From the gold batch's measured tokens (`data/evidence/population_budget_2026-11-25.json`);
nothing of the population was sent. The 189,516 works have a mean unit of 1,219 characters
(the gold works 1,210).
- **The batches.** A gold request is 55,418 bytes on average (54,436 to 58,900), so reliacode's
  240 MiB split puts 4,541 such requests in one batch. Counted exactly for every population work
  (mean 55,430 bytes, largest 80,559), the population takes 42 batches in one run, or 57 in
  slices of 10,000 (3 a slice).
- **The cost of the first asks, with the measured second asks (0.34%) and the warm-ups:**

| Case | Per work | Population |
|---|---|---|
| The gold batch's hit rate (294 of 294 read the 1h cache) | $0.00025 | **$47.35** |
| 98% (the high end of the batch page's range) | $0.00028 | $53.45 |
| 30% (the low end) | $0.00138 | $260.98 |
| No caching | $0.00101 | $191.91 |
| The worst case: every request a 1h write | $0.00186 | $352.54 |

  With the 1h cache, a hit rate under about 53% costs more than no caching. A total of $100
  holds while the hit rate stays above about 83%.
- **The plan in slices** (S4e): 19 slices of about 10,000 works (the last 9,516), in id order.
  - Each slice is its own run, with its own run id, state file and ledger.
  - Each has a cost limit at its worst case, about $26 to $28. That is the reserve reliacode
    keeps back for a round (every request as large as the slice's longest call, all a 1h
    write), not the spend, which is about $2.50 a slice.
  - A warm-up comes before each round.
  - After each slice, the projected total is the cost per work measured so far times 189,516.
    The run stops and asks if the projection passes the cap the maintainer approves.
- **The gold works inside the population run.** All 294 are in the population (10 to 23 a
  slice). They are tagged again there and compared with this gold run, as the plan's
  repeatability check (step 5).
- **Beside the maintainer's $200 monthly Claude credit:** expected about $47 to $53; the
  worst case is $353.

## 0a. The one-call-per-work pilot (2026-11-25): the set-up, fixed before the runs
**The recipe.** `commatlas tag --recipe per_unit` uses reliacode's `recipe="per_unit"`
(reliacode commit `c69b4e8`). Each work is one call for all 16 variables, and the answer is
one JSON object with a code for each. The codebook's cross-variable rules are stated in the
prompt and checked in the answer:
- a broken rule, or an answer that cannot be used, is asked again once;
- if the last answer still breaks a rule, the variables it names are missing, with the reason.

The rules are the seven sentences of `coding.RULE_SENTENCES`, in codebook 1.0's own words.
Their checks are exactly those of `coding.rule_problems`, which `coding check` applies to the
coders' sheets; no rule is new:
1. secondary_topic_1 must differ from primary_topic. Code none when there is no further topic.
2. secondary_topic_2 must differ from primary_topic and from secondary_topic_1. Code none when
   there is no third topic.
3. Code secondary_topic_2 only when secondary_topic_1 is not none.
4. When primary_topic is not_communication, code both secondary topics as none.
5. Code primary_method as theoretical if and only if empirical is not_empirical.
6. Code primary_method as mixed_methods only when at least two method flags are present.
7. When primary_method is not theoretical or mixed_methods, code one of the methods whose flag
   is present: the one that produces the main findings.

The unit prompt (version 1) with these rules has the hash
`sha256:68379604128b1d8d678aa4a4aeaf0efe8278ff8a58969067cfee7f849b66aaea`. A test pins it.

**The candidates.** Each runs twice, with two workers, `max_tokens` 4,000 (every answer cut
off by the limit is counted), strict `json_schema` output, and its key loaded by name in the
run's own process:

| | Claude Haiku 5.5 | gpt-oss-120b |
|---|---|---|
| Model | `claude-haiku-5-5` | `openai/gpt-oss-120b` (Apache-2.0) |
| Endpoint | Anthropic's OpenAI-compatible endpoint | OpenRouter (`https://openrouter.ai/api/v1`), one provider: Parasail |
| Temperature | not sent: the model refuses it | not sent, so the provider's default applies |
| Thinking or reasoning | no `thinking` field (the model's default: adaptive thinking) | `"reasoning": {"effort": "low"}`, the field OpenRouter's reasoning documentation names |
| Seed | not sent | 1 for run a, 2 for run b. The provider lists `seed`; OpenRouter says "Determinism is not guaranteed for some models" |
| Prices, per million tokens (read 2026-11-25) | $0.10 in, $0.50 out | $0.10 in, $0.75 out, $0.055 cached input |
| Budget | $1, held by reliacode's ledger | $1, held by reliacode's ledger |

**gpt-oss's temperature changes from the earlier plan.** The plan above said "temperature 0".
The pilot leaves the field out instead, because OpenAI's gpt-oss README, under "Recommended
Sampling Parameters", says: "We recommend sampling with `temperature=1.0` and `top_p=1.0`." The
two runs measure how far the model agrees with itself.

**The provider, chosen by reading, not by trying (read on 2026-11-25).** OpenRouter lists 23
endpoints for gpt-oss-120b. The sources were its endpoint and provider listings
(`/api/v1/models/openai/gpt-oss-120b/endpoints`, `/api/v1/providers`, and the
zero-data-retention list `/api/v1/endpoints/zdr`), kept as
`data/evidence/openrouter_gpt-oss-120b_endpoints_2026-11-25.json`, and its documentation. The endpoint had to
meet five conditions:
- **Who it is:** not a company on the Texas prohibited-technology list (DIR, "Last Updated
  February 4, 2026"), nor an affiliate of one.
- **Its data terms:** it neither stores nor trains on prompts.
- **What it accepts:** `json_schema` structured output and the reasoning setting.
- **Precision:** the released precision, where the listing gives one. The weights were
  "post-trained with MXFP4 quantization of the MoE weights", listed as `fp4`.
- **Prices:** listed per million tokens.

**Parasail's `parasail/fp4` endpoint meets all five:**
- **Who it is:** Parasail, Inc., of San Mateo, California. The listing gives its headquarters
  as US, and the Texas list does not name it.
- **Its data terms:**
  - its privacy policy (8 September 2026) says "We do not store or log any personal data you
    send as Input" to the serverless service, and "We will not use your Input, or your Output
    ... to train our own models";
  - its terms (10 November 2025) keep serverless inputs only "for the time it takes to
    generate Output and deliver that Output";
  - OpenRouter lists the endpoint as zero data retention, with no safety retention.
- **What it accepts:** `structured_outputs`, `response_format`, `reasoning` and `seed`.
- **Precision:** `fp4`.
- **Context:** 131,072 tokens.

**The others were left out:**
- Near AI is cheaper, but its own terms give no retention period for inference prompts.
- BaseTen does not take a seed.
- DeepInfra and Crusoe serve bf16.
- Groq, Together, Fireworks, SambaNova, Google, Amazon Bedrock and DigitalOcean list no
  precision.
- CoreWeave was degraded.
- SiliconFlow is not on the zero-data-retention list.

**The routing sent with every request,** and recorded in every ledger line:

```json
{"provider": {"only": ["parasail/fp4"], "allow_fallbacks": false, "require_parameters": true,
              "data_collection": "deny", "zdr": true, "quantizations": ["fp4"]},
 "reasoning": {"effort": "low"}}
```

What each field does:
- `only` with `allow_fallbacks: false` keeps every call on the one endpoint.
- `require_parameters` refuses a provider that lacks a requested parameter.
- `data_collection: "deny"` uses "only providers which do not collect user data".
- `zdr` restricts routing "to only ZDR (Zero Data Retention) endpoints".

The run also counts the provider named in each answer, so the record shows who served every
call.

**OpenRouter's own terms.** Its privacy policy (last updated 31 August 2026) says "OpenRouter
does not use your Inputs or Outputs for model training". The pages read do not say whether its
own prompt logging is off by default. That is an account setting
(openrouter.ai/settings/privacy), which the maintainer checks.

## 0b. The one-call-per-work pilot: the results (2026-11-25)
**What ran.** Four runs coded the 29 pilot works with one call per work:
- `claude-haiku-5-5`, runs a and b;
- `openai/gpt-oss-120b` on Parasail, runs a and b.

Every run coded all 464 cells, with no missing code, no refused work, no failed call and no
answer cut off by the 4,000-token limit. The scores are in
`results/pilot_v1_unit_development_scores.json`. These are development figures: 29 works,
coded under codebook 0.2.

| Tag (% agree / alpha) | Haiku a | Haiku b | gpt-oss a | gpt-oss b | Haiku a, one call per variable | Haiku b, one call per variable | Haiku a vs b | gpt-oss a vs b |
|---|---|---|---|---|---|---|---|---|
| `primary_topic` | 86% / 0.85 | 86% / 0.85 | 59% / 0.56 | 59% / 0.56 | 86% / 0.85 | 86% / 0.85 | 100% / 1.00 | 86% / 0.85 |
| `empirical` | 97% / 0.91 | 93% / 0.83 | 79% / 0.49 | 83% / 0.59 | 97% / 0.91 | 93% / 0.83 | 97% / 0.92 | 97% / 0.92 |
| `primary_method` | 93% / 0.92 | 90% / 0.88 | 69% / 0.63 | 72% / 0.67 | 90% / 0.88 | 90% / 0.88 | 97% / 0.96 | 90% / 0.87 |
| `method_survey` | 100% / 1.00 | 100% / 1.00 | 97% / 0.91 | 100% / 1.00 | 97% / 0.91 | 97% / 0.91 | 100% / 1.00 | 97% / 0.91 |
| `method_secondary_archival` | 90% / 0.52 | 90% / 0.52 | 79% / 0.29 | 86% / 0.53 | 72% / 0.26 | 79% / 0.44 | 100% / under 5 positives | 93% / 0.76 |
| `method_rhetorical_critical_textual` | 97% / under 5 positives | 100% / under 5 positives | 86% / 0.27 | 86% / 0.27 | 76% / 0.38 | 72% / 0.32 | 97% / under 5 positives | 100% / under 5 positives |
| `secondary_topic_1` (diagnostic) | 55% / 0.48 | 52% / 0.44 | 45% / 0.26 | 48% / 0.29 | 45% / 0.37 | 48% / 0.40 | 72% / 0.69 | 69% / 0.53 |
| `secondary_topic_2` (diagnostic) | 59% / 0.32 | 55% / 0.28 | 72% / 0.04 | 76% / −0.06 | 48% / 0.20 | 45% / 0.20 | 79% / 0.73 | 93% / −0.01 |
| `topic_political` | 93% / 0.79 | 93% / 0.79 | 93% / 0.79 | 93% / 0.79 | 90% / 0.67 | 93% / 0.76 | 93% / 0.81 | 100% / 1.00 |
| `topic_technology` | 90% / 0.77 | 90% / 0.77 | 83% / 0.51 | 86% / 0.63 | 90% / 0.75 | 90% / 0.75 | 100% / 1.00 | 97% / 0.89 |
| `topic_visual_film` | 97% / 0.89 | 97% / 0.89 | 100% / 1.00 | 93% / 0.71 | 97% / 0.87 | 90% / 0.67 | 100% / 1.00 | 93% / 0.71 |
| `topic_industries_policy` | 100% / 1.00 | 100% / 1.00 | 93% / 0.71 | 93% / 0.71 | 100% / 1.00 | 100% / 1.00 | 100% / 1.00 | 100% / under 5 positives |
| Works breaking a rule | 0 of 29 | 0 of 29 | 0 of 29 | 0 of 29 | 13 of 29 | 16 of 29 | | |
| Second asks | 0 | 0 | 0 | 1 (rule 5, fixed by the second answer) | 0 | 0 | | |

How to read it:
- **The two right-hand columns** are each model's two runs against each other.
- **The "one call per variable" columns** are the first pilot's Haiku runs (section 0).
- **The other flags and topics** have fewer than 5 positives in 29 works (all figures:
  the JSON).

**The rule, applied** (`commatlas score --champion … --challenger …`):

| Condition | Haiku (a, b) | gpt-oss (a, b) | Holds? |
|---|---|---|---|
| 1. `primary_topic` matches, mean | 25, 25 (25.0) | 17, 17 (17.0) | no: 8 below, the rule allows 2 |
| 1. `primary_method` matches, mean | 27, 26 (26.5) | 20, 21 (20.5) | no: 6 below |
| 2. Works breaking a rule, mean | 0, 0 (0) | 0, 0 (0) | yes |
| 3. Runs agree, `primary_topic` | 29 of 29 | 25 of 29 (86%) | no: the rule asks 27 |
| 3. Runs agree, `primary_method` | 28 of 29 | 26 of 29 (90%, 89.7% exactly) | no |

**Haiku is the choice.**

**What one call per work changed for Haiku:**
- **The main variables** are as good as before or better: `primary_method` matched 27 and 26
  works, against 26 and 26.
- **No work breaks a rule,** against 13 and 16 with one call per variable. The model now sees
  its own primary topic, and no answer needed a second ask.
- **The secondary topics** rose, from 0.37–0.40 to 0.44–0.48 (first) and from 0.20 to
  0.28–0.32 (second). They stay diagnostic.
- **The weak method flags** rose too: `method_secondary_archival` went from 0.26–0.44 to 0.52.

**Tokens, cost and time,** as measured, per work:

| | Haiku a | Haiku b | gpt-oss a | gpt-oss b |
|---|---|---|---|---|
| Calls | 29 | 29 | 29 | 30 |
| Input tokens a work | 17,412 | 17,412 | 9,818 | 10,170 |
| Output tokens a work | 569 | 578 | 296 | 305 |
| Of which reasoning | not reported (the endpoint leaves the field empty) | not reported | 148 | 151 |
| Prompt tokens read from the provider's cache | none reported | none reported | 267,072 of 284,718 | 294,384 of 294,916 |
| Cost by the ledger (list prices, no cache discount) | $0.0587 | $0.0589 | $0.0349 | $0.0361 |
| Time, 2 workers | 49 s | 48 s | 52 s | 41 s |

Notes on the table:
- **The unit prompt** is the shared prefix of every call. A least-squares fit of each call's
  prompt tokens on its text's length gives 16,937 tokens for Haiku and 9,526 for gpt-oss.
- **Every gpt-oss answer** was served by Parasail, the one provider named. The record counts
  the provider in each answer: 29 of 29 in run a, and 30 of 30 in run b.

**Estimates for the population (189,516 works).** They use the measured tokens, with the input
at the population's mean unit length (1,219 characters, against the pilot's 1,438) and the
prices read on 2026-11-25:

| Recipe | Estimate |
|---|---|
| Haiku through Anthropic's native API, Message Batches, the unit prompt read from the cache on every call | about $47 |
| The same, with batches but no caching | about $191 |
| The same, if every request writes the cache and none reads it (the worst case for a 5-minute cache) | about $232 |
| Haiku as run here (the OpenAI-compatible endpoint: no caching, no batches) | about $383 |
| gpt-oss-120b on Parasail, with the cached share measured here (97%) | about $149 |
| gpt-oss-120b on Parasail, no caching | about $231 |

- **The tokens.** Haiku is about 3.3 billion input and 109 million output tokens; gpt-oss is
  1.9 billion and 57 million.
- **Cache hits in a batch** are best effort, so Haiku's native cost lies between the first two
  rows. The first pilot's per-variable recipe was about $770 as run.

## 0. The pilot (2026-11-24): 29 works, one call per variable
**What ran.** Each candidate coded the 29 pilot works, the development set. That is 464 calls
each, one per variable, as reliacode's `code()` does it. The codes were scored with
`commatlas score` against the pilot's codes (`results/pilot_v1_development_scores.json`).

**How to read them.** These are development figures only:
- the pilot was coded under codebook v0.2;
- with 29 works, most flags and topics have fewer than 5 positives, so they are "not
  validated".

**The candidates:**

| Candidate | Weights or id | Where it ran |
|---|---|---|
| Qwen3-4B | `Qwen/Qwen3-4B-Instruct-2507` at commit `cdbee75f17c0…`, fp16 | Kaggle T4 x2 with vLLM 0.34.0, data parallel |
| Qwen3-30B-A3B | `JunHowie/Qwen3-30B-A3B-Instruct-2507-GPTQ-Int4` at commit `549c70c676d1…` | Kaggle T4 x2, tensor parallel |
| Haiku 5.5 | `claude-haiku-5-5` | Anthropic's OpenAI-compatible endpoint, from the maintainer's machine |

How each was set up:
- **Qwen3-30B-A3B** is a **third-party GPTQ 4-bit build** of Qwen's model; Qwen publishes only
  an FP8 build, which a T4 cannot run.
- **The two open models** ran at temperature 0 with seed 0.
- **Haiku** refuses `temperature` ("deprecated for this model"), so neither temperature nor
  seed was sent, and it sampled by its default. It was run twice under the same recipe (runs a
  and b).

| Tag (% agree / alpha) | Qwen3-4B | Qwen3-30B-A3B | Haiku, run a | Haiku, run b | Haiku a vs b |
|---|---|---|---|---|---|
| `primary_topic` | 59% / 0.55 | 62% / 0.59 | 86% / 0.85 | 86% / 0.85 | 100% / 1.00 |
| `empirical` | 90% / 0.71 | 83% / 0.59 | 97% / 0.91 | 93% / 0.83 | 97% / 0.92 |
| `primary_method` | 66% / 0.60 | 66% / 0.60 | 90% / 0.88 | 90% / 0.88 | 100% / 1.00 |
| `method_survey` | 93% / 0.81 | 93% / 0.81 | 97% / 0.91 | 97% / 0.91 | 100% / 1.00 |
| `secondary_topic_1` (diagnostic) | 21% / 0.11 | 7% / −0.02 | 45% / 0.37 | 48% / 0.40 | 76% / 0.73 |
| Topics with an alpha (political, technology, visual_film, industries_policy) | 0.27 to 0.56 | 0.45 to 0.79 | 0.67 to 1.00 | 0.67 to 1.00 | 0.76 to 1.00 |
| Works breaking a cross-variable rule | 26 of 29 | 29 of 29 | 13 of 29 | 16 of 29 | |
| Unusable answers, refused units, failed calls | 0, 0, 0 | 0, 0, 0 | 0, 0, 0 | 0, 0, 0 | |

**Paired counts.** For each pair, the cells where only the first candidate matches the pilot
codes, and those where only the second does:

| Pair | Only the first | Only the second |
|---|---|---|
| Qwen3-4B, Haiku run a | 26 | 56 |
| Qwen3-30B-A3B, Haiku run a | 11 | 88 |
| Qwen3-4B, Qwen3-30B-A3B | 67 | 20 |

**The rule breaks** come from asking one variable a call. A secondary topic often repeats the
primary topic, because the model cannot see the primary topic it gave.

### 0.1 Measured costs and rates
**The open models on Kaggle T4 x2:**
- **Rate:** 2.8 to 3.2 calls a second with 32 calls in flight; a median call of 8 s.
- **The server:** vLLM's prompt throughput was about 500 to 1,700 tokens a second, with 70% to
  77% of tokens found in the prefix cache.
- **Tokens:** 529,944 input tokens a run, as measured beforehand, and 3,680 output tokens.
- **Memory:** about 13.1 of 15.4 GB a GPU.
- **The population, one call per variable:** about 270 to 300 GPU hours, nine to ten weeks
  of a 30-hour weekly quota.
- **One call per work** is roughly 20 to 60 GPU hours. That is an estimate; the recipe has not
  run on T4.

**Haiku 5.5:**
- **Tokens:** 932,761 input tokens a run, about 2,010 a call, which is 1.76 times Qwen3's count.
  Output was 47,990 and 51,333 tokens, about 105 a call where the answer alone is about 9,
  likely thinking.
- **Cost:** $0.117 and $0.119 a run.
- **Rate:** 1.4 calls a second with two calls in flight.
- **The population, as run** (one call per variable, no batch, no cache): about $770, and about
  25 days of synchronous calls.
- **One call per work, with prompt caching, through the Message Batches API:** roughly $35 to
  $50. The same recipe without batches is roughly $70 to $100. Both are estimates from these
  token counts; the next pilot measures them.

### 0.2 The one-call-per-work recipe (built in reliacode, except the native API)
- **Anthropic's native API**, with prompt caching and the Message Batches API: not built yet.
  It is the next step, since Haiku is the choice.
- **One call per work** for all 16 variables, with the codebook's cross-variable rules stated in
  the prompt and checked in the answer: built in reliacode commit `c69b4e8`, and run in
  sections 0a and 0b.
- **The request fields** (reliacode issue 21): built in the same commit. Temperature is left
  out when a model refuses it, and extra fields such as reasoning are sent and recorded.

The sections below are the options as laid out before the pilot, with the costs estimated then.
The pilot's measured figures above replace their rates and Haiku's token counts.

## 1. What one run asks of a model
`commatlas tag` uses reliacode's `code()`, which asks for **one variable per call**. A work is
therefore 16 calls, each with that variable's system prompt (built from the codebook alone),
then the work's title and abstract.

The counts below were measured with each model's own tokenizer, the public `tokenizer.json` of
its Hugging Face repository. Only aggregates were kept: no text and no id.

| Set | Works | Calls | Input tokens | Input tokens not in the shared system prompt | Output tokens |
|---|---|---|---|---|---|
| Pilot (the development set) | 29 | 464 | 0.53 M | 0.14 M | 3.6 k |
| Gold set (the works both coders coded) | 294 | 4,704 | 5.1 M | 1.1 M | 36 k |
| **Population** (the tagging scope) | **189,516** | **3,032,256** | **3.3 B** | **0.74 B** | **23.5 M** |

How to read the table:
- **The tokenizer.** The figures are Qwen3's. Qwen3.5 and Qwen3.8 count up to 2.4% more, and
  gpt-oss's o200k counts up to 5% more once its longer chat framing is included.
- **The works.** A title and abstract, framed as the user message, is 233 tokens on average
  (median 209, 95th percentile 379, longest 5,846).
- **The system prompts.** The 16 system prompts come to 13,560 tokens together. The three
  topic variables take about 2,400 to 2,700 each, `primary_method` about 1,000, and each
  method flag about 400.
- **The answers.** An answer is `{"code": "..."}`, 7.5 to 8.8 tokens plus an end token, with
  thinking off.
- **Prefix caching.** The system prompt is 79% of the input. A server with prefix caching
  (vLLM, a provider's cached-input price) computes or bills it once per variable rather than
  once per call. `commatlas tag` sends the works of a part one variable at a time, so that the
  cache can work.
- **One call per work** would ask all 16 variables at once. That is 189,516 calls, 1.85 B
  input tokens (of which only 47 M are outside the shared prompt) and 36 M output tokens.
  reliacode cannot do this today (see section 4).

## 2. The candidates

| | **A. Open model on Kaggle** (plan of record) | **B. Claude Haiku** (plan of record, second coder) | **C. Hosted open model** | **D. Local model on the Mac** |
|---|---|---|---|---|
| Model and id | `Qwen/Qwen3-4B-Instruct-2507` (4.0 B parameters, text only, standard attention, no thinking mode) | `claude-haiku-5-5` (released 2026-10-07) | `openai/gpt-oss-20b` (21 B parameters, 3.6 B active) on DeepInfra; or `qwen/qwen3-30b-a3b-instruct-2507` on OpenRouter | `qwen3:4b-instruct-2507-q4_K_M` on Ollama (2.5 GB), the model of A at 4 bits |
| License | Apache-2.0 | Anthropic's commercial terms (not open) | Apache-2.0 (both) | Apache-2.0 |
| Where it runs | Kaggle T4 x2, vLLM's OpenAI-compatible server inside the kernel: fp16, one server per GPU | Anthropic's API through its OpenAI-compatible endpoint (what `code()` can use today). Also possible: the Message Batches API (not built), or the Kaggle Model Proxy | The provider's OpenAI-compatible endpoint | Ollama's OpenAI-compatible endpoint on the M3 Pro with 18 GB |
| Do the abstracts leave the machine? | Yes, to Kaggle, as a private dataset that the kernel reads | Yes, to Anthropic (and to Kaggle through the proxy) | Yes, to the provider | **No** |
| Cost: pilot / gold / population | $0 / $0 / $0 (GPU quota only) | Standard price: $0.05 to $0.07 / $0.52 to $0.68 / **$339 to $441**. Batch: $0.03 / $0.26 to $0.34 / $170 to $221 | gpt-oss-20b: $0.02 to $0.03 / $0.17 to $0.30 / **$107 to $192** ($69 with cached input). Qwen3-30B-A3B: $0.05 / $0.52 / $339 | $0 |
| Time (population) | Not measured. About 12 to 48 GPU hours with prefix caching, 48 to 190 without (see section 3) | A synchronous run of 3 million calls takes days at the API's rate limits. A batch is at most 100,000 requests, so the population is about 31 batches | Limited by the provider's rate limits; not measured | Weeks to months; for the pilot only |
| Calls | 3,032,256 (one per work and variable) | the same | the same | the same |
| How the id is pinned for the monthly update | The Hugging Face repository at a commit (`--revision`), served under a name that carries it (`--served-model-name`), with the vLLM version pinned in the kernel | The model id, and the `model_returned` that every row records. Whether `claude-haiku-5-5` is a dated snapshot or an alias is to be checked | The provider's model name only: the weights' revision and precision are the provider's, so pin the provider (OpenRouter can route to several) | The Ollama tag and its digest |

Notes on the rows:
- **A.**
  - **Why this model.** Among Apache-2.0 models it is the safest fit for a Turing GPU (compute
    capability 7.5; no bf16 and no FP8). Its 8 GB of fp16 weights fit one 16 GB T4, so the two
    GPUs run two servers side by side.
  - **The Qwen3.5 to Qwen3.8 models are also Apache-2.0, but riskier here.** They are
    vision-language models with hybrid (Gated DeltaNet) attention, their thinking is on by
    default, and their cards say nothing about Turing.
  - **gpt-oss on a T4 is not documented by vLLM.** Its weights are MXFP4, and vLLM says
    "Turing does not support Marlin MXFP4".
  - **A larger fallback** is `Qwen/Qwen3-30B-A3B-Instruct-2507` at 4 bits across both GPUs.
    Its 3.3 B active parameters cost about as much per token as the 4 B model, but it fills
    both GPUs as one server.
- **B.**
  - **Prices.** Haiku 5.5 is $0.10 a million input tokens and $0.50 a million output tokens.
    The Message Batches API halves both, with most batches done within an hour and an expiry
    at 24 hours. Cached input is read at $0.01 a million.
  - **No caching or batches through the compatibility layer.** Anthropic's OpenAI-compatible
    endpoint does not support prompt caching, and its page does not mention batches. It is
    also "not considered a long-term or production-ready solution". A batch with caching (an
    estimated $60 to $220 for the population, since cache hits in a batch are best-effort)
    needs a batch path in reliacode or a separate batch script.
  - **The token counts are not measured.** Claude's tokenizer is not public, and the free
    token-counting endpoint needs an API key, which was not used. The range runs from Qwen3's
    count to 1.3 times it, since Anthropic says Haiku 5.5 counts about 30% more tokens than
    Haiku 4.5.
  - **Thinking.** Haiku 5.5 thinks by default, and thinking is billed as output. It must be
    off (see section 4).
  - **Data terms.** Anthropic does not use API data for training without permission. The
    Batch API keeps data for 29 days.
- **C.**
  - **Pricing.** DeepInfra prices gpt-oss-20b at $0.03 in and $0.14 out (cached input
    $0.015). OpenRouter prices it at $0.03 and $0.13.
  - **Reasoning.** gpt-oss always reasons: even at low effort it writes analysis tokens before
    its answer. Their number is not measured, so the range allows 0 to 200 output tokens a
    call.
  - **Qwen3-30B-A3B-Instruct-2507** costs more on input ($0.10), but it is the same family as
    A, without a thinking mode.
  - **Groq's free tier** allows 1,000 requests a day: about 5 days for the gold set and years
    for the population.
- **D: the memory lessons of the DebunkWatch runs (2026-11-22 to 23, same Mac).**
  - **What happened.** Ollama's MLX runner grew by about 40 MB a request, from 8.7 GiB at load
    to 16.8 GiB after 199 requests. macOS then logged memory pressure and the Mac panicked.
  - **What a local run therefore needs:**
    - one loaded model and one request at a time (`OLLAMA_NUM_PARALLEL=1`,
      `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_KEEP_ALIVE=2m`)
    - a context length fixed on the server (`OLLAMA_CONTEXT_LENGTH`), since the OpenAI
      endpoint ignores a per-request `num_ctx`
    - a check of free memory before each request, with a 20% to 30% floor
    - a planned unload of the model every 50 requests
    - the editor closed during the run
  - **Not yet in `commatlas tag`.** None of this guard is built into the command. A local run
    is for the pilot's 464 calls, under watch.

## 3. Kaggle's free GPU hours
- **The quota.** Kaggle's documentation pages on GPU quota (kaggle.com/docs/notebooks,
  kaggle.com/docs/efficient-gpu-usage) return an empty page to a script, so their figures were
  not read. The workspace plans on **about 30 GPU hours a week** on T4 x2. The maintainer
  should read the current figure on his Kaggle account, with the maximum session length.
- **The arithmetic.** A run's time is about (input tokens computed ÷ prefill rate) + (output
  tokens ÷ decode rate). The rates below are assumptions for both T4s together, not
  measurements. The pilot measures the real ones in minutes, on 464 calls.

| Assumed rates (prefill / decode, tokens a second) | Population, prefix caching on | Population, no caching | Gold set | One call per work, caching on |
|---|---|---|---|---|
| 5,000 / 1,000 | 48 h | 191 h | under 0.3 h | 12.5 h |
| 10,000 / 2,000 | 24 h | 95 h | under 0.2 h | 6.2 h |
| 20,000 / 4,000 | 12 h | 48 h | under 0.1 h | 3.1 h |

- **What the quota allows.**
  - **With prefix caching** (vLLM's automatic prefix caching, on by default in recent
    versions), the population takes **about half a week to two weeks** of a 30-hour quota.
  - **Without it**, the population takes **two to six weeks**.
  - **The gold set and the pilot** take minutes.
  - **A monthly update** tags about 850 new works (13,600 calls), which is minutes.

## 4. The cheapest option that meets the roadmap, and the questions it raises
**The cheapest option is A with B on the gold set only.**
- **The released tags.** `Qwen/Qwen3-4B-Instruct-2507` on Kaggle T4 x2 with vLLM, for **$0**
  and about half a week to two weeks of GPU quota.
- **The second coder.** Claude Haiku 5.5 on the gold set's 294 works only, for agreement:
  **$0.52 to $0.68** at the standard price. The Kaggle Model Proxy's free quota could cover
  it instead: $10 a day and $100 a month when the workspace last read it, on 2026-11-12.

**Why it meets the roadmap:**
- the released tags come from an Apache-2.0 model, as the workspace requires for published
  outputs;
- each tag is scored against the gold standard before release (see
  [validation-plan.md](validation-plan.md));
- the model id is pinned by its repository commit;
- the monthly update costs minutes.

**What it does not settle:** whether a 4 B model reaches alpha 0.70 on every tag. Only the
gold set can tell, and it is scored once. If a tag falls short, the choices are the 30B-A3B
fallback on the same GPUs (decided before the gold set is scored, on the pilot), or
dropping or merging the tag, as the roadmap says.

**The questions it raises:**
1. **One call per variable or one per work?** reliacode's `code()` asks one variable a call,
   which repeats the system prompt 16 times a work.
   - One call per work would need a new prompt recipe in reliacode. It would cut the Kaggle
     time about fourfold (3 to 12 h), and a hosted run's cost by about 40% to 50%.
   - The prompt is frozen before the gold set is scored, so this must be decided before the
     pilot.
2. **Thinking.** reliacode's `OpenAICompatibleBackend` sends no extra request fields, so it
   cannot turn thinking off (`chat_template_kwargs`, `reasoning_effort`, Anthropic's
   `thinking`).
   - Option A avoids the problem: its model has no thinking mode.
   - Haiku 5.5 and the Qwen3.5 to 3.8 models need a server-side default or a reliacode change.
     The answer check does strip a `<think>` block, but thinking costs output tokens and time.
3. **The abstracts on Kaggle.** A run on Kaggle needs the population's titles and abstracts in
   a private Kaggle dataset. Is that upload covered by the publishing gate (`RELEASE_APPROVED`),
   or is it a private working copy the maintainer uploads himself?
4. **The quota.** The current weekly GPU hours and the session length, read on the account.
5. **Haiku's role.** On the gold set only (the plan of record's agreement), or on the whole
   population as a second set of tags ($170 to $441)?
6. **Haiku's path.** The OpenAI-compatible endpoint works with `code()` today, at the
   standard price. A batch with caching would halve the price or better, but needs new code.
   A batch path also matters for a population run.

## 5. Sources (read on 2026-11-24)
- **The token counts:**
  - `data/evidence/tagging_token_lengths_2026-11-24.json`: aggregates per tokenizer, set and
    variable.
  - `data/evidence/tagging_costs_2026-11-24.json`: the costs and hours above.
  - How they were made: a script run outside the project, with its own Python environment
    (`tokenizers` 0.22.1 and pyarrow), over `data/interim/works.parquet`. The tokenizers were
    the public `tokenizer.json` files of `Qwen/Qwen3-4B-Instruct-2507`, `Qwen/Qwen3.5-9B`,
    `Qwen/Qwen3.8-27B` and `openai/gpt-oss-20b`. The system prompts are reliacode's
    `build_prompt` for codebook 1.0 (`sha256:3741e213…08616d8a`).
- **Anthropic.** platform.claude.com/docs: about-claude/pricing, models/haiku-5-5,
  build-with-claude/batch-processing, build-with-claude/prompt-caching,
  manage-claude/api-and-data-retention, and the OpenAI SDK compatibility page.
- **OpenRouter.** openrouter.ai/api/v1/models, the public listing.
- **DeepInfra.** deepinfra.com/pricing and its model pages.
- **Groq.** console.groq.com/docs/models, /docs/rate-limits and /docs/batch.
- **Hugging Face.** The model cards and the API's license fields of the repositories named
  above. vLLM: docs.vllm.ai, the GPU installation and quantization pages.
- **Ollama.** ollama.com/library: qwen3, qwen3.5, gpt-oss.
- **Not read, because they returned an empty page to a script:**
  kaggle.com/docs/notebooks and kaggle.com/docs/efficient-gpu-usage. The maintainer reads them
  in a browser. The Kaggle Model Proxy's quota is the workspace's note of 2026-11-12.
