"""The Kaggle copy of a release, prepared only: its folder, ``dataset-metadata.json`` and cover.

Kaggle takes one license for a dataset; its "Other (specified in description)" option (name
``other``) is used, because the abstracts keep each row's own license and the tables carry
CC0 and CC BY 4.0. The description carries the card's "Start here" first, then its main
sections, with the license of each table. There is no ``README.md`` among the files (the
description is the card), and the start-here CSV is the first file.

The data files are hard links to the pack's (same bytes, no second copy on disk); the check
holds each to the pack's manifest by SHA-256. Kaggle unpacks a gzipped file when it processes a
dataset (``works.csv.gz`` becomes ``works.csv``), so the folder holds each table's CSV
unpacked, under the name Kaggle gives it, and the check holds it to the pack's ``.csv.gz``,
unpacked, by SHA-256; the metadata and the description name the files as Kaggle shows them.
From the version after 1.0.0, ``works.csv`` is left out while the start-here CSV is the whole
works table (the start-here CSV's SHA-256 equals ``works.csv.gz`` unpacked), so Kaggle does not
hold the same table twice; the description then names the start-here CSV. Tags are checked
against Kaggle's own listing in the publishing session. Nothing here calls Kaggle.
"""

from __future__ import annotations

import gzip
import hashlib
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
#: Monthly since the first monthly version (1.1.0, Kaggle version 2, set on the page on
#: 2026-12-01).
UPDATE_FREQUENCY = "monthly"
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
    "rebuild_sjr.py": "adds the SJR rank and value, with the quartile, from your own export",
    "manifest.json": "every file's size, rows and SHA-256",
}
TABLE_WORDS = {
    "works": "one row per work, with its 30 tags (CC BY 4.0; OpenAlex fields CC0)",
    "abstracts": "the open-license abstracts, each under its own license",
    "journals": "the journal list, with each journal's inclusion reason (CC0)",
    "exclusions": "the excluded works and why (CC0)",
    "reliability": "each tag's figures against the gold set (CC BY 4.0)",
    "gold": "the gold works' agreed codes (CC BY 4.0)",
    "changes": "what changed since the previous version, one row per work and kind (CC BY 4.0)",
    "sjr": "each journal's SJR membership and quartile (CC BY-NC 4.0; not on Kaggle)",
}
#: The SJR table's files, which the Kaggle copy leaves out: a Kaggle dataset carries one
#: license, and the table is CC BY-NC 4.0 (SCImago's data, by its permission).
SJR_FILES = ("sjr.parquet", "sjr.csv.gz")
KAGGLE_SJR_NOTE = (
    "**On Kaggle:** this copy leaves out the SJR table (each journal's membership in the SJR "
    "2025 Communication category and its quartile there), because a Kaggle dataset carries one "
    "license. Under CC BY-NC 4.0, by SCImago's permission, it is on Hugging Face "
    f"({citation.URL}) and on Zenodo."
)

#: The version whose Kaggle copy holds works.csv beside the start-here CSV.
FIRST_VERSION = "1.0.0"
#: The versions on Kaggle and their Kaggle version numbers (made by hand on the website).
KAGGLE_VERSIONS = {"1.0.0": 1, "1.1.0": 2, "1.2.0": 3}
START_HERE_CSV = "00_start_here_works.csv"
WORKS_CSV = "works.csv.gz"


#: The pack's gzipped CSVs, which Kaggle unpacks.
UNPACKED = ".csv.gz"


def kaggle_name(path: str) -> str:
    """A pack file's name on Kaggle: a gzipped CSV loses its ``.gz``."""
    return path.removesuffix(".gz") if path.endswith(UNPACKED) else path


def start_here_is_whole(pack_dir: Path) -> bool:
    """The start-here CSV is the whole works table: its SHA-256 equals ``works.csv.gz``'s,
    unpacked."""
    from commatlas.pack import sha256_file

    a, b = Path(pack_dir) / START_HERE_CSV, Path(pack_dir) / WORKS_CSV
    return a.is_file() and b.is_file() and sha256_file(a) == sha256_unpacked(b)


def left_out(manifest: Mapping[str, Any], pack_dir: Path) -> tuple[str, ...]:
    """The pack's files the Kaggle copy leaves out: the card; from the version after 1.0.0,
    ``works.csv.gz`` (``works.csv`` on Kaggle) while the start-here CSV is the whole table; and
    the SJR table, whose license is not the dataset's one."""
    out = LEFT_OUT
    if manifest["version"] != FIRST_VERSION and start_here_is_whole(pack_dir):
        out = (*out, WORKS_CSV)
    if "sjr" in manifest["configs"]:
        out = (*out, *SJR_FILES)
    return out


