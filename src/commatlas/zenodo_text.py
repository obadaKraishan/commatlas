"""The description of a version's Zenodo record, rendered from the version's manifest.

Zenodo holds the minor releases (and a version a paper cites) as versions of one record. Each
version's description has four paragraphs:
1. the version: its works, journals, harvest and re-pull dates, tagged works, the released tags
   and the gold set, and what the version is (the first monthly update, a monthly update, or a
   version that carries another's data and adds a table);
2. the files of the record: the tables by license, the start-here files, the texts; the
   abstracts are on Hugging Face only;
3. the licenses;
4. the working copy on Hugging Face.

Version 1.1.0's text, which the maintainer wrote on the record, is what this renders from 1.1.0's
manifest (a test checks it byte for byte). The text is HTML, as Zenodo stores it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from html import escape
from typing import Any

from commatlas import citation, fields
from commatlas.pack import SCIMAGO_CITATION, SJR_EDITION

SJR = "sjr"


def _n(x: int) -> str:
    return f"{x:,}"


def _and(items: Sequence[str]) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _p(text: str) -> str:
    return f"<p>{escape(text, quote=False)}</p>"


def what_it_is(manifest: Mapping[str, Any]) -> str:
    """The first paragraph's last sentence: what the version is."""
    v = manifest["version"]
    u = manifest.get("update") or {}
    prev = u.get("previous_version") or manifest.get("previous_version")
    carries = manifest.get("carries")
    if carries:
        s = f"Version {v} holds version {carries}'s data, the monthly update of {u['run_date']}"
        if SJR in manifest["configs"]:
            s += (
                ", and adds the SJR table: each journal's membership in the SCImago Journal Rank "
                f'(SJR) {SJR_EDITION} "Communication" category and its quartile there, by '
                "SCImago's permission"
            )
        s += f". Its changes table, carried from version {carries}, lists everything that changed"
        s += f" in the data since version {prev}"
        if citation.version_doi(prev) is not None:
            s += ", the last version on Zenodo"
        return s + "."
    if prev == "1.0.0":
        return (
            f"Version {v} is the first monthly update of version 1.0.0: the new changes table "
            "lists what changed, one row per work and kind of change."
        )
    if prev:
        return (
            f"Version {v} is the monthly update of {u.get('run_date')}, compared with version "
            f"{prev}: the changes table lists what changed, one row per work and kind of change."
        )
    return f"Version {v} is the first release."


def first(manifest: Mapping[str, Any]) -> str:
    f = manifest["facts"]
    u = manifest.get("update") or {}
    harvest = str(manifest["harvest"])[:10]
    when = f"harvest of {harvest}"
    if u:
        pulled = str(u.get("pulled") or f"on {u['run_date']}").removesuffix(" (UTC)")
        when += (
            f"; the works published from {u['window']['from']} to {u['window']['to']} pulled "
            f"again {pulled}"
        )
    return (
        f"CommAtlas {manifest['version']} is the record of {_n(f['works']['works'])} works "
        f"published since 2000 in {_n(f['journals']['included'])} communication journals, taken "
        f"from OpenAlex ({when}), with topic and method tags on {_n(f['works']['tagged'])} "
        f"research articles and reviews. Each of the {len(fields.RELEASED_TAGS)} released tags "
        "reached Krippendorff's alpha of at least 0.70 against a human gold set of "
        f"{_n(f['gold']['rows'])} works. " + what_it_is(manifest)
    )


def second(manifest: Mapping[str, Any]) -> str:
    configs = [c for c in manifest["configs"] if c not in ("abstracts", SJR)]
    x = manifest["xlsx"]
    book = (
        "the workbook of the whole works table"
        if x["whole"]
        else f"a sample workbook of {_n(x['rows'])} works"
    )
    sjr = (
        " and the SJR table under CC BY-NC 4.0 (as Parquet and as gzipped CSV)"
        if SJR in manifest["configs"]
        else ""
    )
    return (
        f"This record holds the tables under CC0 and CC BY ({_and(configs)}, each as Parquet "
        f"and as gzipped CSV){sjr}; the start-here CSV (the whole works table, flat, for "
        f"spreadsheets) and {book}; the field list (fields.csv), the codebook (codebook.csv), the "
        "dataset card (README.md), LICENSES.md, manifest.json (every file's size, rows and "
        "SHA-256) and two rebuild scripts. The open-license abstracts, each under its own "
        "license, are on Hugging Face only."
    )


def third(manifest: Mapping[str, Any]) -> str:
    if SJR not in manifest["configs"]:
        return (
            "Licenses: the record as a whole is under CC BY 4.0. LICENSES.md gives each file's "
            "license: the OpenAlex fields and the journals and exclusions tables are CC0 1.0, "
            "and the two scripts are Apache-2.0."
        )
    return (
        "Licenses: the record as a whole is under CC BY 4.0, but for the SJR table. LICENSES.md "
        "gives each file's license: the OpenAlex fields and the journals and exclusions tables "
        "are CC0 1.0, the two scripts are Apache-2.0, and the SJR table's two SCImago fields "
        "are CC BY-NC 4.0, redistributed by SCImago's permission for non-commercial use only, "
        f"citing SCImago: {SCIMAGO_CITATION}."
    )


def render(manifest: Mapping[str, Any]) -> str:
    """The record's description as Zenodo stores it: four HTML paragraphs, one per line."""
    url = citation.URL
    return "\n".join(
        [
            _p(first(manifest)),
            _p(second(manifest)),
            _p(third(manifest)),
            f'<p>The working copy and the monthly updates: <a href="{url}">{url}</a>.</p>',
        ]
    )
