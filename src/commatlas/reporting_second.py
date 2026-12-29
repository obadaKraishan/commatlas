"""The second coding of the reporting study's gold set, and the check of the source
(``docs/reporting-study.md``, sections 6 and 7, and section 10, items 22 to 25).

- **A second person** gets two folders, each whole on its own: first the pilot's 20 works, as
  training, then the 50 gold works. Both are made from the texts; the pilot's own files and the
  first coder's sheet are only read. ``zip`` packs a folder, and refuses one that holds anything
  else than its pages, the guide and a blank sheet.
- **The training's differences** (``training-compare``) go on a page for that person: their code,
  the decided one, and the codebook's rule. It is no result.
- **Without a second person** the first coder codes the same 50 works again (``again-kit``), at
  least two weeks after the lock of the first sheet.
- **The check of the source** (``source-kit``, ``source-check``) waits for the lock of the first
  coder's sheet, because the article's own page would influence the coding.

Nothing here prints a title, a text, a code or a note.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
import zipfile
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from commatlas import coding
from commatlas import reporting_coding as kit
from commatlas import reporting_gold as gold
from commatlas.config import Paths
from commatlas.reporting import COMPUTATIONAL, CONTENT_ANALYSIS, OTHER, ReportingError
from commatlas.reporting_cli import (
    EXIT_ERROR,
    _pilot_ids,
    _study_codebook,
    local,
    pilot_dir,
    store,
)
from commatlas.reporting_stats import wilson
from commatlas.usage import utc_now

#: How long the first coder waits before coding the same works again.
WAIT = timedelta(days=14)
#: The works whose own page is opened, by group (section 7).
SOURCE = {CONTENT_ANALYSIS: 15, COMPUTATIONAL: 8, OTHER: 7}
TRAINING, GOLD = "training", "gold"
CODER = "coder_2"


def training_dir(paths: Paths) -> Path:
    """The training's folder: beside the pilot's, which it never writes to."""
    return store(paths).root / "training"


def handed_over(paths: Paths, part: str) -> Path:
    """The folder that a second person gets."""
    root = training_dir(paths) if part == TRAINING else gold.gold_dir(paths)
    return root / f"for_{CODER}"


def training_ids(paths: Paths) -> list[str]:
    return kit.sheet_order(_pilot_ids(paths), TRAINING)


# -- the two folders ------------------------------------------------------------------------------


def cmd_kit(args: argparse.Namespace, paths: Paths) -> int:
    """A folder of its own for a second person: the training's 20 works, or the 50 gold works."""
    if args.part == GOLD:
        if not gold.pushed(gold.gold_path(paths)):
            raise ReportingError("the gold set is not public yet: commit and push it first")
        ids = gold.sheet_ids(paths, gold.SECOND_PERSON)
    else:
        ids = training_ids(paths)
    folder = handed_over(paths, args.part)
    gold.write_kit(paths, Path(args.works), folder, ids, coder=CODER, name=CODER)
    print(f"  the folder: {folder}. Nothing was sent")
    return 0


def packed_files(folder: Path, ids: Sequence[str], codebook: Any) -> list[Path]:
    """The files of a folder that is handed over, or a refusal: exactly its pages, their list, the
    guide and the blank sheet."""
    sheet = folder / "sheets" / f"{CODER}.xlsx"
    wanted = {folder / "pages" / f"{w}.html" for w in ids}
    wanted |= {folder / "pages" / "index.html", folder / "guide.html", sheet}
    there = {p for p in folder.rglob("*") if p.is_file() and p.name != ".DS_Store"}
    if there != wanted:
        raise ReportingError(
            f"{folder.name} holds {len(there - wanted)} other files and lacks "
            f"{len(wanted - there)}: nothing was packed"
        )
    if kit.coded_cells(sheet, codebook):
        raise ReportingError("the sheet in the folder is not blank: nothing was packed")
    return sorted(wanted)


