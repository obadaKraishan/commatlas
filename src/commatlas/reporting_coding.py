"""The coding kit of the reporting study (``docs/reporting-study.md``, sections 5 and 6): the rules
that join the codebook's variables, the pages a coder reads, a coder's sheet and its check, and
the sheet of differences.

The pages hold real texts, so they are written only beside the texts, on the data drive. The
sheets hold ids, codes and notes, never a title or a text. Nothing here prints a text.
"""

from __future__ import annotations

import csv
import hashlib
import html
import re
import statistics
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from commatlas import coding, tei
from commatlas.reporting import SEED, ReportingError

CODEBOOK_NAME = "commatlas_reporting"
CODEBOOK = Path("codebooks/commatlas_reporting.yaml")
CODERS = ("coder_1", "coder_2")
MODEL = "model"

NONE = "none"
NOT_APPLICABLE = "not_applicable"
FIGURE = "figure"
FOLLOW_HUMAN_CODING = ("coders", "reliability_reported", "reliability_sample", "codebook_shared")
FOLLOW_FIGURE = ("reliability_index", "reliability_level", "reliability_lowest")

# -- the rules across variables -------------------------------------------------------------------


def _iff(names: Sequence[str], code: str, parent: str, off: Callable[[str], bool]) -> Any:
    return lambda c: all((c[n] == code) == off(c[parent]) for n in names)


#: Each rule's sentence for the model's prompt, the variables it names, and its check.
RULES: tuple[tuple[str, tuple[str, ...], Callable[[Mapping[str, str]], bool]], ...] = (
    (
        "When empirical is not_empirical, code human_coding and automated_coding as none.",
        ("empirical", "human_coding", "automated_coding"),
        lambda c: (
            c["empirical"] != "not_empirical"
            or (c["human_coding"] == NONE and c["automated_coding"] == NONE)
        ),
    ),
    (
        "Code coders, reliability_reported, reliability_sample and codebook_shared as "
        "not_applicable if and only if human_coding is none.",
        ("human_coding", *FOLLOW_HUMAN_CODING),
        _iff(FOLLOW_HUMAN_CODING, NOT_APPLICABLE, "human_coding", lambda x: x == NONE),
    ),
    (
        "Code reliability_index, reliability_level and reliability_lowest as none if and only if "
        "reliability_reported is not figure.",
        ("reliability_reported", *FOLLOW_FIGURE),
        _iff(FOLLOW_FIGURE, NONE, "reliability_reported", lambda x: x != FIGURE),
    ),
    (
        "Code automated_validation as not_applicable if and only if automated_coding is none.",
        ("automated_coding", "automated_validation"),
        _iff(("automated_validation",), NOT_APPLICABLE, "automated_coding", lambda x: x == NONE),
    ),
)


def cross_variable_rules(codebook: Any) -> list[Any]:
    """The rules as reliacode ``Rule`` objects, for one call per work."""
    import reliacode

    names = {v.name for v in codebook.variables}
    return [
        reliacode.Rule(text=text, variables=variables, check=check)
        for text, variables, check in RULES
        if set(variables) <= names
    ]


def off_code(variable: str, codes: Mapping[str, str]) -> str | None:
    """The code that a variable must have because it does not apply, given the codes of the
    variables it depends on; None when it applies (or when that is not known yet)."""
    if variable in ("human_coding", "automated_coding"):
        return NONE if codes.get("empirical") == "not_empirical" else None
    if variable in FOLLOW_HUMAN_CODING:
        return NOT_APPLICABLE if codes.get("human_coding") == NONE else None
    if variable in FOLLOW_FIGURE:
        reported = codes.get("reliability_reported")
        return NONE if reported and reported != FIGURE else None
    if variable == "automated_validation":
        return NOT_APPLICABLE if codes.get("automated_coding") == NONE else None
    return None


