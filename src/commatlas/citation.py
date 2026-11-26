"""How to cite CommAtlas: the one definition the card, the Kaggle page and the workbook follow.

APA 7 for a data set, with the version of the release, then a BibTeX entry. The DOI is not
minted yet: ``DOI`` holds a placeholder until the publishing session records the real one.
"""

from __future__ import annotations

AUTHOR_APA = "Kraishan, O."
FAMILY, GIVEN = "Kraishan", "Obada"
TITLE = (
    "CommAtlas: Works in communication journals from OpenAlex, with validated topic and method tags"
)
PUBLISHER = "Hugging Face"
DATASET = "obadakr/commatlas"
URL = f"https://huggingface.co/datasets/{DATASET}"
YEAR = 2026
#: Replaced by the real DOI when one is minted; the card says it is to come.
DOI_PLACEHOLDER = "10.0000/commatlas.doi-to-come"
DOI = DOI_PLACEHOLDER


def doi_url(doi: str = DOI) -> str:
    return f"https://doi.org/{doi}"


def apa(version: str, year: int = YEAR, markdown: bool = True, doi: str = DOI) -> str:
    """The data set's citation (APA 7); the title in italics when ``markdown``."""
    title = f"*{TITLE}*" if markdown else TITLE
    return (
        f"{AUTHOR_APA} ({year}). {title} (Version {version}) [Data set]. {PUBLISHER}. "
        f"{doi_url(doi)}"
    )


def bibtex(version: str, year: int = YEAR, doi: str = DOI) -> str:
    """The data set's BibTeX entry (``@misc``, which every BibTeX style reads)."""
    entries = [
        ("author", f"{FAMILY}, {GIVEN}"),
        (
            "title",
            "{CommAtlas}: Works in communication journals from {OpenAlex}, with validated "
            "topic and method tags",
        ),
        ("year", str(year)),
        ("version", version),
        ("publisher", PUBLISHER),
        ("doi", doi),
        ("url", URL),
        ("note", "Data set"),
    ]
    width = max(len(k) for k, _ in entries)
    body = ",\n".join(f"  {k.ljust(width)} = {{{v}}}" for k, v in entries)
    return f"@misc{{kraishan{year}commatlas,\n{body}\n}}"


def doi_is_placeholder(doi: str = DOI) -> bool:
    return doi == DOI_PLACEHOLDER
