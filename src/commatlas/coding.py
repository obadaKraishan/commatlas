"""The coding kit: blank coding sheets for the pilot and the gold set, and their checks (P18).

The sheets hold titles and abstracts, so they live in ``data/interim/coding/`` (gitignored)
and go to coders as files, never through the repository. Every sheet is rebuilt from the
tracked design file (``data/gold/samples_<version>.csv``: ids, cells and weights), so the same
works come back in the same seeded order; nothing is redrawn.
"""

from __future__ import annotations

import csv
from collections.abc import Sequence
from pathlib import Path

#: The columns of a coding sheet around the codebook's variables.
LEAD_COLUMNS = ["id", "journal", "year", "title", "abstract"]
TRAIL_COLUMNS = ["coder", "provenance", "codebook", "notes"]
SAMPLES = ("pilot", "gold")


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


def coded_cells(path: Path, variables: Sequence[str]) -> int:
    """How many variable cells of an existing CSV sheet are filled in."""
    with Path(path).open(newline="", encoding="utf-8") as handle:
        return sum(
            1 for row in csv.DictReader(handle) for v in variables if (row.get(v) or "").strip()
        )