def fill(codes: Mapping[str, str], variables: Sequence[str]) -> tuple[dict[str, str], int]:
    """A row's codes with the blank cells that follow from the rules filled in, and how many
    were. A coder may leave those cells blank. Codes that are there are never changed."""
    out, filled = {v: codes.get(v, "") for v in variables}, 0
    for v in variables:  # in the codebook's order, a variable comes after those it depends on
        code = off_code(v, out)
        if not out[v] and code is not None:
            out[v], filled = code, filled + 1
    return out, filled


def rule_problems(codes: Mapping[str, str]) -> list[tuple[str, str]]:
    """The broken rules of one row, by variable, in words for the coder."""
    out = []
    reasons = {
        **dict.fromkeys(("human_coding", "automated_coding"), "empirical is not_empirical"),
        **dict.fromkeys(FOLLOW_HUMAN_CODING, "human_coding is none"),
        **dict.fromkeys(FOLLOW_FIGURE, "reliability_reported is not figure"),
        "automated_validation": "automated_coding is none",
    }
    needs = {
        **dict.fromkeys(FOLLOW_HUMAN_CODING, (NOT_APPLICABLE, "there is human coding")),
        **dict.fromkeys(FOLLOW_FIGURE, (NONE, "a figure is reported")),
        "automated_validation": (NOT_APPLICABLE, "there is automated coding"),
    }
    for v, reason in reasons.items():
        code = codes.get(v)
        if not code:
            continue
        must = off_code(v, codes)
        if must is not None and code != must:
            out.append((v, f"is {code}, but {reason}, so it is {must}"))
        elif must is None and v in needs and code == needs[v][0]:
            parents_known = codes.get(
                "human_coding"
                if v in FOLLOW_HUMAN_CODING
                else "reliability_reported"
                if v in FOLLOW_FIGURE
                else "automated_coding"
            )
            if parents_known:
                out.append((v, f"is {code}, but {needs[v][1]}"))
    return out


# -- the fixed list of terms ----------------------------------------------------------------------


@dataclass(frozen=True)
class Term:
    term: str
    theme: str
    gold_rule: bool


def read_terms(path: Path) -> list[Term]:
    with Path(path).open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return [Term(r["term"], r["theme"], r["gold_rule"] == "1") for r in rows]


def _pattern(term: str) -> str:
    """A term as an expression: whole words, any spacing, any hyphen; ``*`` ends any word."""
    out = []
    for ch in term:
        if ch == "*":
            out.append(r"\w*")
        elif ch == " ":
            out.append(r"\s+")
        elif ch == "-":
            out.append("[-\u2010\u2011\u2013]")
        elif ch == "'":
            out.append("['\u2019]")
        else:
            out.append(re.escape(ch))
    return "".join(out)


class Terms:
    """The word list, ready to mark a text and to apply the gold set's word rule."""

    def __init__(self, terms: Sequence[Term]) -> None:
        # The longest term wins where two start at the same place.
        self.terms = sorted(terms, key=lambda t: (-len(t.term), t.term))
        self.themes = list(dict.fromkeys(t.theme for t in terms))
        self._mark = self._compile(self.terms)
        self._gold = self._compile([t for t in self.terms if t.gold_rule])

    @staticmethod
    def _compile(terms: Sequence[Term]) -> re.Pattern[str]:
        groups = "|".join(f"({_pattern(t.term)})" for t in terms)
        return re.compile(rf"(?<!\w)(?:{groups})(?!\w)", re.IGNORECASE)

    def gold_rule(self, text: str) -> bool:
        """Whether a term on data, code or registration stands in the text."""
        return self._gold.search(text) is not None

    def mark(self, text: str, counts: Counter[str] | None = None) -> str:
        """The text as HTML, its terms marked by theme."""
        out, last = [], 0
        for m in self._mark.finditer(text):
            theme = self.terms[(m.lastindex or 1) - 1].theme
            out.append(html.escape(text[last : m.start()]))
            out.append(f'<mark class="{theme}">{html.escape(m.group())}</mark>')
            last = m.end()
            if counts is not None:
                counts[theme] += 1
        out.append(html.escape(text[last:]))
        return "".join(out)


# -- the reading pages ----------------------------------------------------------------------------