def cmd_zip(args: argparse.Namespace, paths: Paths) -> int:
    """Pack one of the two folders into a zip on the computer's own disk. It sends nothing."""
    folder = handed_over(paths, args.part)
    ids = training_ids(paths)
    if args.part == GOLD:
        ids = gold.sheet_ids(paths, gold.SECOND_PERSON)
    files = packed_files(folder, ids, _study_codebook()[0])
    name = f"{args.part}_{len(ids)}_works"
    out = local(paths) / f"for-{CODER}" / f"{name}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path in files:
            z.write(path, f"{name}/{path.relative_to(folder).as_posix()}")
    print(f"{len(files)} files, {out.stat().st_size / 1e6:.1f} MB: {out}")
    return 0


# -- the training's differences -------------------------------------------------------------------


def _code_text(variable: Any, code: str) -> str:
    said = {c.code: c.definition for c in variable.categories}.get(code, "")
    return f"<p><code>{html.escape(code)}</code>: {html.escape(str(said or ''))}</p>"


def differences_page(rows: Sequence[kit.Difference], codebook: Any, label: str, works: int) -> str:
    """The training's differences for the person who coded: both codes and the codebook's rule."""
    parts = []
    for d in rows:
        v = codebook.variable(d.variable)
        rules = "".join(f"<li>{html.escape(str(r))}</li>" for r in v.decision_rules or ())
        parts.append(
            f'<h2><a href="for_{CODER}/pages/{d.id}.html">{d.id}</a>: <code>{v.name}</code></h2>'
            f"<p><b>Your code</b></p>{_code_text(v, d.codes[CODER])}"
            f"<p><b>The decided code</b></p>{_code_text(v, d.codes['decided'])}"
            f"<p><b>The codebook</b></p><p>{html.escape(str(v.definition))}</p>"
            f"<p>{html.escape(str(v.instructions or ''))}</p><ul>{rules}</ul>"
        )
    return (
        kit._head("Training: the differences", coding.GUIDE_STYLE)
        + "<body>\n<h1>Training: the differences</h1>\n"
        + f'<p class="meta">{works} works, {html.escape(label)}. This is training, and no '
        "result: nothing on this page is counted or reported.</p>\n" + "\n".join(parts) + "\n"
        "</body>\n</html>\n"
    )


def cmd_training_compare(args: argparse.Namespace, paths: Paths) -> int:
    """The second person's training codes beside the decided ones: counts here, and a page with
    each difference and the codebook's rule for that person."""
    codebook, label = _study_codebook()
    ids, sheet = training_ids(paths), Path(args.sheet)
    rows = gold.read_rows(sheet)
    state = gold.sitting(rows, ids, codebook)
    checked = kit.check_sheet(rows, ids, codebook)
    if checked.problems or checked.coder != CODER or checked.label != label:
        for problem in state.problems:
            print(f"  {problem}")
        for w in ids:
            cells = [*state.missing.get(w, []), *state.wrong.get(w, [])]
            if cells:
                print(f"  {w}: look at {', '.join(cells)}")
        if state.not_started:
            print(f"  not started: {state.not_started}")
        raise ReportingError(f"the training sheet is not a complete one of {CODER}")
    path = pilot_dir(paths) / "checks" / "setups.decided.codes.json"
    decided = json.loads(path.read_text(encoding="utf-8"))
    names = [v.name for v in codebook.variables]
    sides = {CODER: checked.codes, "decided": {w: decided[w] for w in checked.codes}}
    found = kit.differences(sides, names)
    out = training_dir(paths) / f"{CODER}.differences.html"
    page = differences_page(found, codebook, label, len(checked.codes))
    out.write_text(page, encoding="utf-8")
    by_variable = Counter(d.variable for d in found)
    print(
        f"training: {len(checked.codes)} works, {len(checked.cannot_code)} not codable; "
        f"{len(found)} differences in {len({d.id for d in found})} works. It is no result"
    )
    for name in names:
        if by_variable[name]:
            print(f"  {name}: {by_variable[name]}")
    print(f"  the page for {CODER}: {out}")
    return 0


# -- the first coder's second coding --------------------------------------------------------------