def kaggle_without_sjr(text: str) -> str:
    """The card's text for a Kaggle copy without the SJR table: its table rows dropped, and no
    pointer to the card's SJR section."""
    lines = [
        line
        for line in text.split("\n")
        if not (
            line.startswith("|")
            and ("`sjr." in line or "**sjr**" in line or "The SJR table's" in line)
        )
    ]
    return "\n".join(lines).replace(" (see The SJR table)", "")


def file_description(name: str) -> str:
    if name in DESCRIPTIONS:
        return DESCRIPTIONS[name]
    stem, _, kind = name.partition(".")
    form = {"parquet": "Parquet", "csv": "CSV"}.get(kind, "gzipped CSV")
    words = f"{stem} ({form}): {TABLE_WORDS[stem]}"
    if name == "works.csv":
        words += "; the same file as 00_start_here_works.csv"
    return words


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


def kaggle_start_here(text: str, left: Sequence[str] = LEFT_OUT) -> str:
    """The card's Start here, for Kaggle: the files sit in /kaggle/input/commatlas/, and the
    Hugging Face loading line is left out."""
    text = re.sub(
        r"\nOn Hugging Face, `datasets\.load_dataset.*?configurations\.\n?", "\n", text, flags=re.S
    )
    works = (
        f"; the works table's CSV is `{START_HERE_CSV}` alone, the whole table"
        if WORKS_CSV in left
        else " (for example `works.csv`)"
    )
    return (
        "On Kaggle the files are in `/kaggle/input/commatlas/`; read them from there (or "
        "download them). Kaggle unpacks gzipped files, so each table's CSV is a plain `.csv` "
        f"here{works}.\n\n" + text.strip()
    )


def kaggle_names(text: str, manifest: Mapping[str, Any], left: Sequence[str] = LEFT_OUT) -> str:
    """The card's text with the files named as Kaggle shows them (``works.csv``); a works CSV
    left out is named as the start-here CSV, the same file."""
    if WORKS_CSV in left:
        text = re.sub(rf"(?<![\w.-]){re.escape(WORKS_CSV)}\b", START_HERE_CSV, text)
    for f in kaggle_files(manifest, left):
        if f["source"] != f["path"]:
            text = re.sub(rf"(?<![\w.-]){re.escape(f['source'])}\b", f["path"], text)
    return text.replace("gzipped CSV", "CSV")


def description(manifest: Mapping[str, Any], card: str, left: Sequence[str] = LEFT_OUT) -> str:
    parts = []
    sjr = any(f in left for f in SJR_FILES)
    for heading in SECTIONS:
        body = card_section(card, heading)
        if sjr:
            body = kaggle_without_sjr(body)
        body = kaggle_names(body, manifest, left)
        if heading == "Start here":
            body = kaggle_start_here(body, left)
        if heading == "Licenses" and sjr:
            body += "\n\n" + KAGGLE_SJR_NOTE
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


def sources(harvest: str | None = None, sjr: bool = False) -> str:
    """The page's sources: OpenAlex with the version's harvest sentence (the manifest's
    ``harvest``: 1.0.0's harvest, then a monthly version's re-pull), and SCImago; with the SJR
    table (left out on Kaggle), where it is."""
    from commatlas.pack import HARVEST

    if sjr:
        return (
            "- **The works:** OpenAlex (https://openalex.org), CC0 1.0, harvested through its API "
            f"on {harvest or HARVEST}.\n"
            "- **The journal list's SJR category:** SCImago, (n.d.). SJR - SCImago Journal & "
            "Country Rank [Portal]. Retrieved November 11, 2026, from https://www.scimagojr.com. "
            "No SJR quartile, rank or value is in this copy. The SJR table, with each journal's "
            "membership in the SJR 2025 Communication category and its quartile there (CC BY-NC "
            f"4.0, by SCImago's permission), is on Hugging Face ({citation.URL}) and on Zenodo."
        )
    return (
        "- **The works:** OpenAlex (https://openalex.org), CC0 1.0, harvested through its API on "
        f"{harvest or HARVEST}.\n"
        "- **The journal list's SJR category:** SCImago, (n.d.). SJR - SCImago Journal & Country "
        "Rank [Portal]. Retrieved November 11, 2026, from https://www.scimagojr.com. No SJR "
        "quartile, rank or value is in this dataset."
    )


def kaggle_files(
    manifest: Mapping[str, Any], left: Sequence[str] = LEFT_OUT
) -> list[dict[str, Any]]:
    """The pack's files that go to Kaggle (all but ``left``), in the pack's order (the
    start-here CSV first), and the manifest; each with its name on Kaggle (``path``) and in the
    pack (``source``)."""
    files = [
        {**f, "path": kaggle_name(f["path"]), "source": f["path"]}
        for f in manifest["files"]
        if f["path"] not in left
    ]
    return [*files, {"path": "manifest.json", "source": "manifest.json"}]