THEME_COLORS = {
    "human_coding": "#cfe8ff",
    "reliability": "#ffd9a8",
    "codebook": "#e5d4ff",
    "automated": "#c9f0d0",
    "validation": "#d6f5f5",
    "data": "#fff1a0",
    "code": "#ffd0dc",
    "registration": "#ffb3a7",
}

PAGE_STYLE = """
:root { color-scheme: light; }
body { margin: 0; color: #1a1a1a; background: #fff; font: 17px/1.55 Georgia, serif; }
nav { position: fixed; top: 0; bottom: 0; left: 0; width: 17em; overflow: auto; padding: 14px;
  box-sizing: border-box; background: #f6f6f4; border-right: 1px solid #ddd;
  font: 13px/1.4 -apple-system, "Helvetica Neue", Arial, sans-serif; }
nav a { display: block; color: #234; text-decoration: none; padding: 2px 0; }
nav a:hover { text-decoration: underline; }
nav .themes button { display: block; width: 100%; text-align: left; border: 0; margin: 3px 0;
  padding: 4px 6px; border-radius: 4px; font: inherit; cursor: pointer; }
main { margin-left: 18em; max-width: 46em; padding: 24px 32px 40vh; }
h1 { font-size: 1.5em; line-height: 1.25; } h2 { font-size: 1.15em; margin-top: 1.8em; }
.part { font: 12px -apple-system, Arial, sans-serif; letter-spacing: .06em; color: #777;
  border-top: 1px solid #ddd; margin-top: 2.4em; padding-top: .6em; }
.scroll { overflow-x: auto; } table { border-collapse: collapse; font-size: .8em; }
td { border: 1px solid #ccc; padding: 3px 6px; vertical-align: top; }
mark { color: inherit; border-radius: 2px; padding: 0 1px; }
mark.now { outline: 2px solid #c00; }
"""

#: Jumps to the next term of a theme. The page loads nothing and sends nothing.
PAGE_SCRIPT = """
let at = {}, now = null;
function go(theme, step) {
  const all = document.querySelectorAll('mark.' + theme);
  if (!all.length) return;
  at[theme] = ((at[theme] ?? (step > 0 ? -1 : 0)) + step + all.length) % all.length;
  if (now) now.classList.remove('now');
  now = all[at[theme]]; now.classList.add('now'); now.scrollIntoView({block: 'center'});
}
document.querySelectorAll('button[data-theme]').forEach(b =>
  b.addEventListener('click', e => go(b.dataset.theme, e.shiftKey ? -1 : 1)));
"""

POLICY = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'"


def _head(title: str, style: str) -> str:
    return (
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{POLICY}">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{html.escape(title)}</title>\n<style>{style}</style>\n</head>\n"
    )


def reading_page(work_id: str, number: int, title: str, doc: tei.Document, terms: Terms) -> str:
    """One work as a page: the text that the model reads, whole and in its order, with the fixed
    list's terms marked. It says nothing of the work's group and nothing of any code."""
    counts: Counter[str] = Counter()
    links: list[str] = []
    body: list[str] = []

    def part(name: str) -> None:
        body.append(f'<p class="part">{name}</p>')

    def heading(text: str) -> None:
        links.append(f'<a href="#s{len(links)}">{html.escape(text)}</a>')
        body.append(f'<h2 id="s{len(links) - 1}">{terms.mark(text, counts)}</h2>')

    def paragraphs(items: Iterable[str]) -> None:
        body.extend(f"<p>{terms.mark(p, counts)}</p>" for p in items)

    if doc.abstract:
        part("ABSTRACT")
        paragraphs(doc.abstract)
    part("BODY")
    for s in doc.body:
        if s.heading:
            heading(s.heading)
        paragraphs(s.paragraphs)
    if doc.back:
        part("BACK MATTER")
        for s in doc.back:
            heading(tei.section_name(s) or "Back matter")
            paragraphs(s.paragraphs)
    if doc.notes:
        heading("Notes")
        paragraphs(doc.notes)
    if doc.captions:
        heading("Figure captions")
        paragraphs(doc.captions)
    if doc.tables:
        heading("Tables")
        for t in doc.tables:
            body.append(f"<p><b>{terms.mark(t.caption or 'Table', counts)}</b></p>")
            rows = "".join(
                "<tr>" + "".join(f"<td>{terms.mark(c, counts)}</td>" for c in row) + "</tr>"
                for row in t.rows
            )
            body.append(f'<div class="scroll"><table>{rows}</table></div>')
    colors = "".join(
        f"\nmark.{k}, button[data-theme={k}] {{ background: {v}; }}"
        for k, v in THEME_COLORS.items()
    )
    buttons = "".join(
        f'<button data-theme="{t}">{t.replace("_", " ")} ({counts[t]})</button>'
        for t in terms.themes
    )
    return (
        _head(f"{number}: {work_id}", PAGE_STYLE + colors)
        + f'<body>\n<nav><p><a href="index.html">All works</a><b>{number}</b> · {work_id}</p>'
        f'<div class="themes"><p>Click a theme for its next term (with Shift, the one before).'
        f"</p>{buttons}</div>{''.join(links)}</nav>\n"
        f"<main><h1>{terms.mark(title or doc.title, counts)}</h1>\n"
        + "\n".join(body)
        + f"\n</main>\n<script>{PAGE_SCRIPT}</script>\n</body>\n</html>\n"
    )