def cmd_again_kit(args: argparse.Namespace, paths: Paths) -> int:
    """The blank sheet for the first coder's second coding of the 50 works."""
    gold.locked_sheet(paths, gold.FIRST)
    locks = gold.read_locks(paths)
    if gold.SECOND_PERSON in locks:
        raise ReportingError("a second person's sheet is locked: no second coding is needed")
    locked = datetime.strptime(locks[gold.FIRST]["locked_utc"], "%Y-%m-%dT%H:%M:%SZ")
    first_day = locked.replace(tzinfo=timezone.utc) + WAIT
    if utc_now() < first_day:
        raise ReportingError(
            f"not before {first_day:%Y-%m-%d %H:%M} UTC: two weeks after the first sheet's lock"
        )
    codebook, label = _study_codebook()
    sheet = gold.gold_dir(paths) / "sheets" / f"{gold.AGAIN}.xlsx"
    if sheet.exists():
        raise ReportingError(f"{sheet.name} is there already: it is never written over")
    ids = gold.sheet_ids(paths, gold.AGAIN)
    coder = gold.CODER[gold.AGAIN]
    kit.write_sheet(sheet, ids, codebook, coder=coder, label=label, pages="../pages")
    print(f"  {len(ids)} works, to be coded without a look at the first sheet: {sheet}")
    return 0


# -- the check of the source ----------------------------------------------------------------------

OPENED, YES, NOT_AVAILABLE = "opened", "yes", "not_available"
MISSING = "missing"
ARTICLE = "article"


def source_works(works: Sequence[Mapping[str, Any]]) -> list[str]:
    """The gold works whose own page is opened: by group, the first in the order of
    ``SEED:source:ID``; then in an order that shows nothing of the groups."""
    out: list[str] = []
    for group, n in SOURCE.items():
        ids = [r["id"] for r in works if r["group"] == group]
        out += sorted(ids, key=lambda i: gold._place("source", i))[:n]
    return kit.sheet_order(out, "source")


def article_links(works_table: Path, ids: Sequence[str]) -> dict[str, str]:
    """Each article's own page: its DOI, or the landing page that the public version holds."""
    import pyarrow.parquet as pq

    columns = ["id", "doi", "landing_page_url"]
    table = pq.read_table(works_table, columns=columns, filters=[("id", "in", list(ids))])
    return {
        r["id"]: f"https://doi.org/{r['doi']}" if r["doi"] else r["landing_page_url"] or ""
        for r in table.to_pylist()
    }


def write_source_sheet(
    path: Path, ids: Sequence[str], links: Mapping[str, str], codebook: Any
) -> None:
    """The sheet of the check: a work, its page here, the article's own page, and one cell for each
    variable, marked when something it needs stands there and is missing in the text."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    names = [v.name for v in codebook.variables]
    wb = Workbook()
    ws = wb.active
    ws.title = coding.SHEET_NAME
    ws.append(["id", ARTICLE, OPENED, *names, kit.NOTES])
    ranges = kit._lists(wb, {OPENED: (YES, NOT_AVAILABLE), MISSING: (MISSING,)})
    for i, w in enumerate(ids, start=2):
        ws.cell(row=i, column=1, value=w).hyperlink = f"../pages/{w}.html"
        ws.cell(row=i, column=2, value="the article's own page").hyperlink = links[w] or None
        for column in (1, 2):
            ws.cell(row=i, column=column).font = Font(color="0563C1", underline="single")
    last = len(ids) + 1
    help_ = "yes: you opened the article's own page. not_available: it cannot be read."
    kit._dropdown(ws, f"C2:C{last}", ranges[OPENED], OPENED, help_)
    end = ws.cell(row=last, column=3 + len(names)).coordinate
    help_ = "missing: something this variable needs stands on that page and not in the text."
    kit._dropdown(ws, f"D2:{end}", ranges[MISSING], "missing in the text", help_)
    kit._dress(ws, {"id": 14, ARTICLE: 24, kit.NOTES: 45})
    kit._save(wb, path)


def source_sheet(paths: Paths) -> Path:
    return gold.gold_dir(paths) / "sheets" / "source.xlsx"


def cmd_source_kit(args: argparse.Namespace, paths: Paths) -> int:
    """The 30 works and the sheet for the check of the source, after the first coder's lock."""
    gold.locked_sheet(paths, gold.FIRST)
    sheet = source_sheet(paths)
    if sheet.exists():
        raise ReportingError(f"{sheet.name} is there already: it is never written over")
    ids = source_works(gold.gold_works(paths))
    links = article_links(Path(args.works), ids)
    if lost := [w for w in ids if not links.get(w)]:
        raise ReportingError(f"no address for the article's own page: {', '.join(lost)}")
    write_source_sheet(sheet, ids, links, _study_codebook()[0])
    print(f"  {len(ids)} works: {sheet}")
    return 0


