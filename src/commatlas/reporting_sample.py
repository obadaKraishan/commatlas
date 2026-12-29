"""The models' reading of the reporting study's sample (``docs/reporting-study.md``, sections 5 and
6, and section 10, items 19 and 23).

``read`` has both frozen set-ups code all works of the sample in one go, by Message Batches. It
sends nothing until every one of these holds, and says which does not:

- both gold sheets are complete, locked and public, no other gold sheet is being filled in, and
  none was changed after its lock;
- every work of the sample has its final status: its text is there, or its cell has no work left;
- the freeze file, the codebook, the prompt, the settings, reliacode and the price table are the
  frozen ones.

**In slices.** Before a batch is sent, reliacode keeps back what it could cost at the worst, which
for all works at once is more than the limit. So each set-up reads ``SLICE`` works at a time, the
longest texts first: what is kept back gets smaller as the money gets less. The gold works are
spread over the slices like all others. The comparison (Claude Haiku) reads first, so that a fault
shows up at its price. Both set-ups share one limit.

**It resumes.** The same command goes on after a stop; a finished slice is never sent again.

``--dry-run`` prints the sizes, the expected price and what still stands in the way. It sends
nothing. Nothing here prints a title, a text or a code.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import reliacode

from commatlas import content, reporting, tagging, tei
from commatlas import reporting_gold as gold
from commatlas import reporting_model as model
from commatlas.codebook import label
from commatlas.config import Paths, load_named_secret
from commatlas.population import request_cost
from commatlas.reporting import ReportingError
from commatlas.reporting_cli import (
    EXIT_BUDGET,
    _pilot_ids,
    _sha,
    _study_codebook,
    local,
    orders_path,
    runs_dir,
    store,
    tracked,
)

FREEZE = "freeze_2026-12-25.json"
FREEZE_SHA256 = "bf3951536fb76dc06071e729cb4d45a0909e61902509191b8e5cc17ec59132e9"
#: The most that both set-ups together may cost (USD).
LIMIT_USD = 35.0
SLICE = 100
STUDY, COMPARISON = "study", "comparison"
#: The order of the readings.
ROLES = (COMPARISON, STUDY)

make_backend = tagging.make_backend


def sample_runs(paths: Paths) -> Path:
    """The readings of the sample: apart from the pilot's, which have a limit of their own."""
    return local(paths) / "sample-runs"


def run_dir_of(paths: Paths, role: str, number: int) -> Path:
    return sample_runs(paths) / f"sample-v1-{role}-s{number:02d}"


# -- what must hold before anything is sent -------------------------------------------------------


def read_freeze(paths: Paths) -> dict[str, Any]:
    path = tracked(paths) / FREEZE
    if not path.is_file() or _sha(path) != FREEZE_SHA256:
        raise ReportingError(f"{FREEZE} is not the frozen record of the study")
    return dict(json.loads(path.read_text(encoding="utf-8")))


def settings_of(freeze: Mapping[str, Any], role: str, run_id: str) -> tagging.Settings:
    return tagging.Settings(run_id=run_id, **freeze[role]["settings"])


def not_as_frozen(freeze: Mapping[str, Any], codebook: Any) -> list[str]:
    """What differs from the frozen record: the codebook, each set-up's prompt and settings,
    reliacode, the price table."""
    out = []
    if codebook.content_hash() != freeze["codebook"]["hash"]:
        out.append("the codebook is not the frozen one")
    for role in ROLES:
        settings = settings_of(freeze, role, "x")
        now = json.loads(json.dumps(tagging.manifest_for(codebook, settings, {}, label(codebook))))
        held = freeze[role]["manifest_fixed_fields"]
        names = [n for n, value in held.items() if now.get(n) != value]
        if now["unit_prompt"] != freeze[role]["unit_prompt"] and "unit_prompt" not in names:
            names.append("unit_prompt")
        if names:
            out.append(f"the {role}'s set-up is not the frozen one ({', '.join(names)})")
    if tagging.installed_reliacode_commit() != freeze["reliacode"]["commit"]:
        out.append("the installed reliacode is not the frozen one")
    prices = Path(freeze["prices"]["file"])
    if not prices.is_file() or _sha(prices) != freeze["prices"]["sha256"]:
        out.append("the price table is not the frozen one")
    return out


