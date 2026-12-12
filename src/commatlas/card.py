"""The dataset card (``README.md``) and ``LICENSES.md`` of a release, and the card's checks.

The card is the template ``dataset_card.md`` filled from the manifest's facts and the
reliability table, so every count it states is measured from the pack. The checks are local:
the YAML header (the license fields, the configurations, which point at the Parquet files
only, the size category), no placeholder left, no raw HTML tag, no internal number, no local
path, no SJR value, the headings in order with "Start here" first, the citation as
``citation.py`` writes it, with the real DOI, and no ``DRAFT`` mark.
The Hub's own validator needs a network call and runs in the publishing session.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import yaml

from commatlas import citation, fields, hfpage
from commatlas.pack import INTERNAL_NUMBER, SCIMAGO_CITATION, SJR_EDITION

TEMPLATE = Path(__file__).with_name("dataset_card.md")
LICENSES_TEMPLATE = Path(__file__).with_name("licenses_pack.md")
#: The configurations of the card, in order: (name, Parquet file). ``changes`` joins from the
#: second version on, and ``gold`` only when the maintainer switches it on.
CONFIGS = ("works", "abstracts", "journals", "exclusions", "reliability")
CHANGES = "changes"
#: The SJR table, from version 1.2.0 on (SCImago's two fields, CC BY-NC 4.0).
SJR = "sjr"
#: Version 1.0.0's population run, which the card of every version describes.
FIRST_RUN = (
    "19 slices, from 2026-11-25 20:10 to 2026-11-26 01:33 UTC",
    "$46.29",
)
SJR_SHA256_2025 = "e7259e6e553e554bea12cb64858e585fd1da4f8ce96946cf634345b36647fc26"
LICENSE_NAME = "commatlas-per-table"
#: The Hub takes a bare file name in ``license_link`` only for ``LICENSE`` or ``LICENSE.md``;
#: any other file must be given by its https address on the dataset.
LICENSE_FILE = "LICENSES.md"
LICENSE_LINK = f"{citation.URL}/blob/main/{LICENSE_FILE}"
HEADINGS = (
    "Start here",
    "Summary",
    "Contents and counts",
    "Files and fields",
    "The codebook",
    "Reliability",
    "Tags not released",
    "Repeatability",
    "The texts and the model",
    "Licenses",
    "The SJR table",
    "Abstracts and the rebuild scripts",
    "Known limitations",
    "Authors: what CommAtlas never does",
    "Ethics",
    "Updates",
    "How to cite",
    "Contact and corrections",
)
_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")
SIZE_CATEGORIES = (
    (1_000, "n<1K"),
    (10_000, "1K<n<10K"),
    (100_000, "10K<n<100K"),
    (1_000_000, "100K<n<1M"),
    (10_000_000, "1M<n<10M"),
)
#: What a file of the pack is, for the card's file table.
WHAT = {
    "00_start_here_works.csv": "the works table, flat, for spreadsheets",
    "00_start_here_works.xlsx": "the works table as a workbook, with Read me and Fields sheets",
    "00_start_here_works_sample_1000.xlsx": (
        "a sample of 1,000 works as a workbook, with Read me and Fields sheets"
    ),
    "fields.csv": "every column of every table",
    "codebook.csv": "every released variable, flag and topic, with its codes",
    "LICENSES.md": "which license applies to which table and column",
    "rebuild_abstracts.py": "rebuilds the abstracts that do not ship, with your own key",
    "rebuild_sjr.py": "adds the SJR columns from your own SCImago export",
    "manifest.json": "every file's size, rows and SHA-256",
}


def size_category(rows: int) -> str:
    for bound, label in SIZE_CATEGORIES:
        if rows < bound:
            return label
    return "n>10M"


def fill(template: str, values: Mapping[str, Any]) -> str:
    def one(m: re.Match[str]) -> str:
        if m.group(1) not in values:
            raise KeyError(f"the template needs {m.group(1)!r}")
        return str(values[m.group(1)])

    return _PLACEHOLDER.sub(one, template)


def _n(x: int) -> str:
    return f"{x:,}"


def _alpha(r: Mapping[str, Any]) -> str:
    if r["alpha"] is None:
        return "not validated"
    if r["alpha_low"] is None:
        return f"{r['alpha']:.2f}"
    return f"{r['alpha']:.2f} [{r['alpha_low']:.2f}, {r['alpha_high']:.2f}]"


def _present(r: Mapping[str, Any]) -> str:
    return "" if r["present_gold"] is None else f"{r['present_gold']} / {r['present_model']}"


def reliability_table(rows: Sequence[Mapping[str, Any]]) -> str:
    out = [
        "| Tag | Kind | Works | Alpha [95%] | Present: gold / model | Verdict |",
        "|---|---|---|---|---|---|",
    ]
    order = {t: i for i, t in enumerate(fields.RELEASED_TAGS)}
    released = sorted((r for r in rows if r["released"]), key=lambda r: order[r["tag"]])
    for r in released:
        out.append(
            f"| `{r['tag']}` | {r['kind']} | {r['works']} | {_alpha(r)} | {_present(r)} | "
            f"{r['verdict']} |"
        )
    return "\n".join(out)


def not_released_table(rows: Sequence[Mapping[str, Any]]) -> str:
    out = [
        "| Tag | Works | Alpha [95%] | Present: gold / model | Why |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        if r["released"] or r["kind"] == "diagnostic":
            continue
        out.append(f"| `{r['tag']}` | {r['works']} | {_alpha(r)} | {_present(r)} | {r['reason']} |")
    return "\n".join(out)


def repeat_table(rows: Sequence[Mapping[str, Any]]) -> str:
    out = ["| Tag | Same code, 294 works | Alpha [95%] |", "|---|---|---|"]
    order = {t: i for i, t in enumerate(fields.RELEASED_TAGS)}
    for r in sorted((r for r in rows if r["released"]), key=lambda r: order[r["tag"]]):
        a = (
            "no alpha"
            if r["repeat_alpha"] is None
            else f"{r['repeat_alpha']:.2f} [{r['repeat_alpha_low']:.2f}, "
            f"{r['repeat_alpha_high']:.2f}]"
        )
        out.append(f"| `{r['tag']}` | {r['repeat_percent_same']:.1f}% | {a} |")
    return "\n".join(out)


def configs_yaml(configs: Sequence[str]) -> str:
    out = []
    for i, name in enumerate(configs):
        out.append(f"- config_name: {name}")
        if i == 0:
            out.append("  default: true")
        out += ["  data_files:", "  - split: train", f"    path: {name}.parquet"]
    return "\n".join(out)


def _mb(n: int) -> str:
    return f"{n / 1e6:,.1f} MB" if n >= 100_000 else f"{n / 1e3:,.1f} kB"


def file_table(manifest: Mapping[str, Any]) -> str:
    out = ["| File | What it holds | Rows | Size |", "|---|---|---|---|"]
    for f in manifest["files"]:
        path = f["path"]
        if path == "README.md":
            continue
        stem = path.split(".")[0]
        form = "Parquet" if path.endswith(".parquet") else "gzipped CSV"
        what = WHAT.get(path) or (
            f"the SJR table (CC BY-NC 4.0, non-commercial use), {form}"
            if stem == SJR
            else f"the {stem} table, {form}"
        )
        rows = "" if f.get("rows") is None else _n(f["rows"])
        out.append(f"| `{path}` | {what} | {rows} | {_mb(f['bytes'])} |")
    return "\n".join(out)


def _join(pairs: Mapping[str, int]) -> str:
    return ", ".join(f"{k} {_n(v)}" for k, v in pairs.items())


def values(manifest: Mapping[str, Any], reliability: Sequence[Mapping[str, Any]]) -> dict:
    facts = manifest["facts"]
    w = facts["works"]
    j = facts["journals"]
    by_reason = w["untagged_by_reason"]
    cc0 = [f.name for f in fields.CATALOGUE["works"] if f.license == fields.CC0]
    ccby = [f.name for f in fields.CATALOGUE["works"] if f.license == fields.CC_BY]
    below = sum(1 for r in reliability if r["released"] and "interval below" in r["verdict"])
    secondary = {r["tag"]: r for r in reliability if r["kind"] == "diagnostic"}
    xlsx = manifest["xlsx"]
    return {
        "version": manifest["version"],
        "tag_version": manifest["tag_version"],
        "harvest": manifest["harvest"],
        "dataset": citation.DATASET,
        "license_link": LICENSE_LINK,
        "size_category": size_category(w["works"]),
        "configs": configs_yaml(manifest["configs"]),
        "works": _n(w["works"]),
        "tagged": _n(w["tagged"]),
        "untagged_by_reason": " / ".join(_n(by_reason[c]) for c, _ in fields.UNTAGGED_REASONS),
        "codes_kept_row": codes_kept_row(w) if manifest.get("update") else "",
        "hash_definitions": hash_definitions(manifest["configs"]),
        "by_type": _join(w["by_type"]),
        "abstracts": _n(facts["abstracts"]["rows"]),
        "abstracts_by_license": _join(facts["abstracts"]["by_license"]),
        "journals": _n(j["rows"]),
        "journals_included": _n(j["included"]),
        "journals_in_scope": _n(j["in_scope"]),
        "journals_out_of_scope": _n(j["included"] - j["in_scope"]),
        "exclusions": _n(facts["exclusions"]["rows"]),
        "reliability": _n(len(reliability)),
        "file_table": file_table(manifest),
        "works_cc0": ", ".join(f"`{n}`" for n in cc0),
        "works_ccby": ", ".join(f"`{n}`" for n in ccby),
        "codebook_hash": manifest["codebook_hash"],
        "reliability_table": reliability_table(reliability),
        "not_released_table": not_released_table(reliability),
        "repeat_table": repeat_table(reliability),
        "below_bar": below,
        "secondary_alphas": "their own alphas are "
        + " and ".join(
            f"{secondary[t]['alpha']:.2f}" for t in ("secondary_topic_1", "secondary_topic_2")
        ),
        "xlsx_file": xlsx["file"],
        "xlsx_need": (
            "The same in Excel, with a Read me sheet and a list of the fields"
            if xlsx["whole"]
            else f"A first look in Excel: a seeded sample of {_n(xlsx['rows'])} works, with a "
            "Read me sheet and a list of the fields (the whole table is too large for a "
            "workbook; use the CSV)"
        ),
        "left_out_sentence": left_out_sentence(facts.get("abstracts_left_out_for_sjr", 0)),
        "scimago": SCIMAGO_CITATION,
        "sjr_edition": SJR_EDITION,
        "sjr_sha256": SJR_SHA256_2025,
        "apa": citation.apa(manifest["version"]),
        "bibtex": citation.bibtex(manifest["version"]),
        "doi_note": doi_note(manifest["version"]),
        **config_values(manifest),
        **update_values(manifest),
        **sjr_values(manifest),
    }


def codes_kept_row(w: Mapping[str, Any]) -> str:
    """The counts row of the works whose codes are kept outside the tagging population."""
    by = w.get("codes_kept_by_reason") or {}
    return (
        "| of the tagged, codes kept from an earlier version after the work left the tagging "
        "population: not English / no abstract (`codes_kept_reasons`) | "
        + " / ".join(_n(by.get(c, 0)) for c in fields.KEPT_REASONS)
        + " |\n"
    )


def _lower(text: str) -> str:
    return text[:1].lower() + text[1:]


def hash_definitions(configs: Sequence[str]) -> str:
    """What each hash column holds, exactly: the text, the normalization, the encoding."""
    lines = [
        "**What each hash holds,** so that you can compute it yourself:",
        f"- `abstract_sha256` (works and abstracts): {_lower(fields.ABSTRACT_HASH)}.",
    ]
    if CHANGES in configs:
        lines.append(
            f"- The changes table's `old_value` and `new_value`: for a `title` row, "
            f"{fields.TITLE_HASH}; for an `abstract` row, the `abstract_sha256` of each; for a "
            f"`retagged` row, {fields.TEXT_KEY}."
        )
    lines += [
        f"- `codebook_hash`: {fields.CODEBOOK_HASH}.",
        f"- `unit_prompt_hash`: {fields.PROMPT_HASH}.",
    ]
    return "\n".join(lines)


def _date(text: str | None) -> str:
    return (text or "")[:16].replace("T", " ")


def update_values(manifest: Mapping[str, Any]) -> dict[str, str]:
    """The card's parts that differ between the first version and a monthly one: the runs, the
    texts sent, the changes row, the Updates section and the Zenodo sentence."""
    version = manifest["version"]
    tagged = manifest["facts"]["works"]["tagged"]
    u = manifest.get("update")
    monthly = (
        "- **Monthly:** the last 24 months are pulled again by publication date and compared "
        "with the previous version: new, changed and removed records, each a row of the "
        "changes table, with new works and works whose title or abstract changed in substance "
        "tagged by the frozen set-up under the re-tagging rule. A record OpenAlex no longer "
        "returns stays, flagged by `record_status`."
    )
    yearly = (
        "- **Yearly** (planned): a full pull from 2000-01-01, which catches changes to older "
        "records."
    )
    own_record = citation.version_doi(version) is not None
    lic = sjr_values(manifest)["deposit_licenses"]
    if own_record:
        deposit = (
            f"At its public release, this version's tables under {lic} are also deposited "
            "on Zenodo, whose record carries the DOI above; the abstracts, which keep their own "
            "licenses, are not."
        )
    elif citation.is_minor(version):
        deposit = (
            f"Version {version} is a minor release: its tables under {lic} are also deposited "
            "on Zenodo, as a version of the record of all versions, once it is released here; "
            "the abstracts, which keep their own licenses, are not."
        )
    else:
        deposit = (
            f"Version {version} is not deposited on Zenodo, which holds the minor releases only "
            f"(their tables under {lic}; the abstracts, which keep their own licenses, are not)."
        )
    if not u:
        return {
            "first_run_works": _n(tagged),
            "run_paragraph": (
                f"**The run.** {_n(tagged)} works in {FIRST_RUN[0]}.\nEvery work has every code: "
                f"no request failed and no answer was cut off. The cost was {FIRST_RUN[1]}."
            ),
            "update_texts_row": "",
            "changes_contents_row": "",
            "updates": "\n".join(
                [f"- **Version {version}** is the first release.", monthly, yearly]
            ),
            "zenodo_deposit": deposit,
        }
    d, t, prev = u["diff"], u["tagging"], u["previous_version"]
    nr = d["not_returned"]
    first = _n(u["first_run"]["works"])
    when = (
        f"from {_date(t['first_utc'])} to {_date(t['last_utc'])} UTC"
        if t["works"]
        else f"on {u['run_date']}"
    )
    waiting = (
        f"; {_n(u['pending'])} works wait for a later version (`tags_pending`), since the "
        "update's cost cap was reached"
        if u["pending"]
        else "; no work waits for tags"
    )
    changes_rows = manifest["facts"].get("changes", {}).get("rows", 0)
    carries = manifest.get("carries")
    updated = carries or version
    updates = [
        *carried_lines(version, carries, prev),
        f"- **Version {updated}** updates version {prev}. The works published from "
        f"{u['window']['from']} to {u['window']['to']} were pulled again from OpenAlex "
        f"{u.get('pulled') or 'on ' + u['run_date']} and compared with version {prev}: "
        f"{_n(d['new'])} new works; "
        f"{_n(d['title'])} with a changed title and {_n(d['abstract'])} with a changed "
        f"abstract; {_n(d['field'])} with a changed field of the tagging population; "
        f"{_n(sum(nr.values()))} not returned "
        f"({', '.join(f'{_n(v)} {k}' for k, v in nr.items())}). Each change is a row of the "
        f"changes table ({_n(changes_rows)} rows). A new `updated_date` alone is not a change: "
        "OpenAlex moves it for nearly every record each month, so it has no row; the works "
        "table holds each work's current one.",
        f"- **Tagged by this update:** {_n(t['works'])} works, {when}: {_n(t['new'])} new, "
        f"{_n(t['changed'])} whose title or abstract changed in substance (their old codes "
        f"are in the changes table) and {_n(t['entered'])} that joined the tagging "
        f"population{waiting}.",
        *kept_lines(u),
        monthly,
        yearly,
    ]
    return {
        "first_run_works": first,
        "run_paragraph": (
            f"**The runs.** Version 1.0.0's population run tagged {first} works in "
            f"{FIRST_RUN[0]}, for {FIRST_RUN[1]}; every work had every code. This version's "
            f"update tagged {_n(t['works'])} works {when}, in {t['slices']} slices, for "
            f"${t['cost']:.2f}, by the same frozen set-up{waiting}."
            + codes_by_run_sentence(u, manifest["facts"]["works"]["tagged"])
        ),
        "update_texts_row": "".join(
            f"| The works tagged by the monthly run of {r['run_date']}, {_n(r['works'])}, once "
            f"| the same, in {r['slices']} slices | {_date(r['first_utc'])} to "
            f"{_date(r['last_utc'])} UTC |\n"
            for r in update_runs(u)
        ),
        "changes_contents_row": (
            f"| **changes**: what changed since version {prev}"
            + (f" (version {carries}'s update, carried)" if carries else "")
            + f", one row per work and kind of change | {_n(changes_rows)} |\n"
        ),
        "updates": "\n".join(updates),
        "zenodo_deposit": deposit,
    }


def carried_lines(version: str, carries: str | None, prev: str) -> list[str]:
    """The Updates bullet of a version that carries an earlier version's data unchanged, and
    the sentence that its changes table is the diff since the last version on Zenodo and on
    Kaggle, when the carried table was compared with that version."""
    if not carries:
        return []
    from commatlas import kaggle_meta

    line = (
        f"- **Version {version}** holds version {carries}'s data unchanged: no new pull from "
        "OpenAlex and no tagging. It adds the SJR table, under CC BY-NC 4.0 by SCImago's "
        f"permission, and the card and `LICENSES.md` that describe it; every other table is "
        f"version {carries}'s, byte for byte, its changes table included."
    )
    if citation.version_doi(prev) is not None and prev in kaggle_meta.KAGGLE_VERSIONS:
        line += (
            f" That changes table is also everything that changed in the data since version "
            f"{prev}, the last version on Zenodo and on Kaggle: for anyone coming from either, "
            "it is the whole diff."
        )
    return [line]


def update_runs(u: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The monthly runs that sent works to the model, up to this version's (a record made
    before the runs were listed names this run only)."""
    if u.get("runs") is not None:
        return list(u["runs"])
    t = u["tagging"]
    if not t["works"]:
        return []
    return [{"run_date": u["run_date"], "works": t["works"], "slices": t["slices"],
             "first_utc": t["first_utc"], "last_utc": t["last_utc"]}]  # fmt: skip


