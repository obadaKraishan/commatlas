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
  - **The license basis (D5, P15):** the license OpenAlex gives for the work's **primary
    location**, the version of record, whose abstract OpenAlex usually holds
    (`primary_location.license`). It is held in the `license_group` column.
  - The normalized table also keeps the best open-access location's license, the S2 basis.
- **Not shipped (C).** Every other work ships its OpenAlex id, its metadata and its tags,
  without the abstract. A rebuild script (planned for S5) fetches those abstracts from OpenAlex
  and rebuilds them from the inverted index. It checks each one against the SHA-256 that the
  release ships, so a user can see which abstracts changed after tagging.
- **Kept locally either way.** Abstracts are kept locally for tagging, in
  `data/interim/works.parquet`, which is never committed.
- **What D4 and D5 mean after S3** (348,398 works, the 3,509 excluded works left out):
  - **54,792 works (15.7%) are open** by the primary location: `cc-by` 50,881, `cc-by-sa`
    2,842 and `public-domain` 1,069. By the best open-access location, the S2 basis, 57,762
    would be.
  - **46,244 works in the tagging scope** (articles and reviews in the 486 in-scope
    journals) have an abstract under an open license, so the release could ship that many
    abstracts.
  - OpenAlex uses no `cc0` string; CC0 appears as `public-domain`.

## The model behind the released tags: D6 of P12, **pending** (decided at S4)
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

## SCImago Journal Rank (SJR): D6 of P15
- **What the list takes from SJR.** It includes every journal in SJR's "Communication"
  subject category, from the 2025 edition (decision D2 of P12). For each journal it records
  the edition, the quartile in that category and the rank in that category.
- **What is public, until the maintainer has checked SCImago's terms (P15 D6):**
  - the public data card describes SJR **membership and edition only**
  - the quartile and the rank stay **internal**: they are used to stratify the gold set and
    to scope tagging, and they are not described or released
  - the quartile and rank columns of `data/journals.csv` and the quartile tables in
    `docs/journal-list.md` must be reviewed before the repository is made public
- **The SJR export is not redistributed.** It lives in `data/external/`, which is gitignored.