def sample_ids(paths: Paths) -> tuple[list[str], int]:
    """The works of the sample whose text is there, and how many works have no final status yet."""
    index = store(paths).rows()
    rows = content.wanted(reporting.read_orders(orders_path(paths)), index)
    there = [r["id"] for r in rows if r["id"] in index]
    return there, len(rows) - len(there)


def in_the_way(paths: Paths, freeze: Mapping[str, Any], codebook: Any) -> list[str]:
    """Every reason why nothing may be sent now."""
    out = not_as_frozen(freeze, codebook)
    ids, waiting = sample_ids(paths)
    if waiting:
        out.append(f"{waiting} works of the sample have no final status yet")
    try:
        gold.both_locked(paths)
        lost = {r["id"] for r in gold.gold_works(paths)} - set(ids)
        if lost:
            out.append(f"{len(lost)} gold works are not in the sample")
    except ReportingError as exc:
        out.append(str(exc))
    return out


# -- sizes, slices and prices ---------------------------------------------------------------------


def check_works_table(paths: Paths, works_table: Path) -> None:
    frame = json.loads((tracked(paths) / "frame_v1.json").read_text(encoding="utf-8"))
    if _sha(works_table) != frame["works_table_sha256"]:
        raise ReportingError(f"the works table is not that of version {frame['version']}")


def read_texts(paths: Paths, works_table: Path, ids: Sequence[str]) -> list[tuple[str, str]]:
    """The works as the models get them, the longest first."""
    check_works_table(paths, works_table)
    texts = store(paths)
    titles = {w.id: w.title for w in reporting.frame(works_table)}
    units = [(w, tei.full_text(titles[w], tei.parse(texts.read(w)))) for w in ids]
    return sorted(units, key=lambda u: (-len(u[1]), u[0]))


def slices(units: Sequence[tuple[str, str]]) -> list[list[tuple[str, str]]]:
    return [list(units[i : i + SLICE]) for i in range(0, len(units), SLICE)]


@dataclass(frozen=True)
class Rates:
    """What one set-up used in the pilot: prompt tokens by the text's length, the answer, and the
    part of the prompt that every request shares, which the cache holds."""

    fixed: float
    per_character: float
    answer: float
    shared: int
    warm_per_character: float

    def prompt(self, characters: int) -> float:
        return self.fixed + self.per_character * characters


def pilot_rates(run_dir: Path, lengths: Mapping[str, int]) -> Rates:
    """The rates of a reading of the pilot, from its own records (tokens only)."""
    works = model.run_counts(run_dir)["works"]
    xs = [lengths[w] for w in works]
    line = statistics.linear_regression(xs, [r["prompt_tokens"] for r in works.values()])
    events = (run_dir / tagging.INVOCATIONS).read_text(encoding="utf-8").splitlines()
    warm = next(e for e in map(json.loads, events) if e.get("event") == "warm_up")
    shared = warm["cache_write_tokens"] or warm["cache_read_tokens"]
    return Rates(
        fixed=line.intercept,
        per_character=line.slope,
        answer=statistics.mean(r["completion_tokens"] for r in works.values()),
        shared=shared,
        warm_per_character=(warm["prompt_tokens"] - shared) / warm["text_characters"],
    )


def _cost(prompt: float, answer: float, shared: float, price: Any, *, warm: bool) -> float:
    """One request's price: its text as plain input, the shared part from the cache. A warm-up is
    a call of its own at the full price, and writes the shared part."""
    if price.long_prompt_above is not None and prompt > price.long_prompt_above:
        price = price.long_prompt_price
    cached = price.cache_write_1h_per_million if warm else price.cache_read_per_million
    total = (prompt - shared) * price.input_per_million + shared * cached
    total = (total + answer * price.output_per_million) / 1_000_000
    return total if warm or price.batch_discount is None else total * (1 - price.batch_discount)


