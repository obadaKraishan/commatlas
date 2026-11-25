"""The coding kit: blank coding sheets for the pilot and the gold set, their checks, and the
coder guide (P18).

The sheets hold titles and abstracts, so they live in ``data/interim/coding/`` (gitignored)
and go to coders as files, never through the repository. Every sheet is rebuilt from the
tracked design file (``data/gold/samples_<version>.csv``: ids, cells and weights), so the same
works come back in the same seeded order; nothing is redrawn.

- **The CSV sheet** (``<sample>_<version>.csv``) is the master copy, with every column.
- **The xlsx sheet** (``<sample>_<version>_<coder>.xlsx``) is what a coder fills. It shows
  the id, the title, the abstract, the codebook's variables and the notes, with a dropdown of
  codes per variable. The journal, the year and the bookkeeping columns are hidden.
- **The check** (``check_rows``) reads a returned sheet and reports problems by work id and
  variable. It never prints a title, an abstract or a note.
- **The cannot-code mark.** A coder who cannot code a work (its abstract is not in English, or
  there is no usable abstract) leaves its codes at their start and sets ``cannot_code``. It is
  a sheet column, not a codebook variable.
"""

from __future__ import annotations

import csv
import html
import os
import re
import shutil
import subprocess
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: The columns of a coding sheet around the codebook's variables.
LEAD_COLUMNS = ["id", "journal", "year", "title", "abstract"]
TRAIL_COLUMNS = ["coder", "provenance", "codebook", "cannot_code", "notes"]
SAMPLES = ("pilot", "gold")
#: Hidden in the xlsx sheet. Coders see only the unit the codebook defines, the title and the
#: abstract, which is also all a model will see.
HIDDEN_COLUMNS = ("journal", "year", "coder", "provenance", "codebook")
WRAPPED_COLUMNS = ("title", "abstract", "notes")
WIDTHS = {"id": 13, "title": 45, "abstract": 90, "cannot_code": 20, "notes": 35}
METHOD_PREFIX = "method_"
#: The prefilled value of the method flags.
FLAG_DEFAULT = "absent"
#: Codes that the cross-variable rules name (codebook 1.0).
NOT_COMMUNICATION, THEORETICAL, MIXED_METHODS = "not_communication", "theoretical", "mixed_methods"
OTHER_METHOD = "other"
PROVENANCE = "human_written"
#: The ``cannot_code`` column: blank, or why the row is not coded. ``other`` needs a note.
CANNOT_CODE = "cannot_code"
CANNOT_CODE_VALUES = ("not_english", "no_usable_abstract", "other")
NOT_ENGLISH, OTHER_REASON = "not_english", "other"
#: A note that says a work is not in English, for the sheets made before the ``cannot_code``
#: column existed (the two pilot v1 sheets): "not English", "non-English", or the name of a
#: language other than English.
NOT_ENGLISH_NOTE_RE = re.compile(
    r"\b(?:not|non)[\s-]*(?:in\s+)?english\b|\bisn'?t\s+(?:in\s+)?english\b|"
    r"\b(?:danish|norwegian|swedish|finnish|icelandic|german|dutch|french|spanish|portuguese|"
    r"italian|catalan|romanian|polish|czech|slovak|slovenian|croatian|serbian|bosnian|"
    r"hungarian|lithuanian|latvian|estonian|russian|ukrainian|bulgarian|greek|turkish|arabic|"
    r"persian|hebrew|chinese|japanese|korean|indonesian|malay|vietnamese|thai)\b",
    re.IGNORECASE,
)
SHEET_NAME, CODES_NAME, ABOUT_NAME = "coding", "codes", "about"
CODER_RE = re.compile(r"^[A-Za-z]{2,4}$")
WORK_ID_RE = re.compile(r"^W\d+$")
#: A value that looks like a code; anything else is never printed, since it could be text.
CODE_LIKE_RE = re.compile(r"^[A-Za-z0-9_\-]{1,40}$")


class CodingError(ValueError):
    """A coding sheet or design file that cannot be used."""


def sheet_columns(variables: Sequence[str]) -> list[str]:
    return [*LEAD_COLUMNS, *variables, *TRAIL_COLUMNS]