def check_source(
    rows: Sequence[Mapping[str, str]], ids: Sequence[str], names: Sequence[str]
) -> tuple[dict[str, Any], list[str]]:
    """The check of the source in counts, and what is wrong with its sheet."""
    by_id = {r.get("id", ""): r for r in rows}
    problems = [f"{w}: its row is missing" for w in ids if w not in by_id]
    if len(rows) != len(ids):
        problems.append(f"the sheet has {len(rows)} rows, not {len(ids)}")
    opened, lacking, by_variable = 0, 0, Counter[str]()
    for w in ids:
        r = by_id.get(w, {})
        marks = [n for n in names if r.get(n)]
        if r and r.get(OPENED) not in (YES, NOT_AVAILABLE):
            problems.append(f"{w}: {OPENED} is blank or not from the list")
        if any(r[n] != MISSING for n in marks) or (marks and r.get(OPENED) != YES):
            problems.append(f"{w}: its marks do not fit")
        if r.get(OPENED) == YES:
            opened += 1
            lacking += bool(marks)
            by_variable.update(marks)
    counts = {
        "works": len(ids),
        "opened": opened,
        "not_available": len(ids) - opened,
        "something_missing_in_the_text": lacking,
        "by_variable": {n: by_variable[n] for n in names if by_variable[n]},
    }
    return counts, problems


def cmd_source_check(args: argparse.Namespace, paths: Paths) -> int:
    """The result of the check of the source: a share with its Wilson interval, and counts."""
    sheet = source_sheet(paths)
    if not sheet.is_file():
        raise ReportingError("there is no sheet for the check of the source yet")
    names = [v.name for v in _study_codebook()[0].variables]
    ids = source_works(gold.gold_works(paths))
    counts, problems = check_source(gold.read_rows(sheet), ids, names)
    for problem in problems:
        print(f"  {problem}", file=sys.stderr)
    if problems:
        return EXIT_ERROR
    n = counts["opened"]
    if n:
        share = counts["something_missing_in_the_text"] / n
        low, high = wilson(share, n)
        counts |= {"share": share, "low": low, "high": high}
    out = paths.results / "reporting_source_check_v1.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(counts, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(counts, indent=1))
    print(f"  no code is changed because of it. {out}")
    return 0


def add_commands(sub: Any) -> None:
    def works_arg(p: argparse.ArgumentParser) -> None:
        p.add_argument("--works", required=True, help="the works table of version 1.2.0 (Parquet)")

    p = sub.add_parser("kit", help="a second person's folder: pages, guide, blank sheet")
    p.add_argument("part", choices=(TRAINING, GOLD))
    works_arg(p)
    p.set_defaults(func=cmd_kit)
    p = sub.add_parser("zip", help="pack one of the two folders; it sends nothing")
    p.add_argument("part", choices=(TRAINING, GOLD))
    p.set_defaults(func=cmd_zip)
    p = sub.add_parser("training-compare", help="the training sheet beside the decided codes")
    p.add_argument("sheet", help="the sheet that came back (.xlsx)")
    p.set_defaults(func=cmd_training_compare)
    p = sub.add_parser("again-kit", help="the first coder's second sheet, two weeks after the lock")
    p.set_defaults(func=cmd_again_kit)
    p = sub.add_parser(
        "source-kit", help="the 30 works for the check of the source, after the lock"
    )
    works_arg(p)
    p.set_defaults(func=cmd_source_kit)
    p = sub.add_parser("source-check", help="the check of the source in counts")
    p.set_defaults(func=cmd_source_check)
