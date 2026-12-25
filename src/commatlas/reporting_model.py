"""The model's reading of the reporting study's texts, with the set-up that CommAtlas's tags are
made with (``data/gold/freeze_*.json``) and the study's own codebook and rules.

``read_works`` refuses to send anything until every coder's sheet has passed its check: the
model never reads a work before the people do. Nothing here prints a text.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import reliacode

from commatlas import tagging
from commatlas.codebook import label
from commatlas.reporting import ReportingError

#: The most that one reading may cost, and all of the pilot's readings together (USD).
RUN_LIMIT_USD = 0.45
PILOT_LIMIT_USD = 2.00

#: The set-ups compared on the pilot (docs/reporting-study.md, section 10, item 15): what each one
#: changes in the frozen set-up of CommAtlas's tags.
SETUPS: dict[str, dict[str, Any]] = {
    "a": {},
    "b": {"effort": "high", "max_tokens": 8000},
    "c": {"model": "claude-sonnet-5-6", "max_tokens": 8000},
}
#: Sonnet costs twenty times as much, and reliacode keeps back the worst case before it sends: its
#: one reading may use what is left of the pilot's limit.
RUN_LIMITS = {"a": RUN_LIMIT_USD, "b": RUN_LIMIT_USD, "c": PILOT_LIMIT_USD}

#: The settings taken from the frozen set-up as they are.
FROZEN = (
    "model",
    "model_license",
    "model_revision",
    "base_url",
    "api_key_env",
    "temperature",
    "seed",
    "max_tokens",
    "structured_output",
    "attempts",
    "part_size",
    "context_tokens",
    "answer_reserve",
    "extra_body",
    "recipe",
    "backend",
    "route",
    "cache",
    "thinking",
    "effort",
    "api_version",
)


def frozen_settings(freeze: Path, run_id: str, setup: str = "a") -> tagging.Settings:
    """The settings of the frozen set-up under a run id of the study's own, with what one of the
    compared set-ups changes."""
    fields = json.loads(Path(freeze).read_text(encoding="utf-8"))["manifest_fixed_fields"]
    settings = tagging.Settings(run_id=run_id, **{name: fields[name] for name in FROZEN})
    return replace(settings, **SETUPS[setup])


def made_with(run_dir: Path, settings: tagging.Settings) -> bool:
    """Whether a reading's manifest holds these settings."""
    path = Path(run_dir) / "manifest.json"
    if not path.is_file():
        return False
    held = json.loads(path.read_text(encoding="utf-8"))
    names = [n for n in FROZEN if n in tagging.FIXED]
    return all(held.get(n, tagging.FIXED_DEFAULTS.get(n)) == getattr(settings, n) for n in names)


def spent(runs: Path) -> float:
    """What the readings in a folder have cost so far, from their own records (USD)."""
    total = 0.0
    for path in sorted(Path(runs).glob(f"*/{tagging.INVOCATIONS}")):
        ends = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        costs = [e["ledger_cost"] for e in ends if e.get("event") == "end"]
        if len(costs) < sum(e.get("event") == "start" for e in ends) or None in costs:
            # A start with no end on record: its whole limit counts as spent.
            starts = [e.get("budget") or {} for e in ends if e.get("event") == "start"]
            total += max((b.get("cost_limit") or RUN_LIMIT_USD for b in starts), default=0.0)
        elif costs:
            total += max(costs)
    return total


def waiting_for(coders: Sequence[str], checks: Path, sheets: Path) -> list[str]:
    """The coders whose sheet has not passed its check, or was changed after it."""
    out = []
    for coder in coders:
        record = checks / f"{coder}.check.json"
        sheet = sheets / f"{coder}.xlsx"
        if not record.is_file() or not sheet.is_file():
            out.append(coder)
            continue
        held = json.loads(record.read_text(encoding="utf-8"))
        now = hashlib.sha256(sheet.read_bytes()).hexdigest()
        if not held.get("complete") or held.get("sheet_sha256") != now:
            out.append(coder)
    return out


def read_works(
    codebook: Any,
    units: Sequence[tuple[str, str]],
    runs: Path,
    settings: tagging.Settings,
    prices: Any,
    *,
    kind: str,
    waiting: Sequence[str],
    run_limit: float = RUN_LIMIT_USD,
    echo: Callable[[str], object] = print,
    backend_factory: Callable[..., Any] = tagging.make_backend,
) -> tagging.Execution:
    """One reading of the works, by Message Batches; the same call again resumes it."""
    if waiting:
        raise ReportingError(
            f"nothing is sent: no checked sheet from {', '.join(waiting)}. The model reads the "
            "works only after the people have coded them"
        )
    run_dir = Path(runs) / settings.run_id
    others = spent(runs) - (spent_by(run_dir) if run_dir.is_dir() else 0.0)
    limit = round(min(run_limit, PILOT_LIMIT_USD - others), 4)
    if limit <= 0:
        raise ReportingError(f"nothing is sent: ${others:.2f} of ${PILOT_LIMIT_USD:.2f} is spent")
    manifest = tagging.manifest_for(
        codebook,
        settings,
        tagging.selection_record(kind, [w for w, _ in units]),
        label(codebook),
    )
    return tagging.execute_batches(
        codebook,
        units,
        run_dir,
        manifest,
        budget=reliacode.Budget(cost_limit=limit),
        prices=prices,
        settings=settings,
        backend_factory=backend_factory,
        echo=echo,
    )


