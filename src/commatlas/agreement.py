"""Agreement between two coders on the same works (provisional).

For two returned coding sheets of one sample, this gives, per codebook variable, the number
of works both coders coded, the percent agreement, Krippendorff's alpha for nominal data and
a seeded bootstrap 95% interval over works. It also gives the method flags' counts, the topics
as a set (the reliability plan in ``docs/codebook.md``), and the pairs of codes on the works
where the coders differ.

**Provisional.** reliacode, which loads the codebook, has no reliability module yet. Until it
has, agreement is computed here, in plain Python and with no new dependency. When reliacode
can compute it, every figure is computed again with reliacode, and the two must match.

**Reading the figures.** On a pilot of about 30 works every figure is rough: the intervals are
wide, and a rare code may appear only a few times. A figure here is a description, not a
pass or a fail; the alpha 0.70 bar belongs to the gold set.

Nothing here reads or returns a title, an abstract or a note's text: only ids, codes and
counts. The coders are ``coder_1`` and ``coder_2``, never their initials.
"""

from __future__ import annotations

import math
import random
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from commatlas.coding import METHOD_PREFIX, cannot_code_of, row_is_blank

CODERS = ("coder_1", "coder_2")
RESAMPLES = 2000
SEED = 20261111
LEVEL = 0.95
#: A method flag, or a topic indicator, needs at least this many works marked present by
#: either coder before an alpha is given.
MIN_POSITIVES = 5
PRESENT, ABSENT = "present", "absent"
TOPIC_VARIABLES = ("primary_topic", "secondary_topic_1", "secondary_topic_2")
NO_TOPIC = "none"
PAIR_VARIABLES = ("primary_topic", "primary_method")
PROVISIONAL = (
    "Provisional: computed in commatlas (commatlas.agreement) because reliacode has no "
    "reliability module yet. When reliacode can compute these, they are computed again with "
    "it and must match."
)


# -- the statistics ----------------------------------------------------------------------------


def _values(unit: Sequence[str | None]) -> list[str]:
    return [v for v in unit if v not in (None, "")]


def alpha_nominal(units: Iterable[Sequence[str | None]]) -> float | None:
    """Krippendorff's alpha for nominal data.

    Each unit holds the codes the coders gave one work; None or "" is a missing value. A unit
    with fewer than two values cannot be paired and is left out. Returns None when alpha is not
    defined: fewer than two pairable values, or no variation at all (every value the same),
    where the expected disagreement is zero.

    With n pairable values, n_c of them code c, and o_cc the coincidences of c with itself:
    alpha = ((n - 1) * sum(o_cc) - sum(n_c * (n_c - 1))) / (n * (n - 1) - sum(n_c * (n_c - 1))).
    """
    same = 0.0
    totals: defaultdict[str, float] = defaultdict(float)
    for unit in units:
        values = _values(unit)
        m = len(values)
        if m < 2:
            continue
        counts = Counter(values)
        for code, k in counts.items():
            totals[code] += k
            same += k * (k - 1) / (m - 1)
    n = sum(totals.values())
    if n < 2:
        return None
    chance = sum(x * (x - 1) for x in totals.values())
    expected = n * (n - 1) - chance
    if expected <= 1e-12:
        return None
    return ((n - 1) * same - chance) / expected


def percent_agreement(units: Iterable[Sequence[str | None]]) -> tuple[int, int]:
    """(works with a code from both coders, works where the two codes are the same)."""
    rows = agree = 0
    for unit in units:
        values = _values(unit)
        if len(values) == 2:
            rows += 1
            agree += values[0] == values[1]
    return rows, agree


