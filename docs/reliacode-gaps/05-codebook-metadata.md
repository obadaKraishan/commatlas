<!-- Title: Codebook metadata: provenance, scope and eligibility, and per-category notes -->
## The gap
Three kinds of information about a codebook have no field of their own. So they end up in
comments or inside definitions.
1. **The codebook's provenance.** Who drafted it, whether a language model did, who reviewed
   it, and when. It lives in YAML comments, outside the record and invisible to tools.
2. **Scope and eligibility.** Which units are coded: the languages, the document types,
   whether an abstract is required. It is free text in `unit_of_analysis` and
   `instructions`, so tools cannot use it to filter units or to report it.
3. **Notes on categories and variables,** for maintainers rather than coders:
   - mappings to an external scheme, such as an association's divisions
   - where those names come from
   - a category added beyond that scheme

   These sit inside definitions. So a change to a note, such as renaming an external unit,
   changes the definition and the content hash, although the coding instructions did not
   change.

## The proposal
- **`provenance`** at the codebook level: `status` (for example `human_written`,
  `llm_drafted`, `llm_drafted_human_edited`, `llm_drafted_human_validated`), `drafted_by`,
  `model`, `reviewed_by` and `date`.
- **`eligibility`** at the codebook level: `languages`, `unit_types`, `requires` (fields a
  unit must have), and free-text `notes`.
- **`notes`** on variables and categories, and **`maps_to`** on categories (a scheme, its
  units and a source).
- **What the hash covers.** The content hash keeps covering only what coders see:
  definitions, rules, codes and order. The metadata is validated, and it is hashed
  separately, as a "metadata hash" or part of a "record hash". So a provenance or mapping
  change is visible without looking like a change in the coding instructions.

## The use case: CommAtlas
- **Provenance.** CommAtlas's codebook records its provenance ("llm_drafted, Claude Code with
  Claude Opus 5.5, 2026-11-11, not yet reviewed") in a YAML comment.
- **Scope.** Its scope (English, articles and reviews, an abstract required) is a sentence
  in `unit_of_analysis`.
- **The ICA mappings.** Each topic names the International Communication Association units
  it covers inside its definition. When version 0.1 renamed those units to ICA's 2027 names,
  the content hash changed, although no code, category or decision rule did.

## A minimal example
```yaml
name: example
version: "0.1"
provenance:
  status: llm_drafted
  drafted_by: Claude Code (Claude Opus 5.5)
  date: 2026-11-11
eligibility:
  languages: [en]
  unit_types: [article, review]
  requires: [abstract]
variables:
  - name: primary_topic
    definition: The area of communication research the work contributes to most.
    categories:
      - code: political
        definition: Communication about politics, government and public affairs.
        maps_to:
          - scheme: ICA 2027 divisions and interest groups
            units: [Political Communication, "Activism, Communication & Social Justice"]
        notes: Unit names read from ICA's 2027 calls for papers on 2026-11-11.
      - code: other
        definition: Any other topic.
```