def expected_price(parts: Sequence[Sequence[int]], rates: Rates, price: Any) -> dict[str, float]:
    """The price of a reading in slices (each given by its texts' lengths), at the pilot's rates,
    with one warm-up a slice; and the most that reliacode keeps back for one slice."""
    works = sum(
        _cost(rates.prompt(n), rates.answer, rates.shared, price, warm=False)
        for part in parts
        for n in part
    )
    warm = [rates.shared + rates.warm_per_character * max(part) for part in parts]
    warm_ups = sum(_cost(p, rates.answer, rates.shared, price, warm=True) for p in warm)
    kept = [
        len(part) * request_cost(round(p), round(rates.answer), price)
        for part, p in zip(parts, warm, strict=True)
    ]
    return {
        "works": works,
        "warm_ups": warm_ups,
        "all": works + warm_ups,
        "kept_back_at_most": max(kept, default=0.0),
        "kept_back_for_the_last_slice": kept[-1] if kept else 0.0,
    }


# -- the reading ----------------------------------------------------------------------------------


def last_end(run_dir: Path) -> dict[str, Any] | None:
    """The record of a run's last ending; None when it has none."""
    path = run_dir / tagging.INVOCATIONS
    if not path.is_file():
        return None
    events = map(json.loads, path.read_text(encoding="utf-8").splitlines())
    return next((e for e in reversed(list(events)) if e.get("event") == "end"), None)


def finished(run_dir: Path) -> bool:
    end = last_end(run_dir)
    return end is not None and not end["stopped"] and end["codes_done"] == end["codes_total"]


def cost_so_far(paths: Paths, prices: Any, apart_from: Path | None = None) -> float:
    """What the readings of the sample have cost, from every call in their ledgers (USD)."""
    from commatlas.population import ledger_cost

    folders = [p.parent for p in sorted(sample_runs(paths).glob(f"*/{tagging.LEDGER}"))]
    return sum(ledger_cost(d, prices) for d in folders if d != apart_from)


def read_slice(
    codebook: Any,
    units: Sequence[tuple[str, str]],
    run_dir: Path,
    settings: tagging.Settings,
    prices: Any,
    *,
    kind: str,
    limit: float,
) -> tagging.Execution:
    ids = [w for w, _ in units]
    manifest = tagging.manifest_for(
        codebook, settings, tagging.selection_record(kind, ids), label(codebook)
    )
    try:
        return tagging.execute_batches(
            codebook,
            units,
            run_dir,
            manifest,
            budget=reliacode.Budget(cost_limit=limit),
            prices=prices,
            settings=settings,
            backend_factory=make_backend,
            echo=lambda line: print(line, flush=True),
        )
    except tagging.TaggingError as exc:
        raise ReportingError(str(exc)) from exc


