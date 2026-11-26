"""The Kaggle copy of a release, prepared only: its folder, ``dataset-metadata.json`` and cover.

Kaggle takes one license for a dataset; its "Other (specified in description)" option (name
``other``) is used, because the abstracts keep each row's own license and the tables carry
CC0 and CC BY 4.0. The description carries the card's "Start here" first, then its main
sections, with the license of each table. There is no ``README.md`` among the files (the
description is the card), and the start-here CSV is the first file.

The data files are hard links to the pack's (same bytes, no second copy on disk); the check
holds each to the pack's manifest by SHA-256. Tags are proposed here and checked against
Kaggle's own listing in the publishing session. Nothing here calls Kaggle.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from commatlas import citation, cover, hfpage

KAGGLE_ID = "obadakraishan/commatlas"
TITLE = "CommAtlas: communication journal works, tagged"
SUBTITLE = "Works in 491 communication journals since 2000, from OpenAlex, with topic tags"
KAGGLE_TITLE = (6, 50)
KAGGLE_SUBTITLE = (20, 80)
DESCRIPTION_MAX = 20_000
UPDATE_FREQUENCY = "not specified"
#: Each one of Kaggle's own tags, as its dataset listing showed on 2026-11-26 ("text data" is
#: not one; Kaggle refuses a whole update over one unknown tag).
KAGGLE_TAGS = ("social science", "tabular", "text")
METADATA_NAME = "dataset-metadata.json"
COVER_NAME = "dataset-cover-image.png"
#: The card's sections the description carries, in order.
SECTIONS = (
    "Start here",
    "Summary",
    "Contents and counts",
    "Reliability",
    "Tags not released",
    "Licenses",
    "Known limitations",
    "How to cite",
    "Contact and corrections",
)
HEADINGS = (*SECTIONS[:-1], "Contact and corrections", "The full card")
LEFT_OUT = ("README.md",)
DESCRIPTIONS = {
    "00_start_here_works.csv": "START HERE: every work and its tags, flat, for spreadsheets",
    "00_start_here_works.xlsx": "the works as an Excel workbook, with Read me and Fields sheets",
    "00_start_here_works_sample_1000.xlsx": (
        "a seeded sample of 1,000 works as an Excel workbook, with Read me and Fields sheets"
    ),
    "fields.csv": "every column of every table: type, meaning, allowed values, license",
    "codebook.csv": "every released tag with its codes, labels and definitions",
    "LICENSES.md": "which license applies to which table and column",
    "rebuild_abstracts.py": "rebuilds the abstracts that do not ship, with your own OpenAlex key",
    "rebuild_sjr.py": "adds the SJR quartile, rank and edition from your own SCImago export",
    "manifest.json": "every file's size, rows and SHA-256",
}
TABLE_WORDS = {
    "works": "one row per work, with its 30 tags (CC BY 4.0; OpenAlex fields CC0)",
    "abstracts": "the open-license abstracts, each under its own license",
    "journals": "the journal list, with each journal's inclusion reason (CC0)",
    "exclusions": "the excluded works and why (CC0)",
    "reliability": "each tag's figures against the gold set (CC BY 4.0)",
    "gold": "the gold works' agreed codes (CC BY 4.0)",
}


def file_description(name: str) -> str:
    if name in DESCRIPTIONS:
        return DESCRIPTIONS[name]
    stem, _, kind = name.partition(".")
    form = "Parquet" if kind == "parquet" else "gzipped CSV"
    return f"{stem} ({form}): {TABLE_WORDS[stem]}"


def card_section(card: str, heading: str) -> str:
    """A level-2 section of the card, without its heading line (code blocks kept)."""
    lines = card.split("\n")
    out, inside, code = [], False, False
    for line in lines:
        if line.startswith("```"):
            code = not code
        if not code and line.startswith("## "):
            if inside:
                break
            inside = line[3:].strip() == heading
            continue
        if inside:
            out.append(line)
    return "\n".join(out).strip()


def kaggle_start_here(text: str) -> str:
    """The card's Start here, for Kaggle: the files sit in /kaggle/input/commatlas/, and the
    Hugging Face loading line is left out."""
    text = re.sub(
        r"\nOn Hugging Face, `datasets\.load_dataset.*?configurations\.\n?", "\n", text, flags=re.S
    )
    return (
        "On Kaggle the files are in `/kaggle/input/commatlas/`; read them from there (or "
        "download them).\n\n" + text.strip()
    )


def description(manifest: Mapping[str, Any], card: str) -> str:
    parts = []
    for heading in SECTIONS:
        body = card_section(card, heading)
        if heading == "Start here":
            body = kaggle_start_here(body)
        if heading == "Contact and corrections":
            body += "\n\nOn Kaggle, the dataset's Discussion tab reaches the maintainer too."
        parts.append(f"## {heading}\n\n{body}")
    parts.append(
        "## The full card\n\n"
        f"The full dataset card, with the fields, the codebook, repeatability, how the tags were "
        f"made and where the texts went, is on Hugging Face: {citation.URL} (CommAtlas "
        f"{manifest['version']})."
    )
    return "\n\n".join(parts) + "\n"


def sources() -> str:
    return (
        "- **The works:** OpenAlex (https://openalex.org), CC0 1.0, harvested through its API on "
        "2026-11-11 (two journals on 2026-11-12, UTC).\n"
        "- **The journal list's SJR category:** SCImago, (n.d.). SJR - SCImago Journal & Country "
        "Rank [Portal]. Retrieved November 11, 2026, from https://www.scimagojr.com. No SJR "
        "quartile, rank or value is in this dataset."
    )


def kaggle_files(manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The pack's files that go to Kaggle, in the pack's order (the start-here CSV first),
    and the manifest."""
    files = [f for f in manifest["files"] if f["path"] not in LEFT_OUT]
    return [*files, {"path": "manifest.json"}]


