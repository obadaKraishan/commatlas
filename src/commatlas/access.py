"""The easy-access layer of a release: flat CSV files, the start-here workbook, ``fields.csv``
and ``codebook.csv`` (the maintainer's standard for every public dataset, 2026-11-25).

The Parquet files are the full release. On top of them:
- **The start-here CSV** is the whole ``works`` table, flat: a list is joined with "; ", an
  empty cell is an empty value (never 0), a date is YYYY-MM-DD.
- **Each table's gzipped CSV** is the same flat form, beside its Parquet file.
- **The workbook** holds the works with a Read me sheet and a Fields sheet. Past about 100 MB
  it is a seeded sample of 1,000 works instead, and its name and Read me sheet say so.
- **Excel's limits** are checked: 1,048,576 rows a sheet and 32,767 characters a cell.

``flat`` is the one rule that turns a value into its CSV text; the release check compares
every CSV with its Parquet table through it, row for row.
"""

from __future__ import annotations

import csv
import gzip
import io
import random
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from commatlas import fields

LIST_SEPARATOR = "; "
EXCEL_ROWS = 1_048_576
EXCEL_CELL = 32_767
XLSX_LIMIT_BYTES = 100_000_000
SAMPLE_ROWS = 1_000
SAMPLE_SEED = 20261125
BATCH = 50_000
#: The workbook's one time (its zip entries and core properties): the harvest's first day.
XLSX_STAMP = datetime(2026, 11, 11)


def flat(value: Any) -> str:
    """A value's CSV text: empty for None or an empty list, a list joined with "; ", a date
    as YYYY-MM-DD, a number as Python writes it."""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return LIST_SEPARATOR.join("" if v is None else str(v) for v in value)
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def flat_rows(table_path: Path) -> Iterator[list[str]]:
    """A Parquet table's rows in the flat form, in file order, a batch at a time."""
    f = pq.ParquetFile(table_path)
    for batch in f.iter_batches(batch_size=BATCH):
        columns = [batch.column(i).to_pylist() for i in range(batch.num_columns)]
        for i in range(batch.num_rows):
            yield [flat(c[i]) for c in columns]


def write_csv(table_path: Path, out: Path, *, gz: bool) -> dict[str, int]:
    """Write a Parquet table's flat CSV (gzipped when ``gz``); returns its rows and the
    longest cell, for Excel's limits. The gzip header carries no name and no time, so the same
    table always gives the same bytes."""
    names = pq.read_schema(table_path).names
    rows = longest = 0
    raw = out.open("wb")
    try:
        stream: Any = gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) if gz else raw
        text = io.TextIOWrapper(stream, encoding="utf-8", newline="")
        w = csv.writer(text, lineterminator="\n")
        w.writerow(names)
        for row in flat_rows(table_path):
            w.writerow(row)
            rows += 1
            longest = max(longest, max((len(c) for c in row), default=0))
        text.flush()
        text.detach()
        if gz:
            stream.close()
    finally:
        raw.close()
    return {"rows": rows, "longest_cell": longest}


def read_csv(path: Path) -> Iterator[list[str]]:
    """The rows of a CSV file written by ``write_csv`` (gzipped or not), header first."""
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as handle:  # type: ignore[operator]
        yield from csv.reader(handle)


def csv_problems(table_path: Path, csv_path: Path) -> list[str]:
    """Where a CSV file differs from its Parquet table: the header, then each row in order."""
    rows = read_csv(csv_path)
    header = next(rows, None)
    names = pq.read_schema(table_path).names
    if header != names:
        return [f"{csv_path.name}: its header differs from {table_path.name}'s columns"]
    n = 0
    for n, (got, want) in enumerate(zip(rows, flat_rows(table_path), strict=False), 1):
        if got != want:
            return [f"{csv_path.name}: row {n} differs from {table_path.name}"]
    expected = pq.read_metadata(table_path).num_rows
    extra = sum(1 for _ in rows)
    if n != expected or extra:
        return [f"{csv_path.name}: {n + extra:,} rows, {table_path.name} has {expected:,}"]
    return []


