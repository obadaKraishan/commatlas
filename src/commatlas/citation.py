"""How to cite CommAtlas: the one definition the card, the Kaggle page and the workbook follow.

APA 7 for a data set, with the version of the release, then a BibTeX entry. The DOI is the
version's Zenodo record (reserved before the public release), so the publisher is Zenodo; the
working copy and the monthly updates are on Hugging Face (``URL``). ``CONCEPT_DOI`` is the DOI
of all versions, which Zenodo gave when it published the record.

Only some versions get a Zenodo record of their own (the minor releases, and any version a
paper cites: the maintainer, 2026-11-26); they are listed in ``VERSION_DOIS``. A monthly
version without one cites the DOI of all versions, with its version number (``cite_doi``).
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
#: Every version with a Zenodo record of its own, and its DOI. 1.1.0, the first minor version
#: after 1.0.0: reserved on its Zenodo draft (24723625) on 2026-12-01. 1.2.0, with the SJR
#: table: reserved on its Zenodo draft (25138315) on 2026-12-12.
VERSION_DOIS: dict[str, str] = {
    "1.0.0": DOI,
    "1.1.0": "10.5281/zenodo.24723625",
    "1.2.0": "10.5281/zenodo.25138315",
}


def is_minor(version: str) -> bool:
    """A minor release (x.y.0 after 1.0.0): Zenodo holds it as a version of its own, made
    after its release on Hugging Face, so for a while it has no DOI of its own yet."""
    major, minor, patch = (int(x) for x in version.split("."))
    return patch == 0 and (major, minor) != (1, 0)


def version_doi(version: str) -> str | None:
    """The DOI of the version's own Zenodo record, or None when it has none."""
    return VERSION_DOIS.get(version)


def cite_doi(version: str) -> str:
    """The DOI a version is cited with: its own, else the DOI of all versions."""
    own = version_doi(version)
    if own is not None:
        return own
    if CONCEPT_DOI is None:
        raise ValueError(f"version {version} has no DOI of its own and there is no concept DOI")
    return CONCEPT_DOI


def doi_url(doi: str | None = None) -> str:
    """The DOI as a link; the version's DOI unless another is given (read at call time)."""
    return f"https://doi.org/{DOI if doi is None else doi}"


def apa(version: str, year: int = YEAR, markdown: bool = True, doi: str | None = None) -> str:
    """The data set's citation (APA 7); the title in italics when ``markdown``."""
    title = f"*{TITLE}*" if markdown else TITLE
    return (
        f"{AUTHOR_APA} ({year}). {title} (Version {version}) [Data set]. {PUBLISHER}. "
        f"{doi_url(cite_doi(version) if doi is None else doi)}"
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
        ("doi", cite_doi(version) if doi is None else doi),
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
    own = version_doi(version) if doi is None else doi
    if own is None and is_minor(version):
        return (
            f"Version {version} has no Zenodo record of its own yet: until it has, cite the DOI "
            f"of all versions, {doi_url(concept)}, with the version number."
        )
    if own is None:
        return (
            f"Version {version} has no Zenodo record of its own: cite the DOI of all versions, "
            f"{doi_url(concept)}, with the version number."
        )
    return (
        f"Cite the version you used. Version {version}: {doi_url(own)}. "
        f"All versions: {doi_url(concept)}."
    )