def index_page(ids: Sequence[str]) -> str:
    rows = "".join(f'<li><a href="{w}.html">{w}</a></li>' for w in ids)
    return (
        _head("Works to read", coding.GUIDE_STYLE)
        + '<body>\n<h1>Works to read</h1>\n<p><a href="../guide.html">The coder guide</a></p>\n'
        f"<p>In the order of the sheet.</p>\n<ol>{rows}</ol>\n</body>\n</html>\n"
    )


def sheet_order(ids: Iterable[str], name: str) -> list[str]:
    """A fixed order that shows nothing of the groups: the SHA-256 of ``SEED:NAME-sheet:ID``."""
    return sorted(ids, key=lambda w: hashlib.sha256(f"{SEED}:{name}-sheet:{w}".encode()).digest())


HOW_TO_CODE = (
    "Read this guide once before you start, and keep it open.",
    "Work down the sheet, one row at a time. The id opens the work's page. The same pages are "
    "listed in <b>index.html</b>.",
    "On a page, a theme's button jumps to its next marked term. The marks come from one fixed "
    "list, the same for every work. A mark proves nothing, and something can stand in a passage "
    "without one: skim the methods section, the notes and the end of every text.",
    "Choose each code from the cell's list. <b>You may leave the grey cells blank:</b> their code "
    "follows from another one, and the check fills it in.",
    "Code only what the text says. Do not open the article's own page, links or supplements.",
    "Write the <b>minutes</b> the work took you, reading included, as a number.",
    "For a work that you cannot code, leave its codes blank and choose the reason in "
    "<b>cannot_code</b>. For <code>other</code>, say why in the notes.",
    "Put doubts in <b>notes</b>, above all where the codebook gave no answer. Do not copy "
    "sentences of the article there.",
    "Do not talk about codes with another coder before both sheets are back.",
    "Do not add, delete or sort rows or columns.",
)


def guide_page(codebook: Any, label: str) -> str:
    """The codebook as one page for the coders."""
    seen: dict[tuple[str, ...], str] = {}
    steps = "".join(f"<li>{line}</li>" for line in HOW_TO_CODE)
    rules = "".join(f"<li>{html.escape(text)}</li>" for text, _, _ in RULES)
    return (
        _head("Coder guide: reporting study", coding.GUIDE_STYLE)
        + "<body>\n<h1>Coder guide: the reporting study</h1>\n"
        + f'<p class="meta">Codebook <code>{html.escape(label)}</code></p>\n'
        + f"<h2>How to code</h2><ol>{steps}</ol>\n"
        + f'<h2>The general rules</h2><div class="box"><p>{html.escape(codebook.unit_of_analysis)}'
        + f"</p><p>{html.escape(codebook.instructions)}</p></div>\n"
        + f"<h2>Codes that follow from others</h2><ul>{rules}</ul>\n"
        + "<h2>The variables</h2>\n"
        + "\n".join(coding._variable(v, seen) for v in codebook.variables)
        + '\n<p class="meta">Every example is invented.</p>\n</body>\n</html>\n'
    )


