"""The choice among the reporting study's set-ups, made on the pilot (``docs/reporting-study.md``,
section 10, items 15 and 16).

The maintainer decides every new difference on a sheet that does not say which set-up, or how many
of them, gave a code. Only then are the set-ups counted against the decided codes, and the rule that
was fixed before the readings says which one is taken. Nothing here prints a text.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from commatlas import coding
from commatlas import reporting_coding as kit
from commatlas.reporting import ReportingError

Codes = Mapping[str, Mapping[str, str | None]]
Cell = tuple[str, str]

NOW, OTHERS = "decided_now", "other_codes"

#: How many fewer works with a difference the dearer model needs to replace the better of the
#: other two.
FEWER_WORKS = 2


@dataclass(frozen=True)
class Asked:
    """One cell of the sheet: the code decided so far, and the new codes that differ from it."""

    id: str
    variable: str
    now: str
    others: tuple[str, ...]


def _off(variable: str, codes: Mapping[str, str | None]) -> str | None:
    return kit.off_code(variable, {k: v or "" for k, v in codes.items()})


def new_differences(
    decided: Codes, runs: Iterable[Codes], codebook: Any, seen: Mapping[Cell, set[str]]
) -> list[Asked]:
    """The cells where a run's code differs from the decided one and was not on the first sheet
    (``seen``). A code that only follows from another variable's is not asked, and a missing one
    neither. The other codes stand in the codebook's order, whoever gave them."""
    runs = list(runs)
    out = []
    for w, row in decided.items():
        for v in codebook.variables:
            if _off(v.name, row) is not None:
                continue
            given = {c[w].get(v.name) for c in runs if w in c and _off(v.name, c[w]) is None}
            new = given - {None, row[v.name]} - seen.get((w, v.name), set())
            if new:
                order = tuple(code for code in v.codes if code in new)
                out.append(Asked(w, v.name, str(row[v.name]), order))
    return out


def write_sheet(
    path: Path,
    rows: Sequence[Asked],
    codebook: Any,
    *,
    pages: str,
    kept: Mapping[Cell, Mapping[str, str]] | None = None,
) -> None:
    """The sheet to decide on. It holds no name of a set-up and no count of them. ``kept`` are the
    decisions already made, when cells are added; without it a decided sheet is not written over."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    if kept is None and path.exists() and any(r.get("decision") for r in coding.read_sheet(path)):
        raise ReportingError(f"{path.name} holds decisions already: it is never written over")
    own = ("decision", "decided_code", "codebook_should_say", kit.NOTES)
    wb = Workbook()
    ws = wb.active
    ws.title = coding.SHEET_NAME
    ws.append(["id", "variable", NOW, OTHERS, *own])
    lists = {**{v.name: v.codes for v in codebook.variables}, "decision": kit.DECISIONS}
    ranges = kit._lists(wb, lists)
    for i, a in enumerate(rows, start=2):
        before = (kept or {}).get((a.id, a.variable), {})
        ws.append([a.id, a.variable, a.now, "; ".join(a.others), *(before.get(k, "") for k in own)])
        ws.cell(row=i, column=1).hyperlink = f"{pages}/{a.id}.html"
        ws.cell(row=i, column=1).font = Font(color="0563C1", underline="single")
        help_ = "model_error: the code decided so far holds. coder_slip: it does not. codebook_gap."
        kit._dropdown(ws, f"E{i}", ranges["decision"], "decision", help_)
        kit._dropdown(ws, f"F{i}", ranges[a.variable], a.variable, "The code that holds.")
    kit._dress(ws, {"id": 14, "variable": 24, OTHERS: 34, "codebook_should_say": 50, kit.NOTES: 30})
    kit._save(wb, path)


def check_sheet(
    rows: Sequence[Mapping[str, str]], asked: Sequence[Asked], codebook: Any
) -> tuple[dict[Cell, str], Counter[Cell], list[str]]:
    """The decided codes, the decisions counted by variable, and the problems."""
    codes = {v.name: set(v.codes) for v in codebook.variables}
    given = {(r.get("id", ""), r.get("variable", "")): r for r in rows}
    decided: dict[Cell, str] = {}
    kinds: Counter[Cell] = Counter()
    problems = []
    for a in asked:
        r, name = given.get((a.id, a.variable)), f"{a.id} {a.variable}"
        kind, code = (r or {}).get("decision", ""), (r or {}).get("decided_code", "")
        if r is None:
            problems.append(f"{name}: the row is missing")
        elif kind not in kit.DECISIONS:
            problems.append(f"{name}: no decision")
        elif code not in codes[a.variable]:
            problems.append(f"{name}: no decided code")
        elif a.now and kind == "model_error" and code != a.now:
            problems.append(f"{name}: is model_error, but the decided code is another one")
        elif a.now and kind == "coder_slip" and code == a.now:
            problems.append(f"{name}: is coder_slip, but the decided code is the same as before")
        else:
            decided[(a.id, a.variable)] = code
            kinds[(a.variable, kind)] += 1
    return decided, kinds, problems


def settle(
    before: Codes, variables: Sequence[str], decisions: Mapping[Cell, str]
) -> tuple[dict[str, dict[str, str]], list[Cell]]:
    """The decided codes after the decisions. The second value lists the cells that a decision made
    apply and that nobody has coded: they go on the sheet too, and no model's code is taken."""
    final: dict[str, dict[str, str]] = {}
    still_open = []
    for w, old in before.items():
        row: dict[str, str] = {}
        for v in variables:
            must = kit.off_code(v, row)
            if must is not None:
                row[v] = must
            elif (w, v) in decisions:
                row[v] = decisions[(w, v)]
            elif _off(v, old) is None:
                row[v] = str(old[v])
            else:
                still_open.append((w, v))
        final[w] = row
    return final, still_open


@dataclass(frozen=True)
class Score:
    """How far one set-up is from the decided codes, over all variables. A missing code differs."""

    works: int
    cells: int


def score(decided: Codes, run: Codes) -> Score:
    by_work = [
        sum(run.get(w, {}).get(v) != code for v, code in row.items()) for w, row in decided.items()
    ]
    return Score(works=sum(n > 0 for n in by_work), cells=sum(by_work))


def choose(a: Score, b: Score, c: Score) -> tuple[str, bool]:
    """The better of a and b, and whether c may replace it (which also needs the maintainer's yes
    to its price)."""
    better = "b" if (b.works, b.cells) < (a.works, a.cells) else "a"
    best = {"a": a, "b": b}[better]
    return better, best.works - c.works >= FEWER_WORKS
