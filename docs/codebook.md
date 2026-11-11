# The CommAtlas codebook (v0, draft)

**Status:** a draft, written for prompt P15 (S3) on 2026-11-11 with Claude Code. Its provenance
is `llm_drafted`: it has not yet been reviewed by the maintainer. The pilot (step 1 of the
procedure) is meant to revise it.

| | |
|---|---|
| File | [`codebooks/commatlas_v0.yaml`](../codebooks/commatlas_v0.yaml), in reliacode's codebook format |
| Validated with | reliacode at commit `5fc23ba` (`uv run commatlas codebook`) |
| Content hash | `sha256:705c14f3086214456cdea5bbd59363a9174c328d355a981cac56f4b20e3f52be` |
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

## Procedure
1. **Pilot.** Two coders, Obada and the second coder, each code the 30 pilot works on their own
   copy of `data/interim/coding/pilot_v0.csv`, without talking. They then compare, discuss the
   disagreements, and revise this codebook: definitions, decision rules, and categories to
   merge or split. Each revision gets a new version and a new hash.
2. **Gold set.** Both coders code the 300 gold works on their own copies of
   `data/interim/coding/gold_v0.csv`, with the codebook as revised after the pilot.
3. **Reliability.** Krippendorff's alpha per variable (nominal) through reliacode. A variable,
   or a method flag, below alpha 0.70 is dropped or merged (the roadmap's rule). The weights in
   `data/gold/samples_v0.csv` give population estimates (PPI) at S4.

**How to fill a sheet**
- **Columns:** one per variable, filled with a category code from below.
- **`coder`:** your initials.
- **`provenance`:** leave it as `human_written`.
- **`codebook`:** leave it as filled; it gives the codebook name, version and hash.
- **`notes`:** "not communication research", "thin abstract", or the name of an `other`
  method.
- **The rest:** never edit the id, title or abstract columns.

## Topics
**`primary_topic`** is required, with one code. **`secondary_topic_1`** and
**`secondary_topic_2`** take another topic each, or `none`. They are filled in order, and each
must differ from the topic before.

The categories collapse ICA's divisions and interest groups into 22 topics plus `other`. Three
topics extend beyond any ICA unit, and they are marked as such. The ICA names below come from
ICA's public September 2017 newsletter, because icahdq.org refuses scripted requests, plus
later public pages. **Every name must be verified against icahdq.org.** ICA's 2027 submission
system lists 34 units; 33 are named here, so one is still to be identified.

| Code | Topic | ICA units (verify against icahdq.org) |
|---|---|---|
| `political` | Political communication | Political Communication; Activism, Communication and Social Justice |
| `journalism` | Journalism and news | Journalism Studies |
| `media_effects` | Media use, effects and psychology | Mass Communication; Information Systems; Communication Science and Biology |
| `health` | Health communication | Health Communication |
| `interpersonal` | Interpersonal communication | Interpersonal Communication |
| `organizational` | Organizational communication | Organizational Communication |
| `strategic` | Strategic communication | Public Relations (plus advertising and marketing communication) |
| `technology` | Communication technology and digital media | Communication and Technology; Mobile Communication; Human-Machine Communication |
| `intercultural_intergroup` | Intercultural and intergroup communication | Intercultural Communication; Intergroup Communication |
| `identity` | Identity, difference and power | Feminist Scholarship; Ethnicity and Race in Communication; LGBTQ Studies |
| `language_discourse` | Language, discourse and social interaction | Language and Social Interaction (plus translation, interpreting, linguistics) |
| `rhetoric` | Rhetoric and argumentation | *Not an ICA unit* (for the NCA rhetoric journals and others) |
| `education` | Communication education and development | Instructional and Developmental Communication |
| `children_youth` | Children, adolescents and media | Children, Adolescents and the Media |
| `popular_culture` | Popular culture, entertainment, games and sport | Popular Communication; Game Studies; Sports Communication |
| `visual_film` | Visual communication, film and performance | Visual Communication Studies (plus film, cinema, performance) |
| `industries_policy` | Media industries, law and policy | Media Industry Studies; Communication Law and Policy |
| `global` | Global communication and development | Global Communication and Social Change; Public Diplomacy |
| `history` | Communication and media history | Communication History |
| `theory_critique` | Communication theory, philosophy and critique | Philosophy, Theory and Critique |
| `environment_science` | Environmental, science and risk communication | Environmental Communication (plus science communication) |
| `methods` | Research methods and measurement | Computational Methods |
| `other` | Other, or not communication research | |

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
The codebook is valid reliacode, but several of its rules live only in decision-rule text. For
each gap below, the closest valid form is used:

1. **No multi-label variable.** The methods are 13 separate binary variables (`present` or
   `absent`) instead of one variable that allows several codes.
2. **No optional variables or cardinality.** "Up to two secondary topics" is two nominal
   variables with a `none` category. Nothing can mark them optional, or say that
   `secondary_topic_2` needs `secondary_topic_1`.
3. **No constraints across variables.** These are stated as decision rules only, and nothing
   checks them:
   - a secondary topic differs from the primary one
   - `primary_method` is one of the flags marked present
   - `not_empirical` implies `theoretical`
4. **No hierarchy or conditional variables.** Method level 2 depends on level 1, but the format
   holds only flat variables.
5. **No shared category sets.** The three topic variables repeat one category list. YAML
   anchors work, because reliacode expands them, but a whole list cannot be extended (the
   secondary topics add `none`). So each category is anchored and listed again.
6. **No per-category notes or provenance.** There is no field for "verify against icahdq.org",
   for the ICA units a category maps to, or for a category added beyond ICA. These sit inside
   definitions, so verifying a name changes the hash.
7. **No eligibility or scope fields.** English only, articles and reviews only, and an abstract
   required: all of these are free text in `unit_of_analysis` and `instructions`.
8. **No boolean type.** Binary flags are nominal variables with two categories.
9. **Provenance of the codebook itself** is a YAML comment, which is outside the hash. A
   `provenance` field (`llm_drafted…`, reviewer, date) would make it part of the record.
