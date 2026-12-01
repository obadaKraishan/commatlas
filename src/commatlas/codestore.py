"""The codes store: every set of codes the frozen set-up made, by the text it was made from.

A work's codes are kept with its **input key**, the re-tagging rule's key
(``docs/validation-plan.md``, section 4b). Since 2026-12-01 (the maintainer's decision, made
after the first monthly run) it is the **normalized text key** (``input_key``): the SHA-256 of
the text the model reads, ``tagging.unit_text``, after the abstract's leading heading word is
dropped and the whole text is normalized (``key_text``). So a work whose title or abstract
changed only in formatting, or lost a heading word such as "Abstract" at its start, keeps its
codes. The **plain key** (``plain_key``), the SHA-256 of ``tagging.unit_text`` as it is, was
the rule's key until then; every row keeps it, for the record.

A work of the tagging population is tagged again exactly when its current key has no codes in
the store, so codes made by one monthly run are used by every later version, whichever version
that one was compared with.

The store is a folder of Parquet parts, each written once and never changed:
``part-0000-population-v1.parquet`` holds version 1.0.0's codes (the population run), and each
monthly run adds a part per slice. When a work and key appear in more than one part (after the
change of key, a work tagged again for a formatting change), the earliest part's codes are the
ones used: the parts are read in the order of their names, the population run first, then the
monthly runs by date.

The parts hold ids and codes, never a text, and stay on the data drive (gitignored).
"""

from __future__ import annotations

import hashlib
import re
import shutil
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from commatlas import drift, population, tagging

#: The rule the store's ``input_key`` follows (``state.json`` records the store's).
KEY_RULE = "normalized"
PLAIN_RULE = "plain"
#: The words dropped from the start of an abstract before its key is taken: the heading word
#: OpenAlex once put in front of abstracts and then removed ("abstract", in 3,131 abstracts of
#: the first monthly run, the only leading word removed), and "summary" (the maintainer,
#: 2026-12-01). Only one word, and only at the start of the abstract.
HEADINGS = ("abstract", "summary")
SEED = "part-0000-population-v1.parquet"
PREFIX = "part-"
#: A monthly run's part: ``part-monthly-YYYYMMDD-<model>-sNN.parquet``.
MONTHLY_PART = re.compile(r"^part-monthly-(\d{4})(\d{2})(\d{2})-")


class StoreError(RuntimeError):
    """The store is missing, or a part would repeat one."""


def plain_key(title: str | None, abstract: str | None) -> str:
    """The SHA-256 of the text the model reads (``tagging.unit_text``), as it is."""
    return hashlib.sha256(tagging.unit_text(title, abstract or "").encode("utf-8")).hexdigest()


def key_text(title: str | None, abstract: str | None) -> str:
    """The text the key hashes. The abstract (empty when there is none) is normalized
    (``drift.normalized``: Unicode NFKC, lower case, every punctuation character replaced by a
    space, runs of white space collapsed to one space, the ends trimmed), and its first word is
    dropped when it is one of ``HEADINGS``; then the text the model reads is built from the
    title and that abstract (``tagging.unit_text``) and normalized the same way."""
    body = drift.normalized(abstract or "") or ""
    first, _, rest = body.partition(" ")
    if first in HEADINGS:
        body = rest
    return drift.normalized(tagging.unit_text(title, body)) or ""


def input_key(title: str | None, abstract: str | None) -> str:
    """The re-tagging rule's key: the SHA-256 (hexadecimal) of ``key_text`` in UTF-8."""
    return hashlib.sha256(key_text(title, abstract).encode("utf-8")).hexdigest()