def read_design(path: Path) -> list[dict[str, str]]:
    """The design file's rows: one per sampled work, with its sample, cell, weight and seed."""
    with Path(path).open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows or not {"id", "sample", "seed"} <= set(rows[0]):
        raise CodingError(f"{path} is not a design file (it needs id, sample and seed columns)")
    return rows


def design_seed(design: Sequence[dict[str, str]]) -> int:
    seeds = {r["seed"] for r in design}
    if len(seeds) != 1:
        raise CodingError(f"the design file has {len(seeds)} seeds; expected one")
    return int(seeds.pop())


def _blank(variable: str) -> str:
    return FLAG_DEFAULT if variable.startswith(METHOD_PREFIX) else ""


def at_start(variable: str, value: str) -> bool:
    """Whether a cell is still at its starting state: empty, or "absent" in a method flag."""
    return (value or "") in ("", _blank(variable))


def row_is_blank(row: Mapping[str, str], variables: Sequence[str]) -> bool:
    """Whether every content cell of a row is still at its starting state."""
    return all(at_start(v, row.get(v, "")) for v in variables)


def cannot_code_of(row: Mapping[str, str], variables: Sequence[str], *, has_column: bool) -> str:
    """The row's cannot-code mark, or "".

    On a sheet with the ``cannot_code`` column, it is that column's value. On a sheet made
    before the column existed (the two pilot v1 sheets, which are never rewritten), a row whose
    content cells are all at their start and whose note says the work is not in English counts
    as ``not_english``."""
    if has_column:
        return (row.get(CANNOT_CODE) or "").strip()
    if row_is_blank(row, variables) and NOT_ENGLISH_NOTE_RE.search(row.get("notes") or ""):
        return NOT_ENGLISH
    return ""


def coded_cells(path: Path, variables: Sequence[str]) -> int:
    """How many variable cells of an existing sheet (CSV or xlsx) hold more than the blank
    prefill: anything but an empty cell, or anything but "absent" in a method flag."""
    return sum(
        1
        for row in read_sheet(path)
        for v in variables
        if (row.get(v) or "") not in ("", _blank(v))
    )


