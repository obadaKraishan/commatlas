# The CommAtlas codebook (v0.1, draft)

**Status:** a draft, written for prompt P15 (S3) on 2026-11-11 with Claude Code. Its provenance
is `llm_drafted`: it has not yet been reviewed by the maintainer. The pilot is meant to revise
it (see the procedure below).

**Version 0.1 (P18, 2026-11-11)** changes only ICA's unit names. They now follow ICA's 34 units
for ICA 2027, and Science Communication is mapped to `environment_science`. No code, category
or decision rule changed.

| | |
|---|---|
| File | [`codebooks/commatlas_v0.yaml`](../codebooks/commatlas_v0.yaml), in reliacode's codebook format |
| Validated with | reliacode at commit `5fc23ba` (`uv run commatlas codebook`) |
| Content hash | `sha256:998f1f6ebe0c8addc348c0bc8aaabc6d721c5f45599c6f8f9e682242552e6654` (v0.1; v0 was `sha256:705c14f3…f52be`) |
| Variables | 18: the main topic, two secondary topics, empirical or not, the main method, and 13 method flags |

The hash identifies what the codebook says, whatever the YAML layout (reliacode's hash recipe,
version 1). Any change to a definition, rule, example, code or the order of variables and
categories changes it. A test checks that this page records the current hash, and the coding
sheets carry it in a column.

## Unit and scope
- **The unit:** one work's **title and abstract**, as OpenAlex gives them. Coders read
  nothing else: not the full text, not the journal, and not the authors.
- **The works coded in v1 (D9, D10):**
  - articles and reviews
  - in English
  - with an abstract (works without one get no v1 tags)
  - in an included journal with `tag_scope=yes`
  - not excluded in `data/exclusions.csv`

  That is 212,176 works as of 2026-11-11.
- **The tags describe works, never people.** Nothing about an author is recorded or inferred.

## Procedure (P18)
**No gold coding happens before step 4.** The gold set must come from the final population,
so the scope is settled first.

1. **Scope decisions and new journals.**
   - **The low-share review.** The maintainer types decisions into
     `results/low_share_review.csv`, and `commatlas journals apply-review --write` applies them.
   - **The two ISSN-less sources** in `results/source_identity.csv`.
   - **Then:** each new journal is harvested, and `check --deep`, `normalize` and
     `quality --write` are run again.
2. **The pilot.**
   - **Coding.** Both coders code the 30 pilot works on their own sheets, made with
     `commatlas coding sheet --sample pilot --coder XX`. They code independently and do not
     talk about codes.
   - **Checking.** `commatlas coding check FILE` checks each returned sheet.
   - **Discussion.** The coders then compare and discuss their disagreements.
3. **Codebook v1.** The pilot's lessons go into the codebook: definitions, decision rules, and
   categories to merge or split.
   - The maintainer reviews it, and it gets version 1 and a new hash.
   - Its provenance becomes `llm_drafted_human_edited`.
4. **The final gold set.** `commatlas sample-gold --version v1 --force` draws the 300 gold works
   from the final population.
   - **What it writes:** `data/gold/samples_v1.csv`, and blank v1 sheets with the v1 hash.
   - **The pilot.** It also draws a new 30-work pilot; the v0 pilot stays as the record of
     step 2.
   - **The codebook file.** If it is renamed, pass `--codebook codebooks/commatlas_v1.yaml`.
5. **Gold coding.**
   - **Coding.** Both coders code the 300 gold works independently, on sheets made with
     `commatlas coding sheet --sample gold --version v1 --coder XX`.
   - **Checking.** `commatlas coding check FILE --version v1 --complete` checks each.
   - **Reliability (S4).** Krippendorff's alpha per variable (nominal), through reliacode. A
     variable or a method flag below alpha 0.70 is dropped or merged, the roadmap's rule. The
     weights in `data/gold/samples_v1.csv` give population estimates (PPI).

## The coding kit (P18)
The sheets hold titles and abstracts, so they live in `data/interim/coding/` (gitignored) and go
to the coders **as files, by email, never through the repository**.

| Command | What it does |
|---|---|
| `commatlas coding sheet --sample pilot\|gold --coder XX [--version v0]` | Writes `data/interim/coding/<sample>_<version>_<XX>.xlsx`, with the rows and the order of the CSV sheet |
| `commatlas coding check FILE [--version v0] [--complete]` | Checks a returned .xlsx or .csv. It prints problems by work id and variable, never a title, an abstract or a note, and exits 1 when there are problems |
| `commatlas coding guide` | Writes [`docs/share/coder-guide.html`](share/coder-guide.html) from the codebook, and prints [`coder-guide.pdf`](share/coder-guide.pdf) with headless Chrome |
| `commatlas coding csv [--sample …] --force` | Rewrites blank CSV sheets with the current codebook: the same works, in the same order. It never replaces a sheet that holds a code |

**The xlsx sheet**
- **Visible:** `id`, `title`, `abstract`, the 18 variables, and `notes`.
- **Hidden:** `journal` and `year`. Coders see only the unit the codebook defines, the title
  and the abstract, which is also all the model will see. `coder` (prefilled with the
  initials), `provenance` (`human_written`) and `codebook` (name, version and hash) are
  hidden too.
