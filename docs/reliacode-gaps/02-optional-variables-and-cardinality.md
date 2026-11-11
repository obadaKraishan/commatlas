<!-- Title: Optional variables, and how many codes a variable takes -->
## The gap
Every variable must be coded for every unit. The format cannot say that a variable may be
left blank, or that a question takes "up to two" answers. The usual workarounds each have a
cost:
- **A `none` category, plus text in the decision rules.** Nothing checks that `none` is used
  consistently.
- **Numbered copies of a variable** (`secondary_topic_1`, `secondary_topic_2`). Nothing
  checks that they are filled in order, or that the second is `none` when the first is.

## The proposal
- **`required: false`** on a variable. A blank cell is then a valid value meaning "not
  applicable", and the codebook says how reliability treats it, with one of two settings:
  - `blank_means: none`, an agreed "nothing here"
  - `blank_means: missing`, left out of the pairable values
- **`min_codes` and `max_codes`** for multi-label variables (see the issue on multi-label
  variables). Together they replace numbered copies.
- **Validation.** A checker reports blanks in required variables, and counts outside the
  bounds, by unit.
- **The hash.** These fields are part of the hashed content.

## The use case: CommAtlas
CommAtlas records a main topic and "up to two secondary topics" as three nominal variables.
The two secondary ones share a `none` category. Two decision rules live only in text and are
checked by CommAtlas's own code:
- `secondary_topic_2` is `none` when `secondary_topic_1` is
- both differ from the main topic

With `required: false` and `max_codes: 2`, the two variables become one.

## A minimal example
```yaml
name: example
variables:
  - name: secondary_topics
    label: Secondary topics
    definition: Further topics that the work substantially addresses.
    type: multi            # see the issue on multi-label variables
    required: false        # a blank cell: no secondary topic
    blank_means: none
    max_codes: 2
    categories:
      - code: political
        definition: Communication about politics and public affairs.
      - code: health
        definition: Communication about health and health care.
```