# -- reading a sheet ---------------------------------------------------------------------------


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def read_sheet(path: Path) -> list[dict[str, str]]:
    """The rows of a coding sheet, as text: an .xlsx (its ``coding`` sheet, or the first) or a
    .csv. Empty rows are skipped."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            ws = wb[SHEET_NAME] if SHEET_NAME in wb.sheetnames else wb.worksheets[0]
            values = ws.iter_rows(values_only=True)
            header = [_text(h) for h in next(values, ())]
            rows = [
                {h: _text(v) for h, v in zip(header, row, strict=False) if h}
                for row in values
                if row and any(_text(v) for v in row)
            ]
        finally:
            wb.close()
        return rows
    if suffix == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as handle:
            return [
                {k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(handle)
            ]
    raise CodingError(f"{path.name}: a coding sheet is an .xlsx or a .csv file")


# -- the xlsx sheet ----------------------------------------------------------------------------


def write_xlsx(
    path: Path,
    rows: Sequence[Mapping[str, Any]],
    codebook: Any,
    *,
    coder: str,
    sample: str,
    codebook_label: str,
    about_lines: Sequence[tuple[str, str]] = (),
) -> None:
    """Write a coder's sheet: the rows of the CSV sheet, in its order, with dropdowns.

    The dropdowns validate against ranges of a hidden ``codes`` sheet, not inline lists, which
    Excel caps at 255 characters; Google Sheets keeps range validations on import.
    ``about_lines`` go at the top of the about sheet, under its title (the recheck's read-me).
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    if not CODER_RE.match(coder):
        raise CodingError(f"the coder is given by 2 to 4 letters (initials), not {coder!r}")
    variables = [v.name for v in codebook.variables]
    columns = sheet_columns(variables)
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_NAME
    ws.append(columns)
    for row in rows:
        out: list[Any] = []
        for col in columns:
            value: Any = row.get(col, "")
            if col == "coder":
                value = coder
            elif col == "provenance":
                value = value or PROVENANCE
            elif col in variables and not value:
                value = _blank(col)
            elif col == "year" and str(value).isdigit():
                value = int(value)
            out.append(value)
        ws.append(out)

    codes = wb.create_sheet(CODES_NAME)
    for j, v in enumerate(codebook.variables, start=1):
        codes.cell(row=1, column=j, value=v.name)
        for i, code in enumerate(v.codes, start=2):
            codes.cell(row=i, column=j, value=code)
    mark_col = len(codebook.variables) + 1
    codes.cell(row=1, column=mark_col, value=CANNOT_CODE)
    for i, value in enumerate(CANNOT_CODE_VALUES, start=2):
        codes.cell(row=i, column=mark_col, value=value)
    codes.sheet_state = "hidden"

    last = max(len(rows) + 1, 2)
    for j, v in enumerate(codebook.variables, start=1):
        src = get_column_letter(j)
        dv = DataValidation(
            type="list",
            formula1=f"{CODES_NAME}!${src}$2:${src}${len(v.codes) + 1}",
            allow_blank=True,
            showErrorMessage=True,
            errorStyle="stop",
            errorTitle="Not a code",
            error=f"Choose one of the codes of {v.name} from the list.",
            showInputMessage=True,
            promptTitle=v.name[:32],
            prompt=str(v.label)[:255],
        )
        col = get_column_letter(columns.index(v.name) + 1)
        dv.add(f"{col}2:{col}{last}")
        ws.add_data_validation(dv)
    src = get_column_letter(mark_col)
    dv = DataValidation(
        type="list",
        formula1=f"{CODES_NAME}!${src}$2:${src}${len(CANNOT_CODE_VALUES) + 1}",
        allow_blank=True,
        showErrorMessage=True,
        errorStyle="stop",
        errorTitle="Not a reason",
        error="Leave it blank, or choose not_english, no_usable_abstract or other.",
        showInputMessage=True,
        promptTitle="cannot code",
        prompt=(
            "Only for a work you cannot code: leave its codes at their start and choose why. "
            "For other, say why in notes."
        ),
    )
    col = get_column_letter(columns.index(CANNOT_CODE) + 1)
    dv.add(f"{col}2:{col}{last}")
    ws.add_data_validation(dv)

    bold, grey = Font(bold=True), PatternFill("solid", fgColor="DDDDDD")
    top, wrapped = Alignment(vertical="top"), Alignment(vertical="top", wrap_text=True)
    for j, name in enumerate(columns, start=1):
        letter = get_column_letter(j)
        dim = ws.column_dimensions[letter]
        dim.width = WIDTHS.get(name, max(14, min(len(name) + 2, 30)))
        dim.hidden = name in HIDDEN_COLUMNS
        head = ws.cell(row=1, column=j)
        head.font, head.fill, head.alignment = bold, grey, wrapped
        for i in range(2, len(rows) + 2):
            ws.cell(row=i, column=j).alignment = wrapped if name in WRAPPED_COLUMNS else top
    ws.freeze_panes = "B2"

    about = wb.create_sheet(ABOUT_NAME, 1)
    for line in (
        ("CommAtlas coding sheet", ""),
        *about_lines,
        ("sample", sample),
        ("coder", coder),
        ("works", len(rows)),
        ("codebook", codebook_label),
        ("how to code", "Read coder-guide.pdf first. Code on the coding sheet, one row at a time."),
        (
            "method flags",
            f'They start as "{FLAG_DEFAULT}". Set each method the work uses to "present".',
        ),
        (
            "main method",
            "theoretical only for a not_empirical work; mixed_methods only when two or more "
            "method flags are present; otherwise a method whose flag is present.",
        ),
        (
            "cannot code",
            "Only for a work you cannot code: leave every code at its start and choose why in "
            "cannot_code: not_english (the abstract is not in English), no_usable_abstract, or "
            "other (then say why in notes). A work whose title is not in English is coded from "
            "its English abstract.",
        ),
        ("notes", "Remarks go in the notes column, never in a code cell."),
    ):
        about.append(list(line))
    about["A1"].font = bold
    about.column_dimensions["A"].width = 16
    about.column_dimensions["B"].width = 100
    wb.active = 0
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.stem + ".tmp.xlsx")
    wb.save(tmp)
    tmp.replace(path)


# -- the check ---------------------------------------------------------------------------------


@dataclass
class Problem:
    """One problem in a returned sheet: a work id (or "row N", or "sheet"), a variable, and
    what is wrong. It never carries a title, an abstract or a note."""

    where: str
    variable: str
    message: str

    def __str__(self) -> str:
        return f"{self.where} {self.variable}: {self.message}"