# -- a coder's sheet ------------------------------------------------------------------------------

CANNOT_CODE = "cannot_code"
CANNOT_CODE_VALUES = ("not_english", "unusable_text", "other")
MINUTES = "minutes"
NOTES = "notes"
HIDDEN = ("coder", "provenance", "codebook")
DECISIONS = ("coder_slip", "model_error", "codebook_gap")


def sheet_columns(variables: Sequence[str]) -> list[str]:
    return ["id", *variables, CANNOT_CODE, MINUTES, NOTES, *HIDDEN]


def _lists(wb: Any, lists: Mapping[str, Sequence[str]]) -> dict[str, str]:
    """A hidden sheet with one column per list, and each list's range for a dropdown."""
    from openpyxl.utils import get_column_letter

    ws = wb.create_sheet("codes")
    ranges = {}
    for j, (name, values) in enumerate(lists.items(), start=1):
        ws.cell(row=1, column=j, value=name)
        for i, value in enumerate(values, start=2):
            ws.cell(row=i, column=j, value=value)
        c = get_column_letter(j)
        ranges[name] = f"codes!${c}$2:${c}${len(values) + 1}"
    ws.sheet_state = "hidden"
    return ranges


def _dropdown(ws: Any, cells: str, source: str, title: str, prompt: str) -> None:
    from openpyxl.worksheet.datavalidation import DataValidation

    dv = DataValidation(
        type="list",
        formula1=source,
        allow_blank=True,
        showErrorMessage=True,
        errorStyle="stop",
        errorTitle="Not in the list",
        error="Choose one from the list.",
        showInputMessage=True,
        promptTitle=title[:32],
        prompt=prompt[:255],
    )
    dv.add(cells)
    ws.add_data_validation(dv)


def _dress(ws: Any, widths: Mapping[str, int], hidden: Sequence[str] = ()) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill

    for cell in ws[1]:
        cell.font, cell.fill = Font(bold=True), PatternFill("solid", fgColor="DDDDDD")
        cell.alignment = Alignment(vertical="top", wrap_text=True)
        dim = ws.column_dimensions[cell.column_letter]
        dim.width = widths.get(cell.value, max(14, min(len(str(cell.value)) + 2, 24)))
        dim.hidden = cell.value in hidden
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=cell.column_letter != "A")
    ws.freeze_panes = "B2"


def _save(wb: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.stem + ".tmp.xlsx")
    wb.save(tmp)
    tmp.replace(path)