def excel_problems(rows: int, longest_cell: int) -> list[str]:
    out = []
    if rows + 1 > EXCEL_ROWS:
        out.append(f"{rows:,} rows and a header pass Excel's {EXCEL_ROWS:,} rows a sheet")
    if longest_cell > EXCEL_CELL:
        out.append(f"a cell of {longest_cell:,} characters passes Excel's {EXCEL_CELL:,}")
    return out


# -- the workbook -------------------------------------------------------------------------------


def sample_indices(rows: int, n: int = SAMPLE_ROWS, seed: int = SAMPLE_SEED) -> list[int]:
    """A seeded sample of row positions, in file order."""
    return sorted(random.Random(seed).sample(range(rows), min(n, rows)))


def _xlsx_value(field: fields.Field, value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return flat(value)
    return value


def write_xlsx(
    table_path: Path,
    out: Path,
    readme: Sequence[str],
    field_rows: Sequence[Mapping[str, str]],
    *,
    indices: Iterable[int] | None = None,
    table: str = "works",
    stamp: datetime = XLSX_STAMP,
) -> int:
    """The works workbook: a Read me sheet, the data (all rows, or ``indices`` only) and a
    Fields sheet. Lists are joined with "; ", and an empty cell stays empty. Its times are all
    ``stamp``, so the same table always gives the same bytes. Returns its rows."""
    from openpyxl import Workbook

    wb = Workbook(write_only=True)
    sheet = wb.create_sheet("Read me")
    for line in readme:
        sheet.append([line])
    data = wb.create_sheet(table)
    catalogue = fields.CATALOGUE[table]
    data.append([f.name for f in catalogue])
    wanted = set(indices) if indices is not None else None
    n = position = 0
    f = pq.ParquetFile(table_path)
    for batch in f.iter_batches(batch_size=BATCH):
        columns = [batch.column(i).to_pylist() for i in range(batch.num_columns)]
        for i in range(batch.num_rows):
            if wanted is None or position in wanted:
                data.append([_xlsx_value(catalogue[j], c[i]) for j, c in enumerate(columns)])
                n += 1
            position += 1
    info = wb.create_sheet("Fields")
    keys = list(field_rows[0]) if field_rows else []
    info.append(keys)
    for r in field_rows:
        info.append([r[k] for k in keys])
    wb.save(out)
    fix_times(out, stamp)
    return n


_CORE_DATE = re.compile(rb"(<dcterms:(created|modified)\b[^>]*>)[^<]*(</dcterms:\2>)")


def fix_times(path: Path, stamp: datetime) -> None:
    """Rewrite a workbook with one fixed time: every zip entry's, and the created and modified
    dates of its core properties, which openpyxl sets to the time of the build. The entries are
    copied in order as streams, so a large sheet never sits in memory."""
    import shutil
    import zipfile

    path = Path(path)
    iso = stamp.strftime("%Y-%m-%dT%H:%M:%SZ").encode()
    when = stamp.timetuple()[:6]
    tmp = path.with_name(path.name + ".tmp")
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w") as dst:
        for info in src.infolist():
            fixed = zipfile.ZipInfo(info.filename, date_time=when)
            fixed.compress_type = info.compress_type
            fixed.external_attr = info.external_attr
            if info.filename == "docProps/core.xml":
                data = _CORE_DATE.sub(lambda m: m.group(1) + iso + m.group(3), src.read(info))
                dst.writestr(fixed, data)
                continue
            fixed.file_size = info.file_size
            with src.open(info) as r, dst.open(fixed, "w") as w:
                shutil.copyfileobj(r, w, 1 << 20)
    tmp.replace(path)


def xlsx_data_problems(
    xlsx_path: Path, table_path: Path, indices: Sequence[int] | None, table: str = "works"
) -> list[str]:
    """Where the workbook's data sheet differs from the table (all rows, or the sample's)."""
    from openpyxl import load_workbook

    wb = load_workbook(xlsx_path, read_only=True)
    if table not in wb.sheetnames:
        return [f"{xlsx_path.name}: no {table} sheet"]
    got = wb[table].iter_rows(values_only=True)
    header = [str(v) for v in next(got)]
    if header != fields.names(table):
        return [f"{xlsx_path.name}: its {table} header differs from the table's columns"]
    wanted = set(indices) if indices is not None else None
    for position, want in enumerate(flat_rows(table_path)):
        if wanted is not None and position not in wanted:
            continue
        row = next(got, None)
        if row is None:
            return [f"{xlsx_path.name}: fewer rows than the table"]
        cells = [_cell_text(v) for v in row]
        cells += [""] * (len(want) - len(cells))  # read-only mode drops trailing empty cells
        if cells != want:
            return [f"{xlsx_path.name}: a row at table position {position} differs"]
    if next(got, None) is not None:
        return [f"{xlsx_path.name}: more rows than the table"]
    return []


def _cell_text(value: Any) -> str:
    """A workbook cell read back as its CSV text: a date cell comes back as a datetime."""
    if isinstance(value, datetime):
        return value.date().isoformat()
    return flat(value)


# -- codebook.csv -------------------------------------------------------------------------------

CODEBOOK_COLUMNS = ["column", "kind", "code", "label", "definition", "decision_rules"]


def codebook_rows(codebook: Any, merged_definition: str) -> list[dict[str, str]]:
    """``codebook.csv``: every released variable with its codes, every released flag and
    topic column with 1 and 0, with labels and definitions from the codebook."""
    by_name = {v.name: v for v in codebook.variables}
    out: list[dict[str, str]] = []

    def rules(v: Any) -> str:
        return " | ".join(" ".join(str(r).split()) for r in (v.decision_rules or []))

    for name in fields.MAIN:
        v = by_name[name]
        out.append(
            {
                "column": name,
                "kind": "variable",
                "code": "",
                "label": v.label,
                "definition": " ".join(v.definition.split()),
                "decision_rules": rules(v),
            }
        )
        for c in v.categories:
            out.append(
                {
                    "column": name,
                    "kind": "code",
                    "code": c.code,
                    "label": c.label,
                    "definition": " ".join((c.definition or "").split()),
                    "decision_rules": "",
                }
            )
    for name in fields.RELEASED_FLAGS:
        if name in by_name:
            v = by_name[name]
            label, definition, rule = v.label, " ".join(v.definition.split()), rules(v)
        else:
            label = "Uses existing data or records (computational or archival)"
            definition = (
                f"The merged flag: {merged_definition}. Present when method_computational or "
                "method_secondary_archival is present. Its parts: "
                + " | ".join(
                    f"{p}: {' '.join(by_name[p].definition.split())}"
                    for p in ("method_computational", "method_secondary_archival")
                )
            )
            rule = ""
        out.append(
            {
                "column": name,
                "kind": "flag",
                "code": "1 / 0",
                "label": label,
                "definition": definition,
                "decision_rules": rule,
            }
        )
    topics = {c.code: c for c in by_name["primary_topic"].categories}
    for t in fields.RELEASED_TOPICS:
        c = topics[t]
        out.append(
            {
                "column": f"topic_{t}",
                "kind": "topic",
                "code": "1 / 0",
                "label": c.label,
                "definition": (
                    "1 when the topic is the work's primary_topic or one of its two secondary "
                    "topics, else 0. " + " ".join((c.definition or "").split())
                ),
                "decision_rules": "",
            }
        )
    return out


def write_dict_csv(path: Path, columns: Sequence[str], rows: Iterable[Mapping[str, Any]]) -> int:
    n = 0
    with path.open("w", encoding="utf-8", newline="") as handle:
        w = csv.DictWriter(handle, fieldnames=list(columns), lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: flat(r.get(k)) for k in columns})
            n += 1
    return n


def table_rows(path: Path) -> int:
    return pq.read_metadata(path).num_rows


def empty_table(table: str) -> pa.Table:
    return fields.schema(table).empty_table()