@dataclass
class CheckResult:
    rows: int
    sample: str = ""
    expected: int = 0
    coders: Counter[str] = field(default_factory=Counter)
    labels: Counter[str] = field(default_factory=Counter)
    not_coded: Counter[str] = field(default_factory=Counter)
    cannot_code: Counter[str] = field(default_factory=Counter)
    cannot_code_from_notes: int = 0
    problems: list[Problem] = field(default_factory=list)


def rule_problems(values: Mapping[str, str]) -> list[tuple[str, str]]:
    """The cross-variable rules reliacode cannot express yet (docs/codebook.md), over the valid
    codes of one row. A rule is skipped while the variables it compares are not coded; the
    mixed_methods rule counts the method flags marked present.

    - The secondary topics differ from the primary topic and from each other, unless none, and
      secondary_topic_2 is none when secondary_topic_1 is.
    - A not_communication work has none for both secondary topics.
    - primary_method is theoretical if and only if the work is not_empirical.
    - mixed_methods needs at least two flags marked present; any other main method is a method
      whose flag is present.
    """
    out = []
    primary = values.get("primary_topic", "")
    s1, s2 = values.get("secondary_topic_1", ""), values.get("secondary_topic_2", "")
    for name, code in (("secondary_topic_1", s1), ("secondary_topic_2", s2)):
        if code and code != "none" and code == primary:
            out.append((name, f"repeats primary_topic ({code})"))
        elif code and code != "none" and primary == NOT_COMMUNICATION:
            out.append((name, f"is {code}, but a {NOT_COMMUNICATION} work has no secondary topic"))
    if s1 and s2 and s2 != "none" and s1 == s2:
        out.append(("secondary_topic_2", f"repeats secondary_topic_1 ({s2})"))
    if s1 == "none" and s2 and s2 != "none":
        out.append(("secondary_topic_2", "is a topic while secondary_topic_1 is none"))
    method, empirical = values.get("primary_method", ""), values.get("empirical", "")
    if method == THEORETICAL:
        if empirical == "empirical":
            out.append(("primary_method", "is theoretical, which is only for a not_empirical work"))
    elif method:
        if empirical == "not_empirical":
            out.append(("primary_method", f"is {method}, but a not_empirical work is theoretical"))
        if method == MIXED_METHODS:
            n = sum(1 for v, c in values.items() if v.startswith(METHOD_PREFIX) and c == "present")
            if n < 2:
                message = f"is mixed_methods, which needs two or more flags present; present: {n}"
                out.append(("primary_method", message))
        elif values.get(f"{METHOD_PREFIX}{method}") == "absent":
            out.append(("primary_method", f"is {method}, but {METHOD_PREFIX}{method} is absent"))
    return out


#: The cross-variable rules as sentences for one call per work, in codebook 1.0's own words
#: (its decision rules, with "it" replaced by the variable's name), and the variables each
#: names. Together they are exactly the checks of ``rule_problems``; none is new.
RULE_SENTENCES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "secondary_topic_1 must differ from primary_topic. Code none when there is no further "
        "topic.",
        ("primary_topic", "secondary_topic_1"),
    ),
    (
        "secondary_topic_2 must differ from primary_topic and from secondary_topic_1. Code none "
        "when there is no third topic.",
        ("primary_topic", "secondary_topic_1", "secondary_topic_2"),
    ),
    (
        "Code secondary_topic_2 only when secondary_topic_1 is not none.",
        ("secondary_topic_1", "secondary_topic_2"),
    ),
    (
        "When primary_topic is not_communication, code both secondary topics as none.",
        ("primary_topic", "secondary_topic_1", "secondary_topic_2"),
    ),
    (
        "Code primary_method as theoretical if and only if empirical is not_empirical.",
        ("empirical", "primary_method"),
    ),
    (
        "Code primary_method as mixed_methods only when at least two method flags are present.",
        ("primary_method",),
    ),
    (
        "When primary_method is not theoretical or mixed_methods, code one of the methods whose "
        "flag is present: the one that produces the main findings.",
        ("primary_method",),
    ),
)