def metadata(
    manifest: Mapping[str, Any], card: str, left: Sequence[str] = LEFT_OUT
) -> dict[str, Any]:
    return {
        "title": TITLE,
        "id": KAGGLE_ID,
        "subtitle": SUBTITLE,
        "description": description(manifest, card, left),
        "isPrivate": True,
        "licenses": [{"name": "other"}],
        "keywords": list(KAGGLE_TAGS),
        "expectedUpdateFrequency": UPDATE_FREQUENCY,
        "userSpecifiedSources": sources(
            manifest.get("harvest"), sjr=any(f in left for f in SJR_FILES)
        ),
        "resources": [
            {"path": f["path"], "description": file_description(f["path"])}
            for f in kaggle_files(manifest, left)
        ],
    }


def _link(source: Path, target: Path) -> None:
    target.unlink(missing_ok=True)
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def _unpack(source: Path, target: Path) -> None:
    part = target.with_name(target.name + ".part")
    with gzip.open(source, "rb") as src, part.open("wb") as dst:
        shutil.copyfileobj(src, dst, 1 << 20)
    part.replace(target)


def sha256_unpacked(path: Path) -> str:
    """The SHA-256 of a gzipped file's contents."""
    h = hashlib.sha256()
    with gzip.open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def build(pack_dir: Path, out_dir: Path) -> dict[str, Any]:
    """The Kaggle folder: the pack's files but the card (hard links; each gzipped CSV
    unpacked, as Kaggle shows it), the metadata, the cover."""
    pack_dir, out_dir = Path(pack_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((pack_dir / "manifest.json").read_text(encoding="utf-8"))
    card = (pack_dir / "README.md").read_text(encoding="utf-8")
    left = left_out(manifest, pack_dir)
    keep = {f["path"] for f in kaggle_files(manifest, left)} | {METADATA_NAME, COVER_NAME}
    for stale in out_dir.iterdir():
        if stale.is_file() and stale.name not in keep:
            stale.unlink()
    for f in kaggle_files(manifest, left):
        if f["source"] != f["path"]:
            _unpack(pack_dir / f["source"], out_dir / f["path"])
        else:
            _link(pack_dir / f["source"], out_dir / f["path"])
    meta = metadata(manifest, card, left)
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


def check(
    out_dir: Path,
    manifest: Mapping[str, Any],
    text_problems: Any,
    pack_dir: Path | None = None,
) -> list[str]:
    """The folder holds the pack's files but the card, each equal to the manifest's by
    SHA-256 (a gzipped CSV unpacked, equal to the pack's file unpacked), with the metadata and
    the cover; the metadata and the description name the files as Kaggle shows them; and the
    description passes the text rules. ``pack_dir`` defaults to the pack beside the folder."""
    from commatlas.pack import sha256_file

    out_dir = Path(out_dir)
    pack_dir = Path(pack_dir) if pack_dir is not None else out_dir.with_name(manifest["version"])
    fail = []
    left = left_out(manifest, pack_dir)
    files = kaggle_files(manifest, left)
    want = {f["path"]: f for f in files}
    present = sorted(p.name for p in out_dir.iterdir() if p.is_file())
    for name in present:
        if name not in want and name not in (METADATA_NAME, COVER_NAME):
            fail.append(f"kaggle: {name} is not a file of the Kaggle copy")
    for name, f in want.items():
        path = out_dir / name
        if not path.exists():
            fail.append(f"kaggle: {name} is missing")
        elif f["source"] != name:
            source = pack_dir / f["source"]
            if not source.exists() or sha256_unpacked(source) != sha256_file(path):
                fail.append(f"kaggle: {name} differs from the pack's {f['source']}, unpacked")
        elif "sha256" in f and sha256_file(path) != f["sha256"]:
            fail.append(f"kaggle: {name} differs from the pack's (SHA-256)")
    meta_path = out_dir / METADATA_NAME
    if not meta_path.exists():
        return [*fail, f"kaggle: {METADATA_NAME} is missing"]
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    paths = [r.get("path") for r in meta.get("resources") or []]
    if paths != [f["path"] for f in files]:
        fail.append(f"kaggle: {METADATA_NAME} does not name the files as Kaggle shows them")
    text = meta.get("description") or ""
    for f in files:
        if f["source"] != f["path"] and re.search(rf"(?<![\w.-]){re.escape(f['source'])}", text):
            fail.append(f"kaggle: the description names {f['source']}; Kaggle shows {f['path']}")
    if any(f in left for f in SJR_FILES):
        if re.search(r"(?<![\w.-])sjr\.(?:parquet|csv)", text):
            fail.append("kaggle: the description names an SJR file, which the copy leaves out")
        if KAGGLE_SJR_NOTE not in text:
            fail.append("kaggle: the description does not say where the SJR table is")
    if WORKS_CSV in left and re.search(r"(?<![\w.-])works\.csv(?![\w])", text):
        fail.append(
            f"kaggle: the description names works.csv, which is left out ({START_HERE_CSV})"
        )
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