def write_sheet(
    path: Path, ids: Sequence[str], codebook: Any, *, coder: str, label: str, pages: str
):
    """One coder's sheet: an id that opens its page, a dropdown for each variable, cannot_code, the
    minutes and notes. No title, no group, no model's code. ``pages`` is the pages' folder, as
    seen from the sheet's."""
    from openpyxl import Workbook
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    if coder not in CODERS:
        raise ReportingError(f"a coder is {' or '.join(CODERS)}, not {coder!r}")
    if path.exists() and coded_cells(path, codebook):
        raise ReportingError(f"{path.name} holds codes already: it is never written over")
    variables = [v.name for v in codebook.variables]
    columns = sheet_columns(variables)
    letter = {name: get_column_letter(j) for j, name in enumerate(columns, start=1)}
    wb = Workbook()
    ws = wb.active
    ws.title = coding.SHEET_NAME
    ws.append(columns)
    last = len(ids) + 1
    for i, w in enumerate(ids, start=2):
        ws.cell(row=i, column=1, value=w).hyperlink = f"{pages}/{w}.html"
        ws.cell(row=i, column=1).font = Font(color="0563C1", underline="single")
        for name, value in zip(HIDDEN, (coder, coding.PROVENANCE, label), strict=True):
            ws[f"{letter[name]}{i}"] = value
    lists = {v.name: v.codes for v in codebook.variables}
    ranges = _lists(wb, {**lists, CANNOT_CODE: CANNOT_CODE_VALUES})
    for v in codebook.variables:
        cells = f"{letter[v.name]}2:{letter[v.name]}{last}"
        _dropdown(ws, cells, ranges[v.name], v.name, str(v.label or v.definition))
    _dropdown(
        ws,
        f"{letter[CANNOT_CODE]}2:{letter[CANNOT_CODE]}{last}",
        ranges[CANNOT_CODE],
        "cannot code",
        "Only for a work that you cannot code: leave its codes blank. For other, say why in notes.",
    )
    minutes = DataValidation(
        type="decimal", operator="between", formula1="0", formula2="600", allow_blank=True
    )
    minutes.error, minutes.errorTitle = "Write the minutes as a number.", "Minutes"
    minutes.add(f"{letter[MINUTES]}2:{letter[MINUTES]}{last}")
    ws.add_data_validation(minutes)
    # Grey: the cell's code follows from another cell, and may stay blank.
    grey = PatternFill("solid", bgColor="CFCFCF")

    def shade(names: Sequence[str], condition: str) -> None:
        for n in names:
            rule = FormulaRule(formula=[condition], fill=grey)
            ws.conditional_formatting.add(f"{letter[n]}2:{letter[n]}{last}", rule)

    not_empirical = f'${letter["empirical"]}2="not_empirical"'
    no_human = f'OR({not_empirical},${letter["human_coding"]}2="none")'
    reported = f"${letter['reliability_reported']}2"
    no_program = f'OR({not_empirical},${letter["automated_coding"]}2="none")'
    shade(("human_coding", "automated_coding"), not_empirical)
    shade(FOLLOW_HUMAN_CODING, no_human)
    shade(FOLLOW_FIGURE, f'OR({no_human},AND({reported}<>"",{reported}<>"figure"))')
    shade(("automated_validation",), no_program)
    _dress(ws, {"id": 14, NOTES: 45, MINUTES: 9}, HIDDEN)
    about = wb.create_sheet(coding.ABOUT_NAME, 1)
    lines = [("coder", coder), ("works", len(ids)), ("codebook", label)]
    lines += [("how to code", re.sub(r"<[^>]+>", "", line)) for line in HOW_TO_CODE]
    for line in lines:
        about.append(list(line))
    about.column_dimensions["A"].width, about.column_dimensions["B"].width = 16, 110
    _save(wb, path)


def coded_cells(path: Path, codebook: Any) -> int:
    names = [v.name for v in codebook.variables] + [CANNOT_CODE, MINUTES, NOTES]
    return sum(1 for r in coding.read_sheet(path) for n in names if r.get(n))


@dataclass
class SheetCheck:
    """What a returned sheet holds: problems by work (no free text in them), and its codes."""

    coder: str = ""
    label: str = ""
    problems: list[str] = field(default_factory=list)
    codes: dict[str, dict[str, str]] = field(default_factory=dict)
    cannot_code: dict[str, str] = field(default_factory=dict)
    minutes: dict[str, float] = field(default_factory=dict)
    filled: int = 0
    notes: int = 0

    def median_minutes(self) -> float | None:
        return statistics.median(self.minutes.values()) if self.minutes else None