def _rule_checks(flags: Sequence[str]) -> tuple[Any, ...]:
    """The check of each sentence in ``RULE_SENTENCES``, in order. "none" passes wherever the
    codebook allows an empty secondary topic."""

    def present(c: Mapping[str, str]) -> int:
        return sum(1 for f in flags if c[f] == "present")

    def own_flag(c: Mapping[str, str]) -> bool:
        method = c["primary_method"]
        return method in (THEORETICAL, MIXED_METHODS) or c[f"{METHOD_PREFIX}{method}"] == "present"

    return (
        lambda c: c["secondary_topic_1"] == "none" or c["secondary_topic_1"] != c["primary_topic"],
        lambda c: (
            c["secondary_topic_2"] == "none"
            or c["secondary_topic_2"] not in (c["primary_topic"], c["secondary_topic_1"])
        ),
        lambda c: c["secondary_topic_1"] != "none" or c["secondary_topic_2"] == "none",
        lambda c: (
            c["primary_topic"] != NOT_COMMUNICATION
            or (c["secondary_topic_1"] == "none" and c["secondary_topic_2"] == "none")
        ),
        lambda c: (c["primary_method"] == THEORETICAL) == (c["empirical"] == "not_empirical"),
        lambda c: c["primary_method"] != MIXED_METHODS or present(c) >= 2,
        own_flag,
    )


def cross_variable_rules(codebook: Any) -> list[Any]:
    """The codebook's cross-variable rules as reliacode ``Rule`` objects, for one call per work
    (``code(..., recipe="per_unit", rules=...)``): the same checks as ``rule_problems``, with
    the sentences of ``RULE_SENTENCES``. The two method rules name every method flag."""
    import reliacode

    flags = [v.name for v in codebook.variables if v.name.startswith(METHOD_PREFIX)]
    rules = []
    for (text, names), check in zip(RULE_SENTENCES, _rule_checks(flags), strict=True):
        variables = (*names, *flags) if names == ("primary_method",) else names
        rules.append(reliacode.Rule(text=text, variables=variables, check=check))
    return rules


def check_rows(
    rows: Sequence[Mapping[str, str]],
    design: Sequence[Mapping[str, str]],
    codebook: Any,
    *,
    codebook_label: str,
    complete: bool = False,
) -> CheckResult:
    """Check a returned sheet against the design file and the codebook.

    - **Ids:** each is an OpenAlex work id from one sample of the design and appears once, and
      no work of that sample is missing.
    - **Codes:** each filled cell is a code of its variable. A blank cell is counted as not
      coded; with ``complete`` it is also a problem.
    - **The cannot-code mark:** a row marked in ``cannot_code`` keeps every content cell at its
      start, and is then accepted even with ``complete``; a row with both codes and a mark is a
      problem, and ``other`` needs a note. On a sheet without the column, a blank row whose
      note says the work is not in English counts as ``not_english`` (``cannot_code_of``).
    - **Rules:** ``rule_problems``, and a note on a row whose primary_method is other (the
      note names the method; the check only sees that there is one).
    - **Bookkeeping:** a coder on every row, ``human_written`` provenance, and the label of the
      current codebook.
    """
    variables = [v.name for v in codebook.variables]
    codes = {v.name: set(v.codes) for v in codebook.variables}
    sample_of = {r["id"]: r["sample"] for r in design}
    result = CheckResult(rows=len(rows))
    problems = result.problems
    header = set(rows[0]) if rows else set()
    absent = [c for c in ("id", *variables) if c not in header]
    if absent:
        problems.append(Problem("sheet", "columns", f"missing: {', '.join(absent)}"))
        return result
    has_mark = CANNOT_CODE in header
    seen: Counter[str] = Counter()
    for n, row in enumerate(rows, start=2):
        wid = row.get("id", "")
        if not WORK_ID_RE.match(wid):
            problems.append(Problem(f"row {n}", "id", "is not an OpenAlex work id"))
            continue
        seen[wid] += 1
        if seen[wid] == 2:
            problems.append(Problem(wid, "id", "appears more than once"))
        if wid not in sample_of:
            problems.append(Problem(wid, "id", "is not in the design file"))
        result.coders[row.get("coder", "")] += 1
        result.labels[row.get("codebook", "")] += 1
        if row.get("provenance", PROVENANCE) != PROVENANCE:
            problems.append(Problem(wid, "provenance", f"is not {PROVENANCE}"))
        mark = cannot_code_of(row, variables, has_column=has_mark)
        if mark:
            if mark not in CANNOT_CODE_VALUES:
                shown = repr(mark) if CODE_LIKE_RE.match(mark) else "a free-text value"
                problems.append(Problem(wid, CANNOT_CODE, f"{shown} is not one of its reasons"))
            elif not row_is_blank(row, variables):
                problems.append(Problem(wid, CANNOT_CODE, f"is {mark}, but the row holds codes"))
            else:
                result.cannot_code[mark] += 1
                result.cannot_code_from_notes += not has_mark
                if mark == OTHER_REASON and not (row.get("notes") or "").strip():
                    problems.append(Problem(wid, CANNOT_CODE, "is other, which needs a note"))
                continue
        valid = {}
        for v in variables:
            value = row.get(v, "")
            if not value:
                result.not_coded[v] += 1
                if complete:
                    problems.append(Problem(wid, v, "is not coded"))
            elif value in codes[v]:
                valid[v] = value
            else:
                shown = repr(value) if CODE_LIKE_RE.match(value) else "a free-text value"
                problems.append(Problem(wid, v, f"{shown} is not one of its codes"))
        problems.extend(Problem(wid, var, msg) for var, msg in rule_problems(valid))
        if valid.get("primary_method") == OTHER_METHOD and not (row.get("notes") or "").strip():
            problems.append(Problem(wid, "notes", "are empty, but primary_method is other"))
    samples = Counter(sample_of[w] for w in seen if w in sample_of)
    if samples:
        result.sample = samples.most_common(1)[0][0]
        if len(samples) > 1:
            mix = ", ".join(f"{s} {n}" for s, n in samples.most_common())
            problems.append(Problem("sheet", "id", f"mixes works of several samples ({mix})"))
        expected = {w for w, s in sample_of.items() if s == result.sample}
        result.expected = len(expected)
        problems.extend(
            Problem(w, "id", f"is missing ({result.sample} sample)")
            for w in sorted(expected - set(seen))
        )
    if result.coders.get("", 0):
        problems.append(Problem("sheet", "coder", f"is blank on {result.coders['']} rows"))
    for other, n in result.labels.items():
        if other != codebook_label:
            problems.append(
                Problem(
                    "sheet", "codebook", f"{n} rows say {other or 'nothing'}, not {codebook_label}"
                )
            )
    return result