def cmd_read(args: argparse.Namespace, paths: Paths) -> int:
    """Both set-ups read the sample, in one go; the same command resumes."""
    codebook, _ = _study_codebook()
    freeze = read_freeze(paths)
    why = in_the_way(paths, freeze, codebook)
    if why and not args.dry_run:
        raise ReportingError("nothing is sent: " + "; ".join(why))
    ids, waiting = sample_ids(paths)
    units = read_texts(paths, Path(args.works), ids)
    parts = slices(units)
    prices = tagging.load_prices(Path(freeze["prices"]["file"]))
    lengths = [len(text) for _, text in units]
    print(
        f"{len(units):,} works of the sample in {len(parts)} slices for each set-up; characters: "
        f"{round(statistics.median(lengths)):,} in the middle work, {max(lengths):,} in the "
        f"longest, {sum(lengths):,} in all"
    )
    if args.dry_run:
        return _dry_run(paths, Path(args.works), freeze, prices, parts, why, waiting)
    for role in ROLES:
        for number, part in enumerate(parts, start=1):
            run_dir = run_dir_of(paths, role, number)
            settings = settings_of(freeze, role, run_dir.name)
            if not load_named_secret(settings.api_key_env or ""):
                raise ReportingError(f"{settings.api_key_env} is not in the secrets file")
            spent = cost_so_far(paths, prices, apart_from=run_dir)
            limit = round(LIMIT_USD - spent, 4)
            if limit <= 0:
                raise ReportingError(f"${spent:.2f} of ${LIMIT_USD:.2f} is spent: nothing is sent")
            kind = f"reporting sample, slice {number} of {len(parts)}"
            print(f"{role} ({settings.model}), slice {number} of {len(parts)}: {len(part)} works")
            done = read_slice(codebook, part, run_dir, settings, prices, kind=kind, limit=limit)
            total = cost_so_far(paths, prices)
            print(f"  missing codes: {done.outcome.missing}; both set-ups so far: ${total:.4f}")
            if done.outcome.stopped or not finished(run_dir):
                print(
                    f"stopped ({done.outcome.stopped}: {done.outcome.detail}): the same command "
                    "goes on from here"
                )
                return EXIT_BUDGET
    print("both set-ups have read the sample")
    return 0


def _dry_run(
    paths: Paths,
    works_table: Path,
    freeze: Mapping[str, Any],
    prices: Any,
    parts: Sequence[Sequence[tuple[str, str]]],
    why: Sequence[str],
    waiting: int,
) -> int:
    pilot = {w: len(text) for w, text in read_texts(paths, works_table, _pilot_ids(paths))}
    sizes = [[len(text) for _, text in part] for part in parts]
    n = sum(map(len, sizes))
    total = 0.0
    for role in ROLES:
        settings = settings_of(freeze, role, "x")
        rates = pilot_rates(runs_dir(paths) / freeze[role]["pilot"]["run_id"], pilot)
        price = expected_price(sizes, rates, prices.price(settings.model))
        every = price["works"] * (n + waiting) / n + price["warm_ups"]
        total += every
        print(
            f"  {role}, {settings.model}: ${price['all']:.2f} expected for these works "
            f"(warm-ups ${price['warm_ups']:.2f}); ${every:.2f} for {n + waiting:,}; kept back "
            f"before a slice is sent: at most ${price['kept_back_at_most']:.2f}, for the last "
            f"${price['kept_back_for_the_last_slice']:.2f}"
        )
    print(f"  both together: ${total:.2f} expected, at most ${LIMIT_USD:.2f}")
    for reason in why:
        print(f"  in the way: {reason}")
    print("dry run: nothing was sent")
    return 0


# -- what was read --------------------------------------------------------------------------------


def sample_codes(paths: Paths, role: str) -> dict[str, dict[str, str | None]]:
    """A set-up's codes for the whole sample: {id: {variable: code or None}}. It refuses a reading
    that is not finished, or that is not of exactly these works."""
    ids, waiting = sample_ids(paths)
    out: dict[str, dict[str, str | None]] = {}
    for run_dir in sorted(sample_runs(paths).glob(f"sample-v1-{role}-s*")):
        if not finished(run_dir):
            raise ReportingError(f"{run_dir.name} is not finished")
        out |= model.run_codes(run_dir)
    if waiting or set(out) != set(ids):
        raise ReportingError(f"the {role}'s reading does not hold exactly the works of the sample")
    return out


def add_commands(sub: Any) -> None:
    p = sub.add_parser("read", help="both set-ups read the sample, after the gold sheets' locks")
    p.add_argument("--works", required=True, help="the works table of version 1.2.0 (Parquet)")
    p.add_argument("--dry-run", action="store_true", help="sizes and prices; send nothing")
    p.set_defaults(func=cmd_read)
