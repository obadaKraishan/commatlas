<!-- Title: Support multi-label variables (several codes per unit) -->
## The gap
A variable takes exactly one code per unit. Content analysis often records several:
- every method a study uses
- every frame present in an article
- every actor quoted in a story

Today the only valid form is one two-category nominal variable per option (`present` or
`absent`). That works, but it has costs:
- **Many variables.** The variable count grows with the options (13 for one methods
  question).
- **A lost link.** The codebook no longer says that these variables are one question.
- **Agreement per option only.** Reliability can be measured for each option, but not for
  the set as a whole.
- **Scattered rules.** A rule such as "at least one method" has nowhere to live.

## The proposal
- **A new variable type,** `type: multi`. The categories are written as usual, and a coded
  unit holds a set of codes.
- **Optional bounds:** `min_codes` and `max_codes` (see the issue on optional variables and
  cardinality).
- **Coded data.** A loader helper expands a multi variable into indicator columns
  (`<name>__<code>`, `present` or `absent`), so coding sheets and existing reliability code
  stay flat.
- **Reliability:**
  - per category, alpha on the derived indicator, which is what users compute by hand today
  - optionally, a set-level coefficient, such as Krippendorff's alpha with the MASI distance
    for set-valued data (Passonneau, 2006)
- **The hash.** The type and the bounds are part of the hashed content.

## The use case: CommAtlas
CommAtlas codes the topic and the method of communication research works. Its methods are 13
variables, `method_survey` to `method_other`, each `present` or `absent`, plus a
`primary_method` that must be one of the methods marked present. With multi-label variables
the 13 flags become one variable, and the rule "at least one method for an empirical work"
becomes `min_codes: 1` (with a condition; see the issue on cross-variable rules).

## A minimal example
```yaml
name: example
variables:
  - name: methods
    label: Methods used
    definition: Every method that produces the work's findings.
    type: multi
    min_codes: 1
    categories:
      - code: survey
        definition: Questionnaires or polls of people.
      - code: experiment
        definition: Random assignment of people or units to conditions.
      - code: interviews
        definition: In-depth interviews or focus groups.
```