# -- the coder guide ---------------------------------------------------------------------------

GUIDE_STYLE = """
@page { size: letter; margin: 0.7in 0.65in; }
body { font-family: -apple-system, "Helvetica Neue", Arial, sans-serif; font-size: 10.5pt;
  line-height: 1.45; color: #111; background: #fff; max-width: 52em; margin: 0 auto;
  padding: 0 16px; }
h1 { font-size: 20pt; margin: 12pt 0 4pt; }
h2 { font-size: 14pt; margin: 18pt 0 6pt; border-bottom: 1px solid #999; padding-bottom: 2pt; }
h3 { font-size: 11.5pt; margin: 14pt 0 4pt; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 10pt; }
th, td { border: 1px solid #bbb; padding: 4pt 6pt; vertical-align: top; text-align: left; }
th { background: #eee; }
tr, li { page-break-inside: avoid; }
code { font-family: Menlo, Consolas, monospace; font-size: 9pt; background: #f3f3f3;
  padding: 0 2pt; }
td:first-child { white-space: nowrap; width: 1%; }
.meta { color: #444; }
.example { color: #333; font-style: italic; margin: 3pt 0 0; }
.box { border: 1px solid #999; padding: 4pt 10pt; background: #f8f8f8; }
"""

GUIDE_INSTRUCTIONS = [
    "Read this guide once before you start, and keep it open while you code.",
    "Open your sheet, an .xlsx file, in Excel, LibreOffice or Google Sheets. Code on the "
    "<b>coding</b> sheet. The <b>about</b> sheet names your sample and the codebook version.",
    "Fill <b>one row at a time</b>: read the title and the abstract, then code every variable "
    "of that row before you move to the next. Work in the order of the rows.",
    "Choose every code from the cell's dropdown. The method flags start as <code>absent</code>; "
    "set each method the work uses to <code>present</code>.",
    "Code only what the title and the abstract say. Do not look up the full text, the journal "
    "or the authors, and never record or guess anything about the authors.",
    "<b>An English abstract is enough.</b> A work whose title is not in English is coded from "
    "its English abstract.",
    "<b>A work you cannot code</b>, because its abstract is not in English or there is no "
    "usable abstract: leave every code at its start and choose the reason in the "
    "<b>cannot_code</b> column, <code>not_english</code>, <code>no_usable_abstract</code> or "
    "<code>other</code>. For <code>other</code>, say why in the notes.",
    "Remarks go in the <b>notes</b> column, never in a code cell: for example "
    "<i>thin abstract</i>, the name of an <code>other</code> method, or a doubt you want to "
    "discuss later.",
    "<b>Do not discuss codes with the other coder</b> until both of you have finished and sent "
    "your sheets. The gold set measures how well two independent coders agree.",
    "Do not edit the id, title or abstract cells, and do not add, delete, sort or reorder rows "
    "or columns.",
    "To send the file back, save it as .xlsx (in Google Sheets: File, Download, Microsoft "
    "Excel), keep its file name, and email it to Obada as an attachment. Do not share it "
    "through a public link, because it holds titles and abstracts.",
]


