"""How to cite CommAtlas: the one definition the card, the Kaggle page and the workbook follow.

APA 7 for a data set, with the version of the release, then a BibTeX entry. The DOI is the
version's Zenodo record (reserved before the public release), so the publisher is Zenodo; the
working copy and the monthly updates are on Hugging Face (``URL``). ``CONCEPT_DOI`` is the DOI
of all versions, which Zenodo gave when it published the record.
"""

from __future__ import annotations

AUTHOR_APA = "Kraishan, O."
FAMILY, GIVEN = "Kraishan", "Obada"
TITLE = (
    "CommAtlas: Works in communication journals from OpenAlex, with validated topic and method tags"
)
PUBLISHER = "Zenodo"
DATASET = "obadakr/commatlas"
URL = f"https://huggingface.co/datasets/{DATASET}"
YEAR = 2026
#: The placeholder the drafts carried; the card's check refuses it.
DOI_PLACEHOLDER = "10.0000/commatlas.doi-to-come"
#: Version 1.0.0's DOI, reserved on Zenodo (draft 24564818) before the public release.
DOI = "10.5281/zenodo.24564818"
#: The DOI of all versions (Zenodo's concept DOI), given when the record was published.
CONCEPT_DOI: str | None = "10.5281/zenodo.24564817"


def doi_url(doi: str | None = None) -> str:
    """The DOI as a link; the version's DOI unless another is given (read at call time)."""
    return f"https://doi.org/{DOI if doi is None else doi}"


def apa(version: str, year: int = YEAR, markdown: bool = True, doi: str | None = None) -> str:
    """The data set's citation (APA 7); the title in italics when ``markdown``."""
    title = f"*{TITLE}*" if markdown else TITLE
    return (
        f"{AUTHOR_APA} ({year}). {title} (Version {version}) [Data set]. {PUBLISHER}. "
        f"{doi_url(doi)}"
    )


def bibtex(version: str, year: int = YEAR, doi: str | None = None) -> str:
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
        ("doi", DOI if doi is None else doi),
        ("url", URL),
        ("note", "Data set"),
    ]
    width = max(len(k) for k, _ in entries)
    body = ",\n".join(f"  {k.ljust(width)} = {{{v}}}" for k, v in entries)
    return f"@misc{{kraishan{year}commatlas,\n{body}\n}}"


def doi_is_placeholder(doi: str | None = None) -> bool:
    return (DOI if doi is None else doi) == DOI_PLACEHOLDER


def versions_line(version: str, doi: str | None = None, concept: str | None = None) -> str:
    """The line that tells a version's DOI from the DOI of all versions; empty until the
    concept DOI is known."""
    concept = CONCEPT_DOI if concept is None else concept
    if concept is None:
        return ""
    return (
        f"Cite the version you used. Version {version}: {doi_url(doi)}. "
        f"All versions: {doi_url(concept)}."
    )
