# Licenses

This page lists the license of each part of CommAtlas, and the license decisions that are
still open. Nothing has been released yet.

## The parts
| Part | License | Notes |
|---|---|---|
| Software (`src/`, `tests/`) | Apache-2.0 | [LICENSE](../LICENSE) and [NOTICE](../NOTICE) |
| OpenAlex metadata in each record | CC0 1.0 | OpenAlex releases all of its data under CC0 |
| The journal list, `data/journals.csv` | CC0 1.0 for CommAtlas's own columns | The SJR quartile and rank come from SCImago (see below) |
| Abstract text | Not CommAtlas's | It belongs to the publisher or the authors; the release follows the abstract policy below |
| CommAtlas tags, the codebook, the reliability table and the data card | CC BY 4.0 | Tags start at S4 |

## Abstracts: D4, decided on 2026-11-11
The public release uses a hybrid of options A and C from the
[data card draft](data-card-draft.md):
- **Shipped with the text (A).** A work's abstract is shipped only when its license is CC BY,
  CC BY-SA, CC0 or public domain. There are no NC or ND licenses in that set.
  - The license is the one OpenAlex gives for the work's best open-access location
    (`best_oa_location.license`), held in the `license_group` column.
  - The normalized table also keeps the primary location's license, so a stricter reading
    can be applied if needed.
- **Not shipped (C).** Every other work ships its OpenAlex id, its metadata and its tags,
  without the abstract. A rebuild script (planned for S5) fetches those abstracts from OpenAlex
  and rebuilds them from the inverted index. It checks each one against the SHA-256 that the
  release ships, so a user can see which abstracts changed after tagging.
- **Kept locally either way.** Abstracts are kept locally for tagging, in
  `data/interim/works.parquet`, which is never committed.
- **What D4 means after the S2 harvest** (351,907 works):
  - **59,471 works (16.9%) are open** by the best open-access location: `cc-by` 55,428,
    `cc-by-sa` 3,019 and `public-domain` 1,024. By the primary location, 56,499 (16.1%) are.
  - **50,468 articles and reviews** have an abstract under an open license, so the release
    could ship that many abstracts.
  - OpenAlex uses no `cc0` string; CC0 appears as `public-domain`.

## The model behind the released tags: D6, **pending** (decided at S4)
The rule is that published outputs come from Apache-2.0 or MIT models unless this file says
otherwise. The decision is made at S4, from reliability against the human gold set. The
default plan:
- **Released tags** come from an Apache-2.0 model, run on Kaggle.
- **Agreement check.** Claude Haiku, through Anthropic's Batch API, codes the same items as a
  second coder, and the agreement between the two is reported. Any spending on this needs the
  maintainer's approval first.
- **Provenance.** Every tag records its provenance, its model name and the model's license.

If the Apache-2.0 model falls short of alpha 0.70 on a tag where Haiku reaches it, S4 chooses
one of two paths:
- drop or merge the tag, as the roadmap's quality rule says, or
- record an exception here, with the model, its terms and the reason.

## SCImago Journal Rank (SJR)
- **What the list takes from SJR.** It includes every journal in SJR's "Communication"
  subject category, from the latest edition (decision D2). For each journal it records the
  edition, the quartile in that category and the rank in that category.
- **The SJR export is not redistributed.** It lives in `data/external/`, which is gitignored.
- **Before the public release,** SCImago's terms for republishing the quartile and rank must
  be checked. If they do not allow it, the released list drops those two columns and keeps the
  rule that chose the journals.