def _esc(text: Any) -> str:
    return html.escape(str(text or ""))


def _p(text: Any) -> str:
    return f"<p>{_esc(text)}</p>" if text else ""


def _categories(categories: Sequence[Any]) -> str:
    rows = []
    for c in categories:
        examples = "".join(
            f'<p class="example">Example (invented): {_esc(e.text)}</p>' for e in c.examples or ()
        )
        rows.append(
            f"<tr><td><code>{_esc(c.code)}</code></td><td><b>{_esc(c.label)}</b><br>"
            f"{_esc(c.definition)}{examples}</td></tr>"
        )
    return "<table><tr><th>Code</th><th>Meaning</th></tr>" + "".join(rows) + "</table>"


def _base_of(
    codes: Sequence[str], seen: Mapping[tuple[str, ...], str]
) -> tuple[str, list[str]] | None:
    """A variable already shown whose codes are ``codes`` plus at most two more, in the same
    order: its name, and the codes that ``codes`` leaves out."""
    for known, name in seen.items():
        if (
            codes
            and [c for c in known if c in codes] == list(codes)
            and len(known) - len(codes) <= 2
        ):
            return name, [c for c in known if c not in codes]
    return None


def _variable(v: Any, seen: dict[tuple[str, ...], str]) -> str:
    parts = [
        f"<h3><code>{_esc(v.name)}</code>: {_esc(v.label)}</h3>",
        _p(v.definition),
        _p(v.instructions),
    ]
    if v.decision_rules:
        rules = "".join(f"<li>{_esc(r)}</li>" for r in v.decision_rules)
        parts.append(f"<p><b>Decision rules</b></p><ul>{rules}</ul>")
    codes = tuple(v.codes)
    if codes in seen:
        parts.append(f"<p>Codes: the same as <code>{_esc(seen[codes])}</code>.</p>")
    elif (base := _base_of(codes[1:], seen)) is not None:
        name, left_out = base
        first = v.categories[0]
        but = (
            ", except " + ", ".join(f"<code>{_esc(c)}</code>" for c in left_out) if left_out else ""
        )
        parts.append(
            f"<p>Codes: <code>{_esc(first.code)}</code> ({_esc(first.definition)}), then the "
            f"codes of <code>{_esc(name)}</code>{but}.</p>"
        )
        seen[codes] = v.name
    else:
        parts.append(_categories(v.categories))
        seen[codes] = v.name
    return "\n".join(p for p in parts if p)