def kept_lines(u: Mapping[str, Any]) -> list[str]:
    """The Updates bullet on the codes kept outside the tagging population."""
    kept = u.get("codes_kept")
    if kept is None:
        return []
    return [
        f"- **Codes kept:** {_n(kept['works'])} works tagged in version "
        f"{u['previous_version']} left the tagging population only because their abstract is "
        "gone or no longer English; they keep their codes (`codes_kept_reasons`, "
        "`codes_from_version`), and the changes table records what changed. A work that left it "
        "for another reason (its type, its journal's scope, its record merged, moved or deleted) "
        "lost its codes, which the changes table keeps (`untagged`)."
    ]


def codes_by_run_sentence(u: Mapping[str, Any], tagged: int) -> str:
    """Which runs made the version's codes: 1.0.0's population run and the monthly runs."""
    by = u.get("codes_by_run")
    if not by:
        return ""
    parts = [
        f"{_n(n)} from version 1.0.0's population run"
        if run == "population"
        else f"{_n(n)} from the monthly run of {run}"
        for run, n in sorted(by.items(), key=lambda kv: (kv[0] != "population", kv[0]))
    ]
    first, _, rest = parts[0].partition(" ")
    parts[0] = f"{first} have codes {rest}"
    listed = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return f" Of the {_n(tagged)} tagged works, {listed}."


