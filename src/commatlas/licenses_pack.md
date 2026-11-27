# CommAtlas {{version}}: licenses

This file says which license applies to which table and column of CommAtlas {{version}}.
`fields.csv` gives the license of every column.

## By table

| File | License |
|---|---|
| `works.parquet`, `works.csv.gz`, `00_start_here_works.csv`, `{{xlsx_file}}` | **CC BY 4.0** as a whole. Its OpenAlex fields, the journal-list columns and the harvest's bookkeeping are **CC0 1.0**, marked per column in `fields.csv`. The tags and how they were made (`tagged` onward, and `tag_language`, `language_source`) are CommAtlas's, under CC BY 4.0 |
| `abstracts.parquet`, `abstracts.csv.gz` | **Each row's own license** for its `abstract` text: the `license` column, as OpenAlex gives it for the work's primary location (the version of record). The other columns are OpenAlex's, CC0 1.0 |
| `journals.parquet`, `journals.csv.gz` | **CC0 1.0** (OpenAlex's identifiers and the journal list's own columns). Its `inclusion_reason` for the SJR journals cites SCImago, as SCImago asks |
| `exclusions.parquet`, `exclusions.csv.gz` | **CC0 1.0** |
| `reliability.parquet`, `reliability.csv.gz` | **CC BY 4.0** |
{{changes_license_row}}{{gold_license_row}}| `fields.csv`, `codebook.csv`, `README.md` (the card), this file | **CC BY 4.0** |
| `rebuild_abstracts.py`, `rebuild_sjr.py` | **Apache-2.0** (the SPDX line at the top of each) |

CC0 1.0: https://creativecommons.org/publicdomain/zero/1.0/ .
CC BY 4.0: https://creativecommons.org/licenses/by/4.0/ .
Apache-2.0: https://www.apache.org/licenses/LICENSE-2.0 .

## Attribution for CC BY 4.0
Cite the dataset as the card's "How to cite" gives it, and say if you changed it.

## The abstracts
- **Only open licenses ship:** `cc-by` ({{cc_by}} rows), `cc-by-sa` ({{cc_by_sa}} rows) and
  `public-domain` ({{public_domain}} rows; OpenAlex writes CC0 this way). No NC or ND license
  is in the set, and no abstract of any other work ships.
- **Each row keeps its own license.** CommAtlas claims no license over an abstract's text, and
  the dataset's licenses never replace a row's own. A `cc-by` or `cc-by-sa` abstract needs
  attribution: its row carries the title, the authors as OpenAlex gives them, the journal, the
  year, the DOI, the landing page and the license. OpenAlex gives the license without a
  version number, so the row's license is the one named on the landing page.
- **Share-alike.** A `cc-by-sa` abstract keeps its share-alike terms: an adaptation of it is
  shared under the same license, never under CC0 or CC BY.
- **What was changed:** the text is rebuilt from OpenAlex's inverted index, so its spacing and
  formatting may differ from the original.

## The tags and the model's terms
The tags were made by Claude Haiku 5.5, used under Anthropic's commercial terms; every tagged
row records this in `tag_model_license`. CommAtlas releases the tags under CC BY 4.0.

## What this release does not carry
No SJR quartile, rank or value. SCImago's legal notice asks for prior written permission to
reproduce its data; until it is given, `rebuild_sjr.py` adds those columns from the user's
own SCImago export. Citation: {{scimago}}.
