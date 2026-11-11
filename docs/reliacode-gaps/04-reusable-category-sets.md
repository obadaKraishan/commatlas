<!-- Title: Reusable category sets: define a list of categories once, use it in several variables -->
## The gap
Several variables often share one list of categories: a main topic and secondary topics, or
the same scale for many items. The format has no way to say so.
- **Repeating the list** is long, and the copies can drift.
- **YAML anchors only partly help.** An alias can repeat a whole list, but a variable that
  adds a category (such as `none`) cannot extend an aliased list, because YAML has no list
  merge. So each category is anchored and listed again, one by one.
- **The link is lost.** The content hash is right, because the aliases are expanded, but
  the codebook no longer records that the variables share their categories.

## The proposal
- **A top-level `category_sets`** mapping, from a name to a list of categories.
- **A variable uses a set** by name, alone or with categories added before or after it.
- **The loader expands the sets,** so validation, the coded data and the reliability code
  see ordinary categories.
- **The hash** covers the expanded categories and the set names, so the shared structure is
  recorded.

## The use case: CommAtlas
CommAtlas has 23 topic categories, used by `primary_topic` and, with an extra `none`, by
`secondary_topic_1` and `secondary_topic_2`. Its YAML anchors every category (`&political`,
then `*political`) and lists all of them three times.

## A minimal example
```yaml
name: example
category_sets:
  topics:
    - {code: political, definition: Communication about politics and public affairs.}
    - {code: health, definition: Communication about health and health care.}
variables:
  - name: primary_topic
    definition: The area the work contributes to most.
    categories:
      - {set: topics}
  - name: secondary_topic_1
    definition: A further topic that the work substantially addresses.
    categories:
      - {code: none, definition: No further topic.}
      - {set: topics}
```