def check_sheet(rows: Sequence[Mapping[str, str]], ids: Sequence[str], codebook: Any) -> SheetCheck:
    """Check a returned sheet: every work once, a code of its variable in every cell (blank cells
    that follow from the rules are filled in), the rules, the minutes."""
    out = SheetCheck()
    names = [v.name for v in codebook.variables]
    codes = {v.name: set(v.codes) for v in codebook.variables}
    say = out.problems.append
    missing = [c for c in sheet_columns(names) if rows and c not in rows[0]]
    if not rows or missing:
        say(f"the sheet has no row, or no column {', '.join(missing)}".rstrip(", "))
        return out
    seen = Counter(r["id"] for r in rows)
    out.problems += [f"{w}: is on the sheet {n} times" for w, n in seen.items() if n > 1]
    out.problems += [f"{w}: is missing" for w in ids if w not in seen]
    # An id that is not one is not repeated here: the cell could hold anything.
    strange = [w for w in seen if w not in set(ids)]
    if strange:
        say(f"{len(strange)} ids are not in this set")
    for name in ("coder", "codebook"):
        values = {r[name] for r in rows}
        if len(values) != 1:
            say(f"the hidden column {name} was changed")
    out.coder, out.label = rows[0]["coder"], rows[0]["codebook"]
    if out.coder not in CODERS:
        say("the coder is not one of the study's")
    if {r["provenance"] for r in rows} != {coding.PROVENANCE}:
        say(f"the provenance is not {coding.PROVENANCE} on every row")
    for r in rows:
        w = r["id"]
        if w not in set(ids):
            continue
        out.notes += bool(r[NOTES])
        given = {n: r[n] for n in names if r[n]}
        if r[CANNOT_CODE]:
            if r[CANNOT_CODE] not in CANNOT_CODE_VALUES:
                say(f"{w}: {CANNOT_CODE} is not one of its reasons")
            elif given:
                say(f"{w}: is marked {r[CANNOT_CODE]}, but holds codes")
            elif r[CANNOT_CODE] == "other" and not r[NOTES]:
                say(f"{w}: is marked other, which needs a note")
            out.cannot_code[w] = r[CANNOT_CODE]
            continue
        bad = [n for n, c in given.items() if c not in codes[n]]
        out.problems += [f"{w}: {n} is not one of its codes" for n in bad]
        full, filled = fill(given, names)
        out.filled += filled
        out.problems += [f"{w}: {n} is not coded" for n in names if not full[n]]
        out.problems += [f"{w}: {n} {why}" for n, why in rule_problems(full) if n not in bad]
        out.codes[w] = full
        try:
            out.minutes[w] = float(r[MINUTES])
        except ValueError:
            say(f"{w}: the minutes are not a number" if r[MINUTES] else f"{w}: no minutes")
    return out


# -- two sets of codes side by side ---------------------------------------------------------------

Codes = Mapping[str, Mapping[str, str | None]]


@dataclass(frozen=True)
class Difference:
    id: str
    variable: str
    codes: dict[str, str]


def _applies(variable: str, codes: Mapping[str, str | None]) -> bool:
    return off_code(variable, {k: v or "" for k, v in codes.items()}) is None


def differences(sides: Mapping[str, Codes], variables: Sequence[str]) -> list[Difference]:
    """The cells to decide: those where two sides to whom the variable applies differ, or where
    one gave no code. A cell that differs only because another variable does (one side has
    ``not_applicable``) is left out: the decision on that variable settles it (``settle``)."""
    out = []
    for w in next(iter(sides.values())):
        for v in variables:
            codes = {s: c[w] for s, c in sides.items() if w in c}
            live = {s: c.get(v) or "" for s, c in codes.items() if _applies(v, c)}
            if len(set(live.values())) > 1 or "" in live.values():
                shown = {s: codes[s].get(v) or "(no code)" for s in codes}
                out.append(Difference(w, v, shown))
    return out


def settle(
    sides: Mapping[str, Codes], variables: Sequence[str], decided: Mapping[tuple[str, str], str]
) -> tuple[dict[str, dict[str, str]], list[tuple[str, str]]]:
    """The final codes: the decided one where there is a decision, the common one where the sides
    agree, and the one that the rules give where a variable does not apply. The second value lists
    the cells still open: a decision made a variable apply that no side had coded."""
    final: dict[str, dict[str, str]] = {}
    still_open = []
    for w in next(iter(sides.values())):
        row: dict[str, str] = {}
        for v in variables:
            must = off_code(v, row)
            live = {c[w].get(v) for c in sides.values() if w in c and _applies(v, c[w])} - {None}
            if must is not None:
                row[v] = must
            elif (w, v) in decided:
                row[v] = decided[(w, v)]
            elif len(live) == 1:
                row[v] = str(live.pop())
            else:
                still_open.append((w, v))
        final[w] = row
    return final, still_open