def schema(names: Sequence[str]) -> pa.Schema:
    """The population table's columns (``population.table_schema``), with the key, the plain
    key and when the row joined the store."""
    base = population.table_schema(names)
    return pa.schema(
        [*base, ("input_key", pa.string()), ("plain_key", pa.string()), ("added_utc", pa.string())]
    )


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class CodeStore:
    def __init__(self, folder: Path, names: Sequence[str]):
        self.folder = Path(folder)
        self.names = list(names)

    def parts(self) -> list[Path]:
        """The parts, earliest first (the seed, then the monthly runs by date)."""
        return sorted(self.folder.glob(f"{PREFIX}*.parquet"))

    def exists(self) -> bool:
        return bool(self.parts())

    def read(self, columns: Sequence[str] | None = None) -> pa.Table:
        parts = self.parts()
        if not parts:
            raise StoreError(f"the codes store {self.folder} has no part: seed it first")
        return pa.concat_tables([pq.read_table(p, columns=columns) for p in parts])

    def keys(self) -> set[tuple[str, str]]:
        t = self.read(["id", "input_key"])
        return set(zip(t["id"].to_pylist(), t["input_key"].to_pylist(), strict=True))

    def lookup(self, wanted: Mapping[str, str]) -> dict[str, dict[str, Any]]:
        """work id -> its stored row, for each (id, key) of ``wanted`` that the store holds; the
        earliest part's row when several hold it."""
        found: dict[str, dict[str, Any]] = {}
        ids = pa.array(sorted(wanted), type=pa.string())
        for part in self.parts():
            t = pq.read_table(part)
            for r in t.filter(pc.is_in(t["id"], value_set=ids)).to_pylist():
                if wanted.get(r["id"]) == r["input_key"] and r["id"] not in found:
                    found[r["id"]] = r
        return found

    def add(
        self,
        name: str,
        rows: Iterable[Mapping[str, Any]],
        keys: Mapping[str, str],
        plain: Mapping[str, str],
    ) -> int:
        """Write one part, ``part-<name>.parquet``, of the rows whose (id, key) is new to the
        store, each with its key from ``keys`` and its plain key from ``plain``; returns how
        many were written. A part is written once: a name already used is refused."""
        path = self.folder / f"{PREFIX}{name}.parquet"
        if path.exists():
            raise StoreError(f"the part {path.name} exists already")
        held = self.keys() if self.exists() else set()
        added = _now()
        out = []
        for r in rows:
            key = keys[r["id"]]
            if (r["id"], key) in held:
                continue
            held.add((r["id"], key))
            row = {k: r.get(k) for k in schema(self.names).names}
            out.append({**row, "input_key": key, "plain_key": plain[r["id"]], "added_utc": added})
        if not out:
            return 0
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        pq.write_table(pa.Table.from_pylist(out, schema=schema(self.names)), tmp)
        tmp.replace(path)
        return len(out)


def text_keys(works_table: Path, ids: Iterable[str]) -> dict[str, tuple[str, str]]:
    """work id -> (key, plain key), from a works table's titles and abstracts, for ``ids``."""
    wanted = set(ids)
    out: dict[str, tuple[str, str]] = {}
    for batch in pq.ParquetFile(works_table).iter_batches(
        columns=["id", "title", "abstract"], batch_size=50_000
    ):
        for r in batch.to_pylist():
            if r["id"] in wanted:
                out[r["id"]] = (
                    input_key(r["title"], r["abstract"]),
                    plain_key(r["title"], r["abstract"]),
                )
    return out


def seed(store: CodeStore, tags_table: Path, works_table: Path) -> dict[str, int]:
    """The first part: version 1.0.0's codes (``population_v1_tags.parquet``), each keyed by
    the title and abstract it was made from (version 1.0.0's internal works table). Refused
    when the store has a part already."""
    if store.exists():
        raise StoreError(f"the codes store {store.folder} is seeded already")
    tags = pq.read_table(tags_table).to_pylist()
    keys = text_keys(works_table, {r["id"] for r in tags})
    missing = {r["id"] for r in tags} - set(keys)
    if missing:
        raise StoreError(f"{len(missing):,} coded works are not in the works table")
    added = store.add(
        SEED.removeprefix(PREFIX).removesuffix(".parquet"),
        tags,
        {w: k for w, (k, _) in keys.items()},
        {w: p for w, (_, p) in keys.items()},
    )
    return {"works": len(tags), "added": added}


