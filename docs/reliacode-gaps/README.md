# reliacode gaps: issue drafts

CommAtlas's codebook is valid reliacode, but some of its logic lives only in decision-rule text
or in CommAtlas's own code (`commatlas coding check`). These five drafts ask reliacode to cover
it. They are for the maintainer to file on reliacode's public issue tracker; none has been
filed. Each draft gives the gap, a proposal, the CommAtlas use case and a minimal YAML example.
Its first line, an HTML comment, holds the title, so the issue body does not repeat it.

| # | Title | Draft |
|---|---|---|
| 1 | Support multi-label variables (several codes per unit) | [01](01-multi-label-variables.md) |
| 2 | Optional variables, and how many codes a variable takes | [02](02-optional-variables-and-cardinality.md) |
| 3 | Rules across variables, and variables that apply only under a condition | [03](03-cross-variable-rules-and-conditional-variables.md) |
| 4 | Reusable category sets: define a list of categories once, use it in several variables | [04](04-reusable-category-sets.md) |
| 5 | Codebook metadata: provenance, scope and eligibility, and per-category notes | [05](05-codebook-metadata.md) |

**Not drafted: a boolean type.** A two-category nominal variable covers it (P18).

**To file them,** run these from the CommAtlas repository root. They are not run here.

```bash
gh issue create --repo obadaKraishan/reliacode --title "Support multi-label variables (several codes per unit)" --body-file docs/reliacode-gaps/01-multi-label-variables.md
gh issue create --repo obadaKraishan/reliacode --title "Optional variables, and how many codes a variable takes" --body-file docs/reliacode-gaps/02-optional-variables-and-cardinality.md
gh issue create --repo obadaKraishan/reliacode --title "Rules across variables, and variables that apply only under a condition" --body-file docs/reliacode-gaps/03-cross-variable-rules-and-conditional-variables.md
gh issue create --repo obadaKraishan/reliacode --title "Reusable category sets: define a list of categories once, use it in several variables" --body-file docs/reliacode-gaps/04-reusable-category-sets.md
gh issue create --repo obadaKraishan/reliacode --title "Codebook metadata: provenance, scope and eligibility, and per-category notes" --body-file docs/reliacode-gaps/05-codebook-metadata.md
```

The drafts link nothing in this private repository and hold no SJR values, titles or
abstracts, so they can be posted as they are. Read them once before filing.