def doi_note(version: str) -> str:
    """What the card says below the citation: where the DOI and the working copy are, and the
    DOI of all versions once Zenodo has published it."""
    if citation.doi_is_placeholder():
        return (
            "The DOI above is a placeholder: the dataset's DOI comes from its Zenodo record, "
            "reserved before the public release."
        )
    if citation.version_doi(version) is None and citation.is_minor(version):
        note = (
            f"Version {version} is a minor release: its own Zenodo record follows its release "
            f"on Hugging Face ({citation.URL}), and until then the DOI above is that of all "
            "versions."
        )
    elif citation.version_doi(version) is None:
        note = (
            f"Version {version} is a monthly update, kept on Hugging Face ({citation.URL}); "
            "Zenodo holds a record of its own for the minor releases only, so the DOI above is "
            "that of all versions."
        )
    else:
        note = (
            f"The DOI is that of version {version}'s Zenodo record. The working copy and the "
            f"monthly updates are on Hugging Face: {citation.URL}."
        )
    versions = citation.versions_line(version)
    return f"{note}\n\n{versions}" if versions else note


def _and(items: Sequence[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def config_values(manifest: Mapping[str, Any]) -> dict[str, str]:
    """The card's parts that follow the configurations: the file lists, and the gold table's
    rows and sentence, which change with whether it is switched on."""
    configs = list(manifest["configs"])
    gold = "gold" in configs
    rows = manifest["facts"]["gold"]["rows"]
    tags = len(fields.RELEASED_TAGS)
    return {
        "parquet_files": ", ".join(f"`{c}.parquet`" for c in configs),
        "csv_files": ", ".join(f"`{c}.csv.gz`" for c in configs),
        "other_configs": _and([f"`{c}`" for c in configs[1:]]),
        "ccby_tables": "The reliability and gold tables" if gold else "The reliability table",
        "gold_need_row": (
            f"| The gold set's agreed codes, to score the tags yourself | `gold.parquet` or "
            f"`gold.csv.gz` ({_n(rows)} works) | R, Python, Excel |\n"
            if gold
            else ""
        ),
        "gold_contents_row": (
            f"| **gold**: the compared gold works, with the codes on which the two coders agree "
            f"| {_n(rows)} |\n"
            if gold
            else ""
        ),
        "gold_sentence": (
            f"**The gold table.** `gold` holds the {_n(rows)} compared works, one row each, with "
            f"the agreed code of each of the {tags} released tags; a cell on which the two coders "
            "differ is empty. It names no coder, and both coders agreed to its release, so the "
            "tags can be scored again against the same gold standard."
            if gold
            else "**The gold codes** are not part of this release."
        ),
    }


def left_out_sentence(n: int) -> str:
    if not n:
        return ""
    return (
        f"**Left out:** {n} open-license abstracts whose text writes out an SJR quartile or "
        "rank beside the words SJR or SCImago (studies of journals, for example). The release "
        "carries no SJR value, third-party text included; `rebuild_abstracts.py` with "
        "`--abstracts` rebuilds them."
    )


SJR_COLUMNS_SCIMAGO = "`in_sjr_communication`, `sjr_quartile` and `sjr_edition`"
SJR_COLUMNS_IDS = "`name`, `journal_key`, `openalex_source_id` and `issn_l`"
CC_BY_NC_URL = "https://creativecommons.org/licenses/by-nc/4.0/"


def sjr_values(manifest: Mapping[str, Any]) -> dict[str, str]:
    """The card's and LICENSES.md's parts about SCImago's data: with the SJR table (from
    version 1.2.0 on) or without it. No quartile is written out (Q and a digit) in either."""
    if SJR not in manifest["configs"]:
        return {
            "sjr_need_row": "",
            "sjr_rebuild_what": "the SJR columns",
            "sjr_contents_row": "",
            "sjr_license_row": "",
            "sjr_card_license_row": "",
            "scimago_paragraph": (
                "**No SJR quartile, rank or value.** The journal list uses SCImago's "
                '"Communication" category, and the journals table says which journals are in '
                f"it, citing SCImago as it asks: {SCIMAGO_CITATION}. SCImago's legal notice asks "
                "for prior written permission to reproduce its data; this release carries no SJR "
                "quartile, rank or value. `rebuild_sjr.py` adds them from your own SCImago export."
            ),
            "sjr_section": f"Version {manifest['version']} has no SJR table.",
            "rebuild_sjr_adds": "SJR quartile, rank and edition,",
            "sjr_not_carried": (
                "No SJR quartile, rank or value. `rebuild_sjr.py` adds those columns from the "
                f"user's own SCImago export. Citation: {SCIMAGO_CITATION}."
            ),
            "deposit_licenses": "CC0 and CC BY",
            "cc_by_nc_link": "",
        }
    s = manifest["facts"]["sjr"]
    return {
        "sjr_need_row": (
            "| Each journal's membership in the SJR 2025 Communication category and its quartile "
            "there (CC BY-NC 4.0: non-commercial use, cite SCImago) | `sjr.parquet` or "
            f"`sjr.csv.gz` ({_n(s['rows'])} journals) | R, Python, Excel |\n"
        ),
        "sjr_rebuild_what": "the SJR ranks and values",
        "sjr_contents_row": (
            "| **sjr**: every row of the journals table, with its membership in the SJR "
            f"{s['edition']} Communication category and its quartile there (CC BY-NC 4.0) | "
            f"{_n(s['rows'])} |\n"
        ),
        "sjr_license_row": (
            "| `sjr.parquet`, `sjr.csv.gz` | **CC BY-NC 4.0** as a whole: SCImago's data "
            f"({SJR_COLUMNS_SCIMAGO}), redistributed by SCImago's permission of 2026-12-03, for "
            f"non-commercial use only, citing SCImago: {SCIMAGO_CITATION}. Its identifiers "
            f"({SJR_COLUMNS_IDS}), copied from the journals table, are **CC0 1.0** |\n"
        ),
        "sjr_card_license_row": (
            f"| The SJR table's SCImago fields ({SJR_COLUMNS_SCIMAGO}) | CC BY-NC 4.0, by "
            "SCImago's permission: non-commercial use only, citing SCImago. The table's "
            "identifiers are CC0 1.0 |\n"
        ),
        "scimago_paragraph": (
            "**SCImago's data.** The journal list uses SCImago's \"Communication\" category. By "
            "SCImago's permission, the SJR table carries two of its fields, each journal's "
            f"membership in the SJR {s['edition']} Communication category and its quartile there, "
            "for non-commercial use under CC BY-NC 4.0, citing SCImago (see The SJR table). No "
            "table carries a rank or an SJR value, and no other table carries a quartile; "
            "`rebuild_sjr.py` adds the rank and the SJR value, with the quartile and the "
            "edition, from your own SCImago export."
        ),
        "sjr_section": "\n".join(
            [
                f"`sjr.parquet` and `sjr.csv.gz` hold one row per row of the journals table "
                f"({_n(s['rows'])} rows), in its order: the journal's `name`, `journal_key`, "
                "`openalex_source_id` and `issn_l`, copied from the journals table, then "
                f"SCImago's two fields. `in_sjr_communication` is 1 for the {_n(s['in_category'])} "
                f'journals in the SCImago Journal Rank (SJR) {s["edition"]} "Communication" '
                f"subject category and 0 for the others; `sjr_quartile` is the journal's "
                f"{s['edition']} quartile in that category, as SCImago gives it, for "
                f"{_n(s['with_quartile'])} of them (SCImago gives the others none); `sjr_edition` "
                "names the edition. Join it to the works by `journal_key`.",
                "",
                f"**License: CC BY-NC 4.0** ({CC_BY_NC_URL}). SCImago allowed CommAtlas on "
                "2026-12-03 to redistribute these two fields, for the 2025 edition, provided the "
                "information is used for non-commercial purposes only and SCImago is properly "
                "cited. Cite SCImago as it confirmed:",
                "",
                f"> {SCIMAGO_CITATION}",
                "",
                "The table's identifiers, copied from the journals table, stay CC0 1.0. So do the "
                "journals table's `inclusion_reason` and the works table's `journal_origin` "
                "(`sjr`): they record CommAtlas's own selection rule, the journal list, and cite "
                "SCImago as it asks. **No table carries a rank or an SJR value,** and no table but "
                "this one carries a quartile.",
            ]
        ),
        "rebuild_sjr_adds": "SJR rank and SJR value, with the quartile and the edition,",
        "sjr_not_carried": (
            "No SJR rank and no SJR value, in any table, and no quartile outside the SJR table. "
            "`rebuild_sjr.py` adds the rank and the SJR value, with the quartile and the edition, "
            f"from the user's own SCImago export. Citation: {SCIMAGO_CITATION}."
        ),
        "deposit_licenses": "CC0, CC BY and CC BY-NC",
        "cc_by_nc_link": f"CC BY-NC 4.0: {CC_BY_NC_URL} .\n",
    }


def read_reliability(pack_dir: Path) -> list[dict[str, Any]]:
    return pq.read_table(Path(pack_dir) / "reliability.parquet").to_pylist()


def render(manifest: Mapping[str, Any], reliability: Sequence[Mapping[str, Any]]) -> str:
    return fill(TEMPLATE.read_text(encoding="utf-8"), values(manifest, reliability))


def render_licenses(manifest: Mapping[str, Any]) -> str:
    by = manifest["facts"]["abstracts"]["by_license"]
    return fill(
        LICENSES_TEMPLATE.read_text(encoding="utf-8"),
        {
            "version": manifest["version"],
            "xlsx_file": manifest["xlsx"]["file"],
            "cc_by": _n(by.get("cc-by", 0)),
            "cc_by_sa": _n(by.get("cc-by-sa", 0)),
            "public_domain": _n(by.get("public-domain", 0)),
            "scimago": SCIMAGO_CITATION,
            "changes_license_row": (
                "| `changes.parquet`, `changes.csv.gz` | **CC BY 4.0** as a whole (the old codes "
                "are CommAtlas's). Its ids, kinds, values and hashes are **CC0 1.0**, marked per "
                "column in `fields.csv` |\n"
                if CHANGES in manifest["configs"]
                else ""
            ),
            "gold_license_row": (
                "| `gold.parquet`, `gold.csv.gz` | **CC BY 4.0** (the agreed codes). Its `id` "
                "column is OpenAlex's, CC0 1.0 |\n"
                if "gold" in manifest["configs"]
                else ""
            ),
            **sjr_values(manifest),
        },
    )


# -- the checks -----------------------------------------------------------------------------------

_FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)
LOCAL_PATH = re.compile(r"/Users/|/Volumes/|~/research|/private/tmp|C:\\\\")
QUARTILE = re.compile(r"\bQ[1-4]\b")
SJR_VALUE = re.compile(r"(?i)\brank(?:ed)?\s+\d+\s+of\s+\d+|\bSJR\b[^.\n]{0,12}\b\d+[.,]\d{2,}")


def front_matter(text: str) -> dict[str, Any] | None:
    m = _FRONT.match(text)
    if not m:
        return None
    data = yaml.safe_load(m.group(1))
    return data if isinstance(data, dict) else None


def text_problems(name: str, text: str) -> list[str]:
    """What no text file of the pack may hold: an internal number, a local path, an SJR
    quartile or rank written out, or a raw HTML tag (Markdown files)."""
    out = []
    body = text
    if INTERNAL_NUMBER.search(body):
        out.append(f"{name}: holds an internal number ({INTERNAL_NUMBER.search(body).group(0)!r})")
    if LOCAL_PATH.search(body):
        out.append(f"{name}: holds a local path")
    if QUARTILE.search(body):
        out.append(f"{name}: holds a quartile (Q1 to Q4)")
    if SJR_VALUE.search(body):
        out.append(f"{name}: holds what looks like an SJR rank or value")
    if name.endswith(".md"):
        out += hfpage.tag_problems(name, text)
    return out


def card_problems(text: str, manifest: Mapping[str, Any], pack_files: Sequence[str]) -> list[str]:
    """Every rule the card must pass; empty when it passes."""
    out = []
    head = front_matter(text)
    if head is None:
        return ["README.md: no YAML header"]
    if head.get("license") != "other":
        out.append("README.md: license must be 'other' (the tables carry several licenses)")
    if head.get("license_name") != LICENSE_NAME:
        out.append(f"README.md: license_name must be {LICENSE_NAME}")
    if head.get("license_link") != LICENSE_LINK:
        out.append(f"README.md: license_link must be {LICENSE_LINK} (an https address)")
    if LICENSE_FILE not in pack_files:
        out.append(f"README.md: license_link points at {LICENSE_FILE}, which is not in the pack")
    rows = manifest["facts"]["works"]["works"]
    if head.get("size_categories") != [size_category(rows)]:
        out.append(f"README.md: size_categories must be {size_category(rows)}")
    configs = head.get("configs") or []
    names = [c.get("config_name") for c in configs]
    if names != list(manifest["configs"]):
        out.append(f"README.md: the configurations are {names}, not {manifest['configs']}")
    for c in configs:
        for d in c.get("data_files") or []:
            path = d.get("path", "")
            if not path.endswith(".parquet"):
                out.append(
                    f"README.md: config {c.get('config_name')} points at {path}, not Parquet"
                )
            elif path not in pack_files:
                out.append(
                    f"README.md: config {c.get('config_name')} points at {path}, not in the pack"
                )
    defaults = [c.get("config_name") for c in configs if c.get("default")]
    if defaults != ["works"]:
        out.append("README.md: works must be the one default configuration")
    if _PLACEHOLDER.search(text):
        out.append("README.md: a template placeholder is left")
    if "**DRAFT.**" in text:
        out.append("README.md: the DRAFT mark is still there")
    if citation.doi_is_placeholder() or citation.DOI_PLACEHOLDER in text:
        out.append("README.md: the DOI is still the placeholder")
    elif citation.doi_url(citation.cite_doi(manifest["version"])) not in text:
        out.append(
            f"README.md: the DOI {citation.doi_url(citation.cite_doi(manifest['version']))} is "
            "missing"
        )
    versions = citation.versions_line(manifest["version"])
    if versions and versions not in text:
        out.append("README.md: the line with the DOI of all versions is missing")
    found = [h for h in hfpage.card_headings(text) if h in HEADINGS]
    if found != list(HEADINGS):
        out.append("README.md: the headings are not the card's, in order")
    level2 = [h for h in hfpage.card_headings(text)][1:2]
    if level2 != ["Start here"]:
        out.append("README.md: 'Start here' is not the first section")
    if citation.apa(manifest["version"]) not in text:
        out.append("README.md: the APA citation differs from citation.py's")
    if citation.bibtex(manifest["version"]) not in text:
        out.append("README.md: the BibTeX entry differs from citation.py's")
    if SCIMAGO_CITATION not in text:
        out.append("README.md: the SCImago citation is missing")
    for tag in fields.NOT_RELEASED:
        if f"`{tag}`" not in text:
            out.append(f"README.md: the tag not released {tag} is not listed with its figures")
    out += text_problems("README.md", text)
    return out


def write_card(pack_dir: Path, manifest: Mapping[str, Any]) -> None:
    pack_dir = Path(pack_dir)
    (pack_dir / "README.md").write_text(
        render(manifest, read_reliability(pack_dir)), encoding="utf-8"
    )


def write_licenses(pack_dir: Path, manifest: Mapping[str, Any]) -> None:
    (Path(pack_dir) / "LICENSES.md").write_text(render_licenses(manifest), encoding="utf-8")
