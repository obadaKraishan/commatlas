"""The codes store: every set of codes the frozen set-up made, by the text it was made from.

A work's codes are kept with its **input key**: the SHA-256 of the text the model read, the
title then the abstract as ``tagging.unit_text`` joins them. The re-tagging rule
(``docs/validation-plan.md``, section 4b) keeps the plain hash: the drift measurement of
2026-11-26 found formatting in 4 of 46 changes, so a normalized hash was not taken. A work of
the tagging population is tagged again exactly when its current key has no codes in the store,
so codes made by one monthly run are used by every later version, whichever version that one
was compared with.

The store is a folder of Parquet parts, each written once and never changed:
``part-0000-population-v1.parquet`` holds version 1.0.0's codes (the population run), and each
monthly run adds a part per slice. A work and key appear once in the store; the first codes
made for them are the ones kept.

The parts hold ids and codes, never a text, and stay on the data drive (gitignored).
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from commatlas import population, tagging

KEY_RULE = "plain"
SEED = "part-0000-population-v1.parquet"
PREFIX = "part-"


class StoreError(RuntimeError):
    """The store is missing, or a part would repeat one."""


def input_key(title: str | None, abstract: str | None) -> str:
    """The SHA-256 of the text the model reads (``tagging.unit_text``)."""
    return hashlib.sha256(tagging.unit_text(title, abstract or "").encode("utf-8")).hexdigest()


def schema(names: Sequence[str]) -> pa.Schema:
    """The population table's columns (``population.table_schema``), with the key and when
    the row joined the store."""
    base = population.table_schema(names)
    return pa.schema([*base, ("input_key", pa.string()), ("added_utc", pa.string())])


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class CodeStore:
    def __init__(self, folder: Path, names: Sequence[str]):
        self.folder = Path(folder)
        self.names = list(names)

    def parts(self) -> list[Path]:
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
        """work id -> its stored row, for each (id, key) of ``wanted`` that the store holds."""
        found: dict[str, dict[str, Any]] = {}
        ids = pa.array(sorted(wanted), type=pa.string())
        for part in self.parts():
            t = pq.read_table(part)
            for r in t.filter(pc.is_in(t["id"], value_set=ids)).to_pylist():
                if wanted.get(r["id"]) == r["input_key"] and r["id"] not in found:
                    found[r["id"]] = r
        return found

    def add(self, name: str, rows: Iterable[Mapping[str, Any]], keys: Mapping[str, str]) -> int:
        """Write one part, ``part-<name>.parquet``, of the rows whose (id, key) is new to the
        store, each with its key from ``keys``; returns how many were written. A part is
        written once: a name already used is refused."""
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
            out.append({**row, "input_key": key, "added_utc": added})
        if not out:
            return 0
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        pq.write_table(pa.Table.from_pylist(out, schema=schema(self.names)), tmp)
        tmp.replace(path)
        return len(out)


def seed(store: CodeStore, tags_table: Path, works_table: Path) -> dict[str, int]:
    """The first part: version 1.0.0's codes (``population_v1_tags.parquet``), each keyed by
    the title and abstract it was made from (version 1.0.0's internal works table). Refused
    when the store has a part already."""
    if store.exists():
        raise StoreError(f"the codes store {store.folder} is seeded already")
    tags = pq.read_table(tags_table).to_pylist()
    wanted = {r["id"] for r in tags}
    keys: dict[str, str] = {}
    for batch in pq.ParquetFile(works_table).iter_batches(columns=["id", "title", "abstract"]):
        for r in batch.to_pylist():
            if r["id"] in wanted:
                keys[r["id"]] = input_key(r["title"], r["abstract"])
    missing = wanted - set(keys)
    if missing:
        raise StoreError(f"{len(missing):,} coded works are not in the works table")
    added = store.add(SEED.removeprefix(PREFIX).removesuffix(".parquet"), tags, keys)
    return {"works": len(tags), "added": added}
