<!-- Title: Rules across variables, and variables that apply only under a condition -->
## The gap
Decision rules are free text, so reliacode cannot check two kinds of codebook logic:
- **Constraints between variables,** such as "the main method must be one of the methods
  marked present".
- **Conditional, hierarchical coding,** such as "code the method only for empirical works".

Projects end up writing their own checkers, and the rules sit outside the hashed codebook.

## The proposal
A small, declarative vocabulary rather than an expression language, so that every rule can be
validated, hashed and checked on coded data:
- **`applies_when`** on a variable: a condition on other variables' codes. When it is false,
  the variable must be blank (or take a stated code).
- **`constraints`** at the codebook level:
  - `differs`: the codes of these variables differ, except for listed codes such as `none`
  - `implies`: if variable A takes one of these codes, variable B takes one of those
  - `member_of`: the code of A is one of the codes marked in the multi-label variable B
- **A checker,** `check_constraints(codebook, rows)`, that returns violations by unit and
  variable, for coding sheets and model output alike.
- **Reliability for conditional variables.** Report alpha over the units where both coders
  met the condition, next to the alpha of the condition itself.
- **The hash.** Constraints and conditions are part of the hashed content.

## The use case: CommAtlas
CommAtlas checks three rules in its own code today, because the codebook can only state them
in text:
- the secondary topics differ from the main topic and from each other, unless `none`
- `primary_method` is one of the method flags marked `present`
- a `not_empirical` work has `primary_method` `theoretical`

Its methods are also hierarchical: level 1 (empirical or not) and then level 2 (the methods),
in a flat list of variables.

## A minimal example
```yaml
name: example
variables:
  - name: primary_topic
    definition: The main topic.
    categories:
      - {code: political, definition: Politics and public affairs.}
      - {code: health, definition: Health and health care.}
  - name: secondary_topic
    definition: A further topic, if there is one.
    categories:
      - {code: none, definition: No further topic.}
      - {code: political, definition: Politics and public affairs.}
      - {code: health, definition: Health and health care.}
  - name: empirical
    definition: Whether the work analyzes data it collected or assembled.
    categories:
      - {code: empirical, definition: It analyzes data or texts.}
      - {code: not_empirical, definition: Theory, essays or commentary.}
  - name: data_source
    definition: Who collected the data.
    applies_when: {empirical: [empirical]}
    categories:
      - {code: authors, definition: The authors collected the data.}
      - {code: others, definition: Others collected the data.}
  - name: primary_method
    definition: The method behind the main findings.
    categories:
      - {code: survey, definition: Questionnaires or polls.}
      - {code: theoretical, definition: An argument without new data.}
constraints:
  - differs: [primary_topic, secondary_topic]
    except: [none]
  - implies:
      if: {empirical: [not_empirical]}
      then: {primary_method: [theoretical]}
```