- **Dropdowns.** Each variable has a dropdown of its codes. The codes are on a hidden `codes`
  sheet, and the dropdowns are range validations (`codes!$A$2:$A$24`), not inline lists:
  Excel caps an inline list at 255 characters, and Google Sheets keeps range validations on
  import.
- **Prefill.** The 13 method flags start as `absent`.
- **Layout.** The header row and the id column are frozen, and the title, abstract and notes
  wrap. An `about` sheet names the sample, the coder and the codebook.

**What `coding check` checks**
- **Ids.** Each id is an OpenAlex work id from one sample of the design file, and it appears
  once. No work of that sample is missing.
- **Codes.** Each filled cell is a code of its variable. A blank cell counts as not coded; with
  `--complete` it is a problem too.
- **The cross-variable rules,** which reliacode cannot express yet:
  - the secondary topics differ from the primary topic and from each other, unless `none`
  - `secondary_topic_2` is `none` when `secondary_topic_1` is
  - `primary_method` is one of the flags marked `present`
  - a `not_empirical` work has `primary_method` `theoretical`
- **Bookkeeping.** A coder on every row, `human_written` provenance, and the current
  codebook's name, version and hash.

**How to fill a sheet** (the coder guide says the same, at more length)
- Fill one row at a time, with codes from the dropdowns. Mark every method used as `present`.
- **`notes`:** "not communication research", "thin abstract", the name of an `other` method,
  or any doubt.
- **Never** edit the id, title or abstract cells, or add, delete or reorder rows.
- **Independence.** Do not discuss codes with the other coder until both have finished.

## Topics
**`primary_topic`** is required, with one code. **`secondary_topic_1`** and
**`secondary_topic_2`** take another topic each, or `none`. They are filled in order, and each
must differ from the topic before.

The categories collapse ICA's divisions and interest groups into 22 topics plus `other`. Every
one of ICA's 34 units maps to exactly one topic, and a test checks this. One topic, `rhetoric`,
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
| `media_effects` | Media use, effects and psychology | Mass Communication; Information Systems; Communication Science & Biology (IG) |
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
| `other` | Other, or not communication research | |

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
- **`other`** is for no fit, never for two fits.
- **The work, not the journal,** decides the topic.

## Methods
- **Level 1, `empirical`:**
  - `empirical`: the work analyzes data or texts it collected or assembled. Rhetorical,
    critical and textual analyses of particular texts count, and so do systematic reviews and
    meta-analyses.
  - `not_empirical`: theory, essays, narrative reviews and commentary.
- **Level 2, multi-label:** for each method, `method_<name>` is `present` or `absent`. Mark
  every method that produces findings.
- **`primary_method`:** the method behind the main findings, which must be one of those marked
  present. It is `mixed_methods` when two methods of different kinds are equally central and
  integrated, and `theoretical` for every `not_empirical` work.

| Method (`primary_method` code; flag `method_<code>`) | What counts |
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
| `mixed_methods` | Integrated quantitative and qualitative methods |
| `theoretical` | A theoretical or conceptual argument without new data |
| `other` | Anything else, named in the notes |

## What reliacode's format cannot express yet (for reliacode issues)
The codebook is valid reliacode, but several of its rules live only in decision-rule text, and
`commatlas coding check` enforces some of them. For each gap below, the closest valid form is
used. The issue drafts for reliacode are in [reliacode-gaps/](reliacode-gaps/README.md).

1. **No multi-label variable** (draft 1). The methods are 13 separate binary variables
   (`present` or `absent`) instead of one variable that allows several codes.
2. **No optional variables or cardinality** (draft 2). "Up to two secondary topics" is two
   nominal variables with a `none` category. Nothing can mark them optional, or say that
   `secondary_topic_2` needs `secondary_topic_1`.
3. **No constraints across variables** (draft 3). These are stated as decision rules, and only
   `commatlas coding check` checks them:
   - a secondary topic differs from the primary one
   - `primary_method` is one of the flags marked present
   - `not_empirical` implies `theoretical`
4. **No hierarchy or conditional variables** (draft 3). Method level 2 depends on level 1, but
   the format holds only flat variables.
5. **No shared category sets** (draft 4). The three topic variables repeat one category list.
   YAML anchors work, because reliacode expands them, but a whole list cannot be extended (the
   secondary topics add `none`). So each category is anchored and listed again.
6. **No per-category notes** (draft 5). There is no field for the ICA units a category maps
   to, for where their names come from, or for a category added beyond ICA. These sit inside
   definitions, so renaming a unit changes the hash, as it did for v0.1.
7. **No eligibility or scope fields** (draft 5). English only, articles and reviews only, and
   an abstract required: all of these are free text in `unit_of_analysis` and `instructions`.
8. **The codebook's own provenance** (draft 5) is a YAML comment, which is outside the hash.
   A `provenance` field (`llm_drafted…`, reviewer, date) would make it part of the record.

A boolean type is not requested: a two-category nominal variable covers it (P18).