def write_differences(
    path: Path, rows: Sequence[Difference], codebook: Any, sides: Sequence[str], *, pages: str
) -> None:
    """The sheet on which the maintainer decides each difference: whose slip it is, or a gap in the
    codebook, and the code that holds."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    if path.exists() and any(r.get("decision") for r in coding.read_sheet(path)):
        raise ReportingError(f"{path.name} holds decisions already: it is never written over")
    wb = Workbook()
    ws = wb.active
    ws.title = coding.SHEET_NAME
    ws.append(["id", "variable", *sides, "decision", "decided_code", "codebook_should_say", NOTES])
    ranges = _lists(wb, {**{v.name: v.codes for v in codebook.variables}, "decision": DECISIONS})
    col = len(sides) + 3
    for i, d in enumerate(rows, start=2):
        ws.append([d.id, d.variable, *(d.codes.get(s, "") for s in sides)])
        ws.cell(row=i, column=1).hyperlink = f"{pages}/{d.id}.html"
        ws.cell(row=i, column=1).font = Font(color="0563C1", underline="single")
        cells = [ws.cell(row=i, column=col + k).coordinate for k in (0, 1)]
        help_ = "coder_slip, model_error, or codebook_gap: the codebook gave no clear answer."
        _dropdown(ws, cells[0], ranges["decision"], "decision", help_)
        _dropdown(ws, cells[1], ranges[d.variable], d.variable, "The code that holds.")
    _dress(ws, {"id": 14, "variable": 24, "codebook_should_say": 50, NOTES: 30})
    _save(wb, path)


def check_decisions(
    rows: Sequence[Mapping[str, str]], expected: Sequence[Difference], codebook: Any
) -> tuple[dict[tuple[str, str], str], Counter[tuple[str, str]], list[str]]:
    """The decided codes, the decisions counted by variable, and the problems."""
    codes = {v.name: set(v.codes) for v in codebook.variables}
    decided: dict[tuple[str, str], str] = {}
    kinds: Counter[tuple[str, str]] = Counter()
    problems = []
    given = {(r.get("id", ""), r.get("variable", "")): r for r in rows}
    for d in expected:
        r, name = given.get((d.id, d.variable)), f"{d.id} {d.variable}"
        if r is None:
            problems.append(f"{name}: the row is missing")
            continue
        kind, code = r.get("decision", ""), r.get("decided_code", "")
        if kind not in DECISIONS:
            problems.append(f"{name}: no decision")
        if code not in codes[d.variable]:
            problems.append(f"{name}: no decided code")
        elif kind == "model_error" and code == d.codes.get(MODEL):
            problems.append(f"{name}: is model_error, but the decided code is the model's")
        elif kind == "coder_slip" and all(code == c for s, c in d.codes.items() if s != MODEL):
            problems.append(f"{name}: is coder_slip, but the decided code is the coder's")
        else:
            decided[(d.id, d.variable)] = code
            kinds[(d.variable, kind)] += 1
    return decided, kinds, problems


def table(one: Codes, two: Codes, codebook: Any) -> list[dict[str, Any]]:
    """By variable, in counts: the works compared, those that differ, and each side's codes. A work
    that both sides call not applicable is counted apart."""
    out = []
    for v in codebook.variables:
        pairs = [(one[w].get(v.name), two[w].get(v.name)) for w in one if w in two]
        off = {NOT_APPLICABLE} | ({NONE} if v.name in FOLLOW_FIGURE else set())
        both_off = sum(a == b and a in off for a, b in pairs)
        out.append(
            {
                "variable": v.name,
                "works": len(pairs),
                "both_not_applicable": both_off,
                "differ": sum(a != b for a, b in pairs),
                "one": {c: n for c in v.codes if (n := sum(a == c for a, _ in pairs))},
                "two": {c: n for c in v.codes if (n := sum(b == c for _, b in pairs))},
                "two_no_code": sum(b is None for _, b in pairs),
            }
        )
    return out