def spent_by(run_dir: Path) -> float:
    """What one reading has cost so far, from its last record (USD)."""
    path = Path(run_dir) / tagging.INVOCATIONS
    if not path.is_file():
        return 0.0
    ends = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    costs = [e["ledger_cost"] for e in ends if e.get("event") == "end"]
    return max((c for c in costs if c is not None), default=0.0)


def cost_per_work(run_dir: Path) -> float:
    """What one work cost in a reading by batches, the warm-ups left out (USD)."""
    path = Path(run_dir) / tagging.INVOCATIONS
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    warm = sum(e.get("cost") or 0.0 for e in events if e.get("event") == "warm_up")
    return (spent_by(run_dir) - warm) / max(len(run_codes(run_dir)), 1)


def run_codes(run_dir: Path) -> dict[str, dict[str, str | None]]:
    """The codes of a reading: {id: {variable: code or None}}."""
    out: dict[str, dict[str, str | None]] = {}
    for path in tagging.part_paths(Path(run_dir)):
        for r in pq.read_table(path, columns=["id", "variable", "code"]).to_pylist():
            out.setdefault(r["id"], {})[r["variable"]] = r["code"]
    return out


def run_counts(run_dir: Path) -> dict[str, Any]:
    """A reading's counts: tokens and answers by work, cut-off answers, cost. No text."""
    works: dict[str, dict[str, int]] = {}
    cut = set()
    for path in tagging.part_paths(Path(run_dir)):
        t = pq.read_table(
            path, columns=["id", "prompt_tokens", "completion_tokens", "finish_reason", "answers"]
        )
        for r in t.to_pylist():
            if r["prompt_tokens"] is not None:
                works[r["id"]] = {
                    "prompt_tokens": r["prompt_tokens"],
                    "completion_tokens": r["completion_tokens"],
                    "answers": r["answers"],
                }
            if r["finish_reason"] == "max_tokens":
                cut.add(r["id"])
    return {
        "works": works,
        "cut_off_at_the_limit": sorted(cut),
        "cost_usd": spent_by(run_dir),
        **{k: v for k, v in tagging.run_summary(Path(run_dir)).items() if k != "parts"},
    }


def setup_record(
    codebook: Any,
    settings: tagging.Settings,
    *,
    setup: str,
    prices: Mapping[str, Any],
    usd_for_the_sample: float,
    pilot: Mapping[str, Any],
) -> dict[str, Any]:
    """One frozen set-up: its settings, its price and the hash of its prompt."""
    manifest = tagging.manifest_for(codebook, settings, {}, label(codebook))
    return {
        "setup": setup,
        "model": settings.model,
        "unit_prompt": manifest["unit_prompt"],
        "settings": {k: v for k, v in asdict(settings).items() if k in FROZEN},
        "price": {
            "usd_per_million_tokens": dict(prices[settings.model]),
            "usd_for_the_sample": round(usd_for_the_sample, 2),
            "note": "the sample's price is the pilot's price per work, the warm-up left out",
        },
        "pilot": dict(pilot),
        "manifest_fixed_fields": {
            k: manifest.get(k) for k in tagging.FIXED if k not in tagging.OWN_FIELDS
        },
    }


def freeze_record(
    codebook: Any,
    study: Mapping[str, Any],
    comparison: Mapping[str, Any] | None = None,
    *,
    today: str,
    commit: str,
    prices: Path,
    choice: Mapping[str, Any] | None = None,
    departure: str | None = None,
    sample_limit_usd: float | None = None,
) -> dict[str, Any]:
    """The frozen record of the study: what a later reading must equal. ``study`` is the set-up
    whose codes are the study's; ``comparison`` reads the same works, and only stands beside it."""
    record: dict[str, Any] = {
        "what": "The frozen set-up of the reporting study (docs/reporting-study.md, section 5), "
        "fixed after the pilot and before any gold work is read by a model.",
        "frozen_on": today,
        "codebook": {"label": label(codebook), "hash": codebook.content_hash()},
        "text": "the whole text as commatlas.tei.full_text writes it; nothing is cut",
        "study": dict(study),
    }
    if comparison is not None:
        record["comparison"] = dict(comparison)
        record["comparison_note"] = (
            "It codes the same works and is scored against the gold codes at the same time, once. "
            "The study's set-up stays whatever the gold set shows."
        )
    if choice is not None:
        record["choice"] = dict(choice)
    if departure is not None:
        record["departure_from_the_rule"] = departure
    if sample_limit_usd is not None:
        record["limit_for_the_sample_usd"] = sample_limit_usd
    return record | {
        "reliacode": {
            "commit": tagging.installed_reliacode_commit(),
            "version": reliacode.__version__,
        },
        "commatlas_commit": commit,
        "prices": {
            "file": prices.as_posix(),
            "sha256": hashlib.sha256(prices.read_bytes()).hexdigest(),
        },
    }