def quantile(sorted_values: Sequence[float], q: float) -> float:
    """The q-quantile of sorted values, interpolated linearly between order statistics."""
    pos = (len(sorted_values) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def resample_indices(n_works: int, resamples: int = RESAMPLES, seed: int = SEED) -> list[list[int]]:
    """The bootstrap resamples: each draws ``n_works`` works with replacement. The same
    resamples serve every variable, so the intervals come from the same draws."""
    rng = random.Random(seed)
    return [[rng.randrange(n_works) for _ in range(n_works)] for _ in range(resamples)]


def bootstrap(
    statistic: Callable[[Sequence[int]], float | None],
    indices: Sequence[Sequence[int]],
    level: float = LEVEL,
) -> tuple[float | None, float | None, int]:
    """The percentile interval of ``statistic`` over the resamples, and how many resamples gave
    a defined value. The interval is None when fewer than half of them did."""
    values = sorted(v for v in (statistic(i) for i in indices) if v is not None)
    if not values or len(values) < len(indices) / 2:
        return None, None, len(values)
    tail = (1 - level) / 2
    return quantile(values, tail), quantile(values, 1 - tail), len(values)


# -- one variable ------------------------------------------------------------------------------


@dataclass
class VariableAgreement:
    variable: str
    rows: int
    agree: int
    percent: float | None
    alpha: float | None
    low: float | None = None
    high: float | None = None
    resamples_defined: int = 0
    note: str = ""
    coder_1_present: int | None = None
    coder_2_present: int | None = None
    both_present: int | None = None
    either_present: int | None = None


def _pct(agree: int, rows: int) -> float | None:
    return agree / rows if rows else None


def variable_agreement(
    name: str,
    units: Sequence[tuple[str | None, str | None]],
    indices: Sequence[Sequence[int]],
    *,
    flag: bool = False,
    note: str = "",
) -> VariableAgreement:
    """The figures for one variable. ``units`` holds one (coder_1, coder_2) pair per work, in a
    fixed order that ``indices`` resamples. A flag, or a topic indicator, with fewer than
    ``MIN_POSITIVES`` works marked present by either coder gets its counts and no alpha."""
    rows, agree = percent_agreement(units)
    result = VariableAgreement(name, rows, agree, _pct(agree, rows), None, note=note)
    if flag:
        pairs = [(a, b) for a, b in units if a and b]
        result.coder_1_present = sum(a == PRESENT for a, _ in pairs)
        result.coder_2_present = sum(b == PRESENT for _, b in pairs)
        result.both_present = sum(a == b == PRESENT for a, b in pairs)
        result.either_present = sum(PRESENT in (a, b) for a, b in pairs)
        if result.either_present < MIN_POSITIVES:
            result.note = _join(
                result.note, f"fewer than {MIN_POSITIVES} works marked present: no alpha"
            )
            return result
    result.alpha = alpha_nominal(units)
    if result.alpha is None:
        result.note = _join(result.note, "alpha not defined: no variation")
        return result
    result.low, result.high, result.resamples_defined = bootstrap(
        lambda idx: alpha_nominal([units[i] for i in idx]), indices
    )
    return result


def _join(*parts: str) -> str:
    return "; ".join(p for p in parts if p)


# -- two sheets ----------------------------------------------------------------------------------


def row_status(row: Mapping[str, str], variables: Sequence[str], *, has_column: bool) -> str:
    """ "coded", a cannot-code reason (``not_english`` …), or "blank"."""
    mark = cannot_code_of(row, variables, has_column=has_column)
    if mark:
        return mark
    return "blank" if row_is_blank(row, variables) else "coded"


def topic_set(row: Mapping[str, str]) -> frozenset[str]:
    """The topics of a work, wherever they appear in the three topic variables."""
    return frozenset(row.get(v) or "" for v in TOPIC_VARIABLES) - {"", NO_TOPIC}


@dataclass
class Comparison:
    """The result of ``compare``: JSON-ready through ``to_dict``."""

    sample: str
    codebook: str
    sheets: list[dict[str, Any]]
    works: int
    left_out: list[dict[str, str]]
    variables: list[VariableAgreement]
    topics: dict[str, Any]
    pairs: dict[str, list[dict[str, Any]]]
    differences: list[dict[str, str]] = field(default_factory=list)
    agreed_ids: list[str] = field(default_factory=list)
    settings: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out.pop("differences")
        out["differences"] = {
            "rows": len(self.differences),
            "works_with_a_difference": len({d["id"] for d in self.differences}),
            "works_agreed_on_everything": len(self.agreed_ids),
            "by_variable": dict(Counter(d["variable"] for d in self.differences)),
        }
        out.pop("agreed_ids")
        out["note"] = PROVISIONAL
        return out


def compare(
    sheet_1: Sequence[Mapping[str, str]],
    sheet_2: Sequence[Mapping[str, str]],
    codebook: Any,
    *,
    sample: str,
    codebook_label: str,
    hashes: Sequence[str] = ("", ""),
    resamples: int = RESAMPLES,
    seed: int = SEED,
) -> Comparison:
    """Compare two coders' sheets of the same sample.

    The works compared are those both coders coded, in coder_1's order. A work left blank or
    marked in ``cannot_code`` by either coder is left out, with the reason. A code that is not
    one of its variable's codes counts as missing (``coding check`` reports it).
    """
    variables = [v.name for v in codebook.variables]
    codes = {v.name: set(v.codes) for v in codebook.variables}
    has_col = [bool(s) and "cannot_code" in s[0] for s in (sheet_1, sheet_2)]
    rows = [{r["id"]: r for r in s if r.get("id")} for s in (sheet_1, sheet_2)]
    order = [r["id"] for r in sheet_1 if r.get("id") in rows[1]]
    status = [
        {w: row_status(rows[k][w], variables, has_column=has_col[k]) for w in rows[k]}
        for k in (0, 1)
    ]
    left_out = [
        {"id": w, "reason": f"only in {CODERS[k]}'s sheet"}
        for k in (0, 1)
        for w in rows[k]
        if w not in rows[1 - k]
    ]
    works = []
    for w in order:
        if status[0][w] == status[1][w] == "coded":
            works.append(w)
            continue
        reason = "; ".join(f"{CODERS[k]}: {status[k][w]}" for k in (0, 1))
        left_out.append({"id": w, "reason": reason})

    def cell(k: int, w: str, v: str) -> str | None:
        value = rows[k][w].get(v) or ""
        return value if value in codes[v] else None

    indices = resample_indices(len(works), resamples, seed) if works else []
    results = []
    for v in variables:
        units = [(cell(0, w, v), cell(1, w, v)) for w in works]
        note = ""
        if v in TOPIC_VARIABLES[1:]:
            note = "diagnostic only: the plan reads the topics as a set (their order is arbitrary)"
        results.append(
            variable_agreement(v, units, indices, flag=v.startswith(METHOD_PREFIX), note=note)
        )

    topics = topic_agreement(
        [topic_set(rows[0][w]) for w in works],
        [topic_set(rows[1][w]) for w in works],
        [c for c in codebook.variables[0].codes],
        indices,
    )
    pairs = {}
    for v in PAIR_VARIABLES:
        counts = Counter(
            (cell(0, w, v), cell(1, w, v))
            for w in works
            if cell(0, w, v) and cell(1, w, v) and cell(0, w, v) != cell(1, w, v)
        )
        pairs[v] = [
            {CODERS[0]: a, CODERS[1]: b, "works": n}
            for (a, b), n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
    differences = [
        {
            "id": w,
            "variable": v,
            CODERS[0]: rows[0][w].get(v) or "",
            CODERS[1]: rows[1][w].get(v) or "",
        }
        for w in works
        for v in variables
        if (rows[0][w].get(v) or "") != (rows[1][w].get(v) or "")
    ]
    differing = {d["id"] for d in differences}
    sheets = []
    for k in (0, 1):
        counted = Counter(status[k].values())
        sheets.append(
            {
                "coder": CODERS[k],
                "sha256": hashes[k],
                "rows": len(rows[k]),
                "coded": counted.pop("coded", 0),
                "not_coded": dict(sorted(counted.items())),
                "has_cannot_code_column": has_col[k],
            }
        )
    return Comparison(
        sample=sample,
        codebook=codebook_label,
        sheets=sheets,
        works=len(works),
        left_out=left_out,
        variables=results,
        topics=topics,
        pairs=pairs,
        differences=differences,
        agreed_ids=[w for w in works if w not in differing],
        settings={
            "alpha": "Krippendorff's alpha, nominal",
            "interval": f"bootstrap percentile {LEVEL:.0%}, resampling works",
            "resamples": resamples,
            "seed": seed,
            "min_positives_for_alpha": MIN_POSITIVES,
        },
    )


def topic_agreement(
    sets_1: Sequence[frozenset[str]],
    sets_2: Sequence[frozenset[str]],
    topics: Sequence[str],
    indices: Sequence[Sequence[int]],
) -> dict[str, Any]:
    """The topics as a set (docs/codebook.md): a topic is present for a work when it appears in
    any of the three topic variables. Per topic, one present-or-absent indicator per work; and
    overall, the exact matches of the sets, their mean Jaccard similarity, and alpha pooled
    over every topic indicator of every work."""
    n = len(sets_1)

    def indicator(t: str, s: frozenset[str]) -> str:
        return PRESENT if t in s else ABSENT

    per_topic = []
    for t in topics:
        units = [(indicator(t, a), indicator(t, b)) for a, b in zip(sets_1, sets_2, strict=True)]
        r = variable_agreement(t, units, indices, flag=True)
        if r.either_present:
            per_topic.append(asdict(r))

    def pooled(idx: Sequence[int]) -> float | None:
        return alpha_nominal(
            [(indicator(t, sets_1[i]), indicator(t, sets_2[i])) for i in idx for t in topics]
        )

    alpha = pooled(range(n)) if n else None
    low = high = None
    defined = 0
    if alpha is not None:
        low, high, defined = bootstrap(pooled, indices)
    jaccard = [len(a & b) / len(a | b) for a, b in zip(sets_1, sets_2, strict=True) if a | b]
    return {
        "works": n,
        "exact_match": sum(a == b for a, b in zip(sets_1, sets_2, strict=True)),
        "mean_jaccard": sum(jaccard) / len(jaccard) if jaccard else None,
        "pooled_alpha": alpha,
        "pooled_low": low,
        "pooled_high": high,
        "pooled_resamples_defined": defined,
        "set_sizes": {
            CODERS[0]: dict(sorted(Counter(len(s) for s in sets_1).items())),
            CODERS[1]: dict(sorted(Counter(len(s) for s in sets_2).items())),
        },
        "per_topic": per_topic,
    }


# -- the discussion workbook -----------------------------------------------------------------

READ_ME = [
    "This workbook is for talking, not for scoring.",
    "It lists, work by work, every code on which the two of you differ in the pilot. Nobody's "
    "pilot sheet is changed, and the agreement figures are already computed from the sheets as "
    "they came back.",
    "Go through the works together. For each row, fill the three empty columns:",
    "agreed code: the code you would both give now (the dropdown lists the variable's codes).",
    "why we differed: a few words, for example a definition read two ways, a thin abstract, or "
    "a slip.",
    "what the codebook should say: the change to a definition or a decision rule that would "
    "have prevented the difference. This column is the one that improves the codebook.",
    "The second secondary topic and the first are read together, as one set of topics, so a "
    "difference only in their order does not count against you.",
    "The tab 'agreed on everything' lists the works on which you gave the same code on every "
    "variable.",
    "Send the filled workbook back to Obada. It holds titles and abstracts, so share it only by "
    "email, never through a public link.",
]


def write_differences(
    path: Path,
    comparison: Comparison,
    texts: Mapping[str, tuple[str, str]],
    codebook: Any,
) -> int:
    """Write the discussion workbook and return its number of difference rows.

    ``texts`` maps a work id to its (title, abstract), copied into the first row of each work's
    group; the rest of the workbook is ids and codes."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    bold, grey = Font(bold=True), PatternFill("solid", fgColor="DDDDDD")
    shade = PatternFill("solid", fgColor="F2F2F2")
    top, wrapped = Alignment(vertical="top"), Alignment(vertical="top", wrap_text=True)
    wb = Workbook()
    about = wb.active
    about.title = "read me"
    about.append(["The pilot: where the two coders differ"])
    about["A1"].font = Font(bold=True, size=13)
    about.append([])
    for line in READ_ME:
        about.append([line])
    about.append([])
    about.append(
        [
            f"Works compared: {comparison.works}. Rows below: {len(comparison.differences)}, "
            f"on {len({d['id'] for d in comparison.differences})} works. Agreed on everything: "
            f"{len(comparison.agreed_ids)} works."
        ]
    )
    for item in comparison.left_out:
        about.append([f"Left out: {item['id']} ({item['reason']})."])
    about.column_dimensions["A"].width = 110
    for row in about.iter_rows(min_row=3):
        row[0].alignment = wrapped

    ws = wb.create_sheet("differences")
    columns = [
        "id",
        "title",
        "abstract",
        "variable",
        "coder_1",
        "coder_2",
        "agreed code",
        "why we differed",
        "what the codebook should say",
    ]
    ws.append(columns)
    widths = [13, 40, 80, 24, 24, 24, 24, 35, 45]
    for j, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(j)].width = width
        head = ws.cell(row=1, column=j)
        head.font, head.fill, head.alignment = bold, grey, wrapped
    codes_ws = wb.create_sheet("codes")
    col_of = {}
    for j, v in enumerate(codebook.variables, start=1):
        codes_ws.cell(row=1, column=j, value=v.name)
        for i, code in enumerate(v.codes, start=2):
            codes_ws.cell(row=i, column=j, value=code)
        col_of[v.name] = (get_column_letter(j), len(v.codes))
    codes_ws.sheet_state = "hidden"
    cells_of: defaultdict[str, list[str]] = defaultdict(list)
    last_id, group = None, 0
    for d in comparison.differences:
        first = d["id"] != last_id
        if first:
            group += 1
            last_id = d["id"]
        title, abstract = texts.get(d["id"], ("", "")) if first else ("", "")
        ws.append([d["id"], title, abstract, d["variable"], d["coder_1"], d["coder_2"], "", "", ""])
        r = ws.max_row
        for j in range(1, len(columns) + 1):
            c = ws.cell(row=r, column=j)
            c.alignment = wrapped if j in (2, 3, 8, 9) else top
            if group % 2 == 0:
                c.fill = shade
        cells_of[d["variable"]].append(f"G{r}")
    for variable, cells in cells_of.items():
        letter, n = col_of[variable]
        dv = DataValidation(
            type="list",
            formula1=f"codes!${letter}$2:${letter}${n + 1}",
            allow_blank=True,
            showErrorMessage=True,
            errorStyle="warning",
            errorTitle="Not a code",
            error=f"This is not one of the codes of {variable}. Keep it only if you mean it.",
        )
        for ref in cells:
            dv.add(ref)
        ws.add_data_validation(dv)
    ws.freeze_panes = "B2"

    agreed = wb.create_sheet("agreed on everything", 2)
    agreed.append(["id"])
    agreed["A1"].font, agreed["A1"].fill = bold, grey
    for w in comparison.agreed_ids:
        agreed.append([w])
    agreed.column_dimensions["A"].width = 16
    wb.active = 0
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.stem + ".tmp.xlsx")
    wb.save(tmp)
    tmp.replace(path)
    return len(comparison.differences)


# -- printing ------------------------------------------------------------------------------------


def _f(x: float | None, spec: str = ".2f") -> str:
    return "n/a" if x is None else format(x, spec)


def summary_lines(c: Comparison) -> list[str]:
    """The printed summary: counts and figures only, never a title, an abstract or a note."""
    out = [
        f"sample {c.sample}: {c.works} works coded by both coders; {len(c.left_out)} left out",
    ]
    out += [f"  left out: {item['id']} ({item['reason']})" for item in c.left_out]
    out.append(f"  {'variable':<34}{'rows':>5}{'agree':>8}{'alpha':>8}  {'95% interval':<16}note")
    for r in c.variables:
        interval = f"[{_f(r.low)}, {_f(r.high)}]" if r.low is not None else ""
        out.append(
            f"  {r.variable:<34}{r.rows:>5}{_f(r.percent, '.0%'):>8}{_f(r.alpha):>8}  "
            f"{interval:<16}{r.note}"
        )
    out.append(f"  method flags: {'present by':>36} coder_1 coder_2  both  either")
    for r in c.variables:
        if r.coder_1_present is not None:
            out.append(
                f"    {r.variable:<44}{r.coder_1_present:>7}{r.coder_2_present:>8}"
                f"{r.both_present:>6}{r.either_present:>8}"
            )
    t = c.topics
    out.append(
        f"  topics as a set: {t['exact_match']} of {t['works']} sets match exactly; mean Jaccard "
        f"{_f(t['mean_jaccard'])}; pooled alpha {_f(t['pooled_alpha'])} "
        f"[{_f(t['pooled_low'])}, {_f(t['pooled_high'])}]"
    )
    for p in t["per_topic"]:
        alpha = _f(p["alpha"]) if p["alpha"] is not None else "-"
        out.append(
            f"    {p['variable']:<28} coder_1 {p['coder_1_present']:>2}  coder_2 "
            f"{p['coder_2_present']:>2}  both {p['both_present']:>2}  either "
            f"{p['either_present']:>2}  alpha {alpha}"
        )
    for v, rows in c.pairs.items():
        total = sum(r["works"] for r in rows)
        works = "work" if total == 1 else "works"
        out.append(f"  {v}, where the coders differ (coder_1 -> coder_2): {total} {works}")
        out += [f"    {r['coder_1']} -> {r['coder_2']}: {r['works']}" for r in rows]
    d = c.to_dict()["differences"]
    out.append(
        f"  differences: {d['rows']} rows on {d['works_with_a_difference']} works; "
        f"{d['works_agreed_on_everything']} works agreed on everything"
    )
    return out


# -- the consensus codes -----------------------------------------------------------------------

CONSENSUS_COLUMNS = ["id", "variable", "coder_1", "coder_2", "agreed_code"]
_CODE_COLUMNS = ("id", "variable", "coder_1", "coder_2", "agreed code")


def read_consensus(path: Path, codebook: Any) -> tuple[list[dict[str, str]], list[str]]:
    """The agreed codes of a filled discussion workbook, and its problems.

    Only the id, variable and code columns are read, never a title, an abstract or the coders'
    text. A problem is a variable that is not in the codebook, or an agreed code that is blank
    or not one of its variable's codes."""
    from openpyxl import load_workbook

    codes = {v.name: set(v.codes) for v in codebook.variables}
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        values = wb["differences"].iter_rows(values_only=True)
        header = [str(h or "") for h in next(values, ())]
        missing = [c for c in _CODE_COLUMNS if c not in header]
        if missing:
            return [], [f"the differences sheet lacks the columns {missing}"]
        at = {c: header.index(c) for c in _CODE_COLUMNS}
        rows, problems = [], []
        for row in values:
            cell = {c: str(row[at[c]] or "").strip() for c in _CODE_COLUMNS if at[c] < len(row)}
            if not cell.get("id"):
                continue
            wid, variable, agreed = (
                cell["id"],
                cell.get("variable", ""),
                cell.get("agreed code", ""),
            )
            if variable not in codes:
                problems.append(f"{wid}: {variable or 'a blank variable'} is not in the codebook")
            elif not agreed:
                problems.append(f"{wid} {variable}: no agreed code")
            elif agreed not in codes[variable]:
                problems.append(f"{wid} {variable}: the agreed code is not one of its codes")
            rows.append(
                {
                    "id": wid,
                    "variable": variable,
                    "coder_1": cell.get("coder_1", ""),
                    "coder_2": cell.get("coder_2", ""),
                    "agreed_code": agreed,
                }
            )
    finally:
        wb.close()
    return rows, problems


def consensus_rows(
    agreed: Sequence[Mapping[str, str]],
    sheet_1: Sequence[Mapping[str, str]],
    sheet_2: Sequence[Mapping[str, str]],
    variables: Sequence[str],
) -> tuple[dict[str, dict[str, str]], list[str]]:
    """Each work's full consensus codes: the codes both coders gave, and the agreed code where
    they differed. A variable on which the two differ and no code was agreed is a problem."""
    one = {r["id"]: r for r in sheet_1}
    two = {r["id"]: r for r in sheet_2}
    by_work: defaultdict[str, dict[str, str]] = defaultdict(dict)
    for a in agreed:
        by_work[a["id"]][a["variable"]] = a["agreed_code"]
    out, problems = {}, []
    for wid, chosen in by_work.items():
        row = {}
        for v in variables:
            c1, c2 = (one.get(wid, {}).get(v) or ""), (two.get(wid, {}).get(v) or "")
            if v in chosen:
                row[v] = chosen[v]
            elif c1 == c2:
                row[v] = c1
            else:
                problems.append(f"{wid} {v}: the coders differ and no code was agreed")
        out[wid] = row
    return out, problems