def rekey(
    store: CodeStore,
    source: Callable[[Path], Path],
    *,
    aside: Path,
    dry_run: bool = False,
) -> dict[str, Any]:
    """The store re-keyed from the plain key to the normalized one, keeping every row.

    Each part's rows are read with the works table its codes were made from (``source(part)``).
    Every row's stored key must equal the plain key of that text, or nothing is written. The
    re-keyed parts are written to a new folder under the same names; then the old folder is
    moved to ``aside`` (kept, never deleted) and the new one takes its place. Each part keeps
    its rows: the counts before and after must be equal. Returns counts only."""
    parts = store.parts()
    if not parts:
        raise StoreError(f"the codes store {store.folder} has no part")
    if aside.exists():
        raise StoreError(f"{aside} exists already")
    tmp = store.folder.with_name(store.folder.name + ".rekey-tmp")
    if tmp.exists():
        raise StoreError(f"{tmp} exists already: a re-key stopped half way; look, then remove it")
    held: set[tuple[str, str]] = set()
    counts: dict[str, Any] = {"parts": len(parts), "by_part": {}}
    rows_before = rows_after = repeated = changed_key = 0
    written: list[tuple[Path, pa.Table]] = []
    for part in parts:
        t = pq.read_table(part)
        if "plain_key" in t.schema.names:
            raise StoreError(f"{part.name} has a plain key already: the store is re-keyed")
        ids = t["id"].to_pylist()
        keys = text_keys(source(part), ids)
        missing = set(ids) - set(keys)
        if missing:
            raise StoreError(f"{part.name}: {len(missing):,} works are not in its works table")
        stored = t["input_key"].to_pylist()
        wrong = sum(1 for w, k in zip(ids, stored, strict=True) if keys[w][1] != k)
        if wrong:
            raise StoreError(
                f"{part.name}: {wrong:,} stored keys are not the plain key of their text; "
                "nothing was written"
            )
        new = [keys[w][0] for w in ids]
        n_repeated = 0
        for w, k in zip(ids, new, strict=True):
            n_repeated += (w, k) in held
            held.add((w, k))
        out = t.set_column(t.schema.get_field_index("input_key"), "input_key", pa.array(new))
        out = out.append_column("plain_key", pa.array(stored, pa.string()))
        out = out.select(schema(store.names).names).cast(schema(store.names))
        if out.num_rows != t.num_rows:
            raise StoreError(f"{part.name}: the rows differ after the re-key")
        written.append((part, out))
        rows_before += t.num_rows
        rows_after += out.num_rows
        repeated += n_repeated
        changed_key += sum(1 for a, b in zip(stored, new, strict=True) if a != b)
        counts["by_part"][part.name] = {"rows": t.num_rows, "repeats_an_earlier_part": n_repeated}
    counts.update(
        rows_before=rows_before,
        rows_after=rows_after,
        works_and_keys=len(held),
        rows_repeating_an_earlier_part=repeated,
        rows_whose_key_changed=changed_key,
    )
    if rows_before != rows_after:
        raise StoreError("the rows before and after the re-key differ")
    if dry_run:
        return {**counts, "written": False}
    tmp.mkdir(parents=True)
    for part, table in written:
        pq.write_table(table, tmp / part.name)
    check = sum(pq.read_metadata(tmp / p.name).num_rows for p, _ in written)
    if check != rows_before:
        raise StoreError(f"the re-keyed parts hold {check:,} rows, not {rows_before:,}")
    shutil.move(str(store.folder), str(aside))
    shutil.move(str(tmp), str(store.folder))
    return {**counts, "written": True}


def part_run_date(part: Path) -> str | None:
    """The run date of a monthly run's part ("2026-11-26"), None for another part."""
    m = MONTHLY_PART.match(part.name)
    return f"{m[1]}-{m[2]}-{m[3]}" if m else None