def guide_html(codebook: Any, *, codebook_label: str, generated_on: str) -> str:
    """The coder guide as one self-contained HTML page: the instructions, then the whole
    codebook (definitions, decision rules and invented examples), then what the check looks
    for."""
    flags = [v for v in codebook.variables if v.name.startswith(METHOD_PREFIX)]
    others = [v for v in codebook.variables if not v.name.startswith(METHOD_PREFIX)]
    seen: dict[tuple[str, ...], str] = {}
    content_hash = codebook_label.rsplit(" ", 1)[-1]
    body = [
        "<h1>CommAtlas coder guide</h1>",
        f'<p class="meta">Codebook <b>{_esc(codebook.name)} v{_esc(codebook.version)}</b>: '
        f"{_esc(codebook.title)}. Content hash <code>{_esc(content_hash)}</code>. The "
        "<code>codebook</code> entry on your sheet's <b>about</b> sheet names the same version "
        "and hash.</p>",
        "<h2>How to code</h2><ol>"
        + "".join(f"<li>{line}</li>" for line in GUIDE_INSTRUCTIONS)
        + "</ol>",
        "<h2>The unit and the general rules</h2>",
        f'<div class="box">{_p(codebook.unit_of_analysis)}{_p(codebook.instructions)}</div>',
        _p(codebook.description),
        "<h2>The variables</h2>",
        "<p>Every row is coded on all of the variables below, in this order.</p>",
    ]
    body.extend(_variable(v, seen) for v in others)
    if flags:
        # Rules every flag has are shown once; a flag's own rules are shown under it.
        shared = [
            r
            for r in (flags[0].decision_rules or ())
            if all(r in (v.decision_rules or ()) for v in flags)
        ]
        rows = "".join(
            f"<tr><td><code>{_esc(v.name)}</code></td><td><b>{_esc(v.label)}</b><br>"
            f"{_esc(v.definition)}"
            + "".join(f"<br><i>{_esc(r)}</i>" for r in (v.decision_rules or ()) if r not in shared)
            + "</td></tr>"
            for v in flags
        )
        rules = "".join(f"<li>{_esc(r)}</li>" for r in shared)
        body.append(
            "<h3>The method flags</h3><p>Each flag is <code>present</code> or "
            "<code>absent</code>, and the flags start as <code>absent</code>.</p>"
            + (f"<p><b>Decision rules, for every flag</b></p><ul>{rules}</ul>" if rules else "")
            + f"<table><tr><th>Flag</th><th>Meaning</th></tr>{rows}</table>"
        )
    body.append(
        "<h2>What the check looks for</h2><p>When your sheet comes back, it is checked for "
        "the following, and any break is discussed with you:</p><ul>"
        "<li>every cell holds a code of its variable</li>"
        "<li>a row marked in <code>cannot_code</code> keeps every code at its start, and "
        "<code>other</code> has a note</li>"
        "<li>a secondary topic differs from the main topic, and the two secondary topics differ "
        "from each other, unless they are <code>none</code></li>"
        "<li><code>secondary_topic_2</code> is <code>none</code> when "
        "<code>secondary_topic_1</code> is <code>none</code></li>"
        "<li>a <code>not_communication</code> work has <code>none</code> for both secondary "
        "topics</li>"
        "<li><code>primary_method</code> is <code>theoretical</code> if and only if the work is "
        "<code>not_empirical</code></li>"
        "<li><code>primary_method</code> is <code>mixed_methods</code> only when at least two "
        "method flags are <code>present</code></li>"
        "<li>any other <code>primary_method</code> is a method whose flag is "
        "<code>present</code></li>"
        "<li>a <code>primary_method</code> of <code>other</code> has a note, which names the "
        "method</li></ul>"
    )
    refs = "".join(f"<li>{_esc(r)}</li>" for r in codebook.references or ())
    if refs:
        body.append(f"<h2>References</h2><ul>{refs}</ul>")
    body.append(
        f'<p class="meta">Generated on {_esc(generated_on)} from the CommAtlas codebook by '
        "<code>commatlas coding guide</code>. Every example is invented.</p>"
    )
    return (
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>CommAtlas coder guide</title>\n<style>{GUIDE_STYLE}</style>\n</head>\n<body>\n"
        + "\n".join(p for p in body if p)
        + "\n</body>\n</html>\n"
    )


def find_chrome() -> str | None:
    """A local Chrome or Chromium for printing the guide, or None."""
    candidates = [
        os.environ.get("CHROME", ""),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome") or "",
        shutil.which("chromium") or "",
        shutil.which("chromium-browser") or "",
    ]
    return next((c for c in candidates if c and Path(c).exists()), None)


def print_pdf(html_path: Path, pdf_path: Path, chrome: str) -> None:
    """Print the guide to PDF with headless Chrome, without a header or a footer."""
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            chrome,
            "--headless",
            "--disable-gpu",
            "--no-pdf-header-footer",
            "--print-to-pdf-no-header",
            f"--print-to-pdf={pdf_path.resolve()}",
            html_path.resolve().as_uri(),
        ],
        check=True,
        capture_output=True,
        timeout=180,
    )
    if not pdf_path.is_file() or pdf_path.stat().st_size == 0:
        raise CodingError(f"Chrome wrote no PDF at {pdf_path}")