def metadata(manifest: Mapping[str, Any], card: str) -> dict[str, Any]:
    return {
        "title": TITLE,
        "id": KAGGLE_ID,
        "subtitle": SUBTITLE,
        "description": description(manifest, card),
        "isPrivate": True,
        "licenses": [{"name": "other"}],
        "keywords": list(KAGGLE_TAGS),
        "expectedUpdateFrequency": UPDATE_FREQUENCY,
        "userSpecifiedSources": sources(),
        "resources": [
            {"path": f["path"], "description": file_description(f["path"])}
            for f in kaggle_files(manifest)
        ],
    }


def _link(source: Path, target: Path) -> None:
    target.unlink(missing_ok=True)
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def build(pack_dir: Path, out_dir: Path) -> dict[str, Any]:
    """The Kaggle folder: the pack's files but the card (hard links), the metadata, the cover."""
    pack_dir, out_dir = Path(pack_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((pack_dir / "manifest.json").read_text(encoding="utf-8"))
    card = (pack_dir / "README.md").read_text(encoding="utf-8")
    keep = {f["path"] for f in kaggle_files(manifest)} | {METADATA_NAME, COVER_NAME}
    for stale in out_dir.iterdir():
        if stale.is_file() and stale.name not in keep:
            stale.unlink()
    for f in kaggle_files(manifest):
        _link(pack_dir / f["path"], out_dir / f["path"])
    meta = metadata(manifest, card)
    (out_dir / METADATA_NAME).write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    (out_dir / COVER_NAME).write_bytes(cover.png(cover.draw()))
    return meta


def headings(text: str) -> list[str]:
    out, code = [], False
    for line in text.splitlines():
        if line.startswith("```"):
            code = not code
        elif not code and line.startswith("## "):
            out.append(line[3:].strip())
    return out


def problems(meta: Mapping[str, Any]) -> list[str]:
    """What Kaggle or this project asks of the metadata, one message per problem."""
    name = METADATA_NAME
    out = []
    for field, (low, high) in (("title", KAGGLE_TITLE), ("subtitle", KAGGLE_SUBTITLE)):
        n = len(meta.get(field) or "")
        if not low <= n <= high:
            out.append(f"{name}: the {field} has {n} characters; Kaggle takes {low} to {high}")
    if meta.get("id") != KAGGLE_ID:
        out.append(f"{name}: the id is {meta.get('id')!r}, not {KAGGLE_ID}")
    if meta.get("licenses") != [{"name": "other"}]:
        out.append(f"{name}: the license is {meta.get('licenses')!r}, not other")
    if meta.get("isPrivate") is not True:
        out.append(f"{name}: the dataset must be created private")
    text = meta.get("description") or ""
    out += hfpage.tag_problems(f"{name} description", text)
    if len(text) > DESCRIPTION_MAX:
        out.append(
            f"{name}: the description has {len(text):,} characters; the cap is {DESCRIPTION_MAX:,}"
        )
    if headings(text) != list(HEADINGS):
        out.append(f"{name}: the description's headings are not {list(HEADINGS)}")
    if not text.startswith("## Start here"):
        out.append(f"{name}: the description does not open with Start here")
    if citation.apa(meta.get("_version", "1.0.0")) not in text:
        out.append(f"{name}: the description's citation differs from citation.py's")
    paths = [r.get("path") for r in meta.get("resources") or []]
    if not paths or paths[0] != "00_start_here_works.csv":
        out.append(f"{name}: the start-here CSV is not the first file")
    if "README.md" in paths:
        out.append(f"{name}: README.md is among the files; the description carries the card")
    for r in meta.get("resources") or []:
        if not (r.get("description") or "").strip():
            out.append(f"{name}: the file {r.get('path')} has no description")
    keywords = list(meta.get("keywords") or [])
    if not keywords or len(set(keywords)) != len(keywords):
        out.append(f"{name}: the tags are empty or repeat one")
    if "scimagojr.com" not in (meta.get("userSpecifiedSources") or ""):
        out.append(f"{name}: the sources do not cite SCImago")
    return out


def cover_problems(path: Path) -> list[str]:
    if not path.exists():
        return [f"{COVER_NAME} is missing"]
    size = cover.png_size(path.read_bytes())
    if size != (cover.WIDTH, cover.HEIGHT):
        return [f"{COVER_NAME}: {size or 'not a PNG'}; it must be {cover.WIDTH} by {cover.HEIGHT}"]
    return []


def check(out_dir: Path, manifest: Mapping[str, Any], text_problems: Any) -> list[str]:
    """The folder holds the pack's files but the card, each equal to the manifest's by
    SHA-256, with the metadata and the cover; and the description passes the text rules."""
    from commatlas.pack import sha256_file

    out_dir = Path(out_dir)
    fail = []
    want = {f["path"]: f for f in kaggle_files(manifest)}
    present = sorted(p.name for p in out_dir.iterdir() if p.is_file())
    for name in present:
        if name not in want and name not in (METADATA_NAME, COVER_NAME):
            fail.append(f"kaggle: {name} is not a file of the Kaggle copy")
    for name, f in want.items():
        path = out_dir / name
        if not path.exists():
            fail.append(f"kaggle: {name} is missing")
        elif "sha256" in f and sha256_file(path) != f["sha256"]:
            fail.append(f"kaggle: {name} differs from the pack's (SHA-256)")
    meta_path = out_dir / METADATA_NAME
    if not meta_path.exists():
        return [*fail, f"kaggle: {METADATA_NAME} is missing"]
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    fail += problems({**meta, "_version": manifest["version"]})
    fail += text_problems("Kaggle description", meta.get("description") or "")
    fail += cover_problems(out_dir / COVER_NAME)
    return fail


def summary(meta: Mapping[str, Any]) -> Sequence[str]:
    return [
        f"Kaggle: {meta['id']} (private when created), license {meta['licenses'][0]['name']}",
        f"  title {len(meta['title'])} characters (6 to 50): {meta['title']}",
        f"  subtitle {len(meta['subtitle'])} characters (20 to 80): {meta['subtitle']}",
        f"  description {len(meta['description']):,} characters; {len(meta['resources'])} files, "
        f"first {meta['resources'][0]['path']}",
        f"  tags (to check against Kaggle's listing): {', '.join(meta['keywords'])}",
    ]
