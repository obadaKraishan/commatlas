"""The population run: the tagging population in slices, by Message Batches, under the frozen
set-up (docs/validation-plan.md, section 4, step 5), with a stop rule after every slice.

**The slices.** The population's ids, sorted, in slices of 10,000 works (``tagging.slice_ids``;
19 slices for 189,516 works). Each slice is its own run (``RUN_ID``), with its own manifest,
state file and ledger, run by ``commatlas tag --works population --slice K`` with
``--same-as`` the gold run and ``--freeze`` the freeze file, so no fixed setting can differ.
Slices run one after another, never two at once.

**The plan** (``plan_slice``): each slice's works, the gold works inside it, its longest text,
its warm-up text (``warm_up_factor`` times the longest, in characters), the warm-up's prompt
predicted from the earlier warm-ups (``warm_up_fit``), its requests' bytes and batches, and its
cost limit: the reserve reliacode keeps back before the first round. Before that round the only
call in the ledger is the warm-up, so every request is taken as large as the warm-up's prompt
and answer, with all of its input written to the 1-hour cache, at the batch price. The answer's
length is not known before the call, so the limit takes it at ``max_tokens``
(``worst_case``). The limit is a ceiling on the reserve, not the spend.

**The stop rule** (``progress``), checked before each slice starts:
- the projection: the spend so far (warm-ups included), plus the works left times the mean cost
  per work of the slices done; it must not pass the cap ($100, the maintainer, 2026-11-25);
- a slice where fewer than 80% of the batch requests read the cache is reported before the next
  slice starts;
- the cap guard: the spend so far plus the next slice's cost limit must stay within the cap, so
  that even the next slice's worst case cannot pass it;
- a slice that has not finished is resumed (the same command), never started again.

**The table** (``table_rows``): one row per work, every variable, the merged flag, the run, the
slice, the model and the provenance; a work with a missing code keeps its row, with the reason.

**The repeatability check** (``repeatability``): the gold works, tagged again in the slices,
against the gold run, per tag. Reported only; it gates nothing.

Everything returned is counts, except the table, which holds ids and codes and stays in
``data/interim/`` (gitignored).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import reliacode

from commatlas import release, score, tagging

#: The cap on the whole population run, warm-ups included (the maintainer, 2026-11-25).
CAP = 100.0
#: A slice whose batch requests read the cache less often than this is reported.
HIT_FLOOR = 0.80
RUN_ID = "population-v1-claude-haiku-5-5-s{:02d}"
#: The warm-up's predicted prompt is raised by this much in the cost limit.
PROMPT_MARGIN = 1.02
#: The warm-ups a slice can need: before the first asks, the second asks and the resubmission.
WARM_UPS = 3
#: Exit codes of ``commatlas population check``.
GO_ON, STOP_PROJECTION, REPORT_CACHE, STOP_CAP, RESUME = 0, 10, 11, 12, 13
TABLE = "population_v1_tags.parquet"


def run_id(number: int) -> str:
    return RUN_ID.format(number)


# -- the plan -------------------------------------------------------------------------------------


def warm_up_points(records: Iterable[Mapping[str, Any]]) -> list[tuple[int, int]]:
    """(text characters, prompt tokens) of every warm-up in score records (``commatlas score
    --json``): the invented text's measured size."""
    points = []
    for record in records:
        for run in record.get("runs", {}).values():
            for w in run.get("record", {}).get("warm_ups") or []:
                if w.get("prompt_tokens") is not None:
                    points.append((int(w["text_characters"]), int(w["prompt_tokens"])))
    return points


def warm_up_fit(points: Sequence[tuple[int, int]]) -> tuple[float, float]:
    """The least-squares line through the warm-ups' (characters, prompt tokens): (intercept,
    tokens a character). The intercept holds the shared system prompt."""
    xs = [x for x, _ in points]
    if len(set(xs)) < 2:
        raise ValueError("the fit needs warm-ups of at least two lengths")
    n = len(points)
    mx, my = sum(xs) / n, sum(y for _, y in points) / n
    slope = sum((x - mx) * (y - my) for x, y in points) / sum((x - mx) ** 2 for x in xs)
    return my - slope * mx, slope


def request_cost(
    prompt: int, completion: int, price: Any, *, cache: str | None = "1h", batch: bool = True
) -> float:
    """One request's cost with all of its input written to the cache (or, without caching,
    priced as plain input) and none read: reliacode's worst case (``Ledger._worst_case``)."""
    if price.long_prompt_above is not None and prompt > price.long_prompt_above:
        price = price.long_prompt_price
    input_price = {
        None: price.input_per_million,
        "5m": price.cache_write_5m_per_million,
        "1h": price.cache_write_1h_per_million,
    }[cache]
    cost = (prompt * input_price + completion * price.output_per_million) / 1_000_000
    if batch and price.batch_discount is not None:
        cost *= 1 - price.batch_discount
    return cost


def worst_case(
    requests: int,
    prompt: int,
    completion: int,
    price: Any,
    *,
    cache: str | None = "1h",
    warm_ups: int = WARM_UPS,
) -> float:
    """A slice's cost limit: its requests at reliacode's worst case, plus its warm-ups (each a
    synchronous call of the same size), rounded up to the cent."""
    total = requests * request_cost(prompt, completion, price, cache=cache)
    total += warm_ups * request_cost(prompt, completion, price, cache=cache, batch=False)
    return math.ceil(round(total * 100, 6)) / 100


def plan_slice(
    number: int,
    texts: Sequence[str],
    gold_inside: int,
    sizes: Sequence[int],
    *,
    fit: tuple[float, float],
    factor: float,
    max_tokens: int,
    price: Any,
    cache: str | None = "1h",
) -> dict[str, Any]:
    """One slice's plan: counts, the warm-up and the cost limit. No text."""
    longest = max(len(t) for t in texts)
    longest_bytes = max(len(t.encode("utf-8")) for t in texts)
    warm = tagging.warm_up_text(math.ceil(factor * longest), longest_bytes)
    predicted = fit[0] + fit[1] * len(warm)
    bound = math.ceil(predicted * PROMPT_MARGIN)
    return {
        "slice": number,
        "run_id": run_id(number),
        "works": len(texts),
        "gold_works_inside": gold_inside,
        "longest_unit_characters": longest,
        "warm_up_characters": len(warm),
        "warm_up_prompt_tokens_predicted": round(predicted),
        "prompt_tokens_in_the_limit": bound,
        "completion_tokens_in_the_limit": max_tokens,
        "request_bytes": sum(sizes),
        "largest_request_bytes": max(sizes),
        "batches_for_ask_1": tagging.batches_needed(sizes),
        "cost_limit": worst_case(len(texts), bound, max_tokens, price, cache=cache),
        "call_limit": 3 * len(texts) + 10,
    }


# -- the stop rule --------------------------------------------------------------------------------


def _events(run_dir: Path) -> list[dict[str, Any]]:
    import json

    path = run_dir / tagging.INVOCATIONS
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def ledger_cost(run_dir: Path, prices: Any) -> float:
    """What a run's ledger has spent, warm-ups included, priced with the table (0 without a
    ledger). Read only."""
    path = Path(run_dir) / tagging.LEDGER
    if not path.exists():
        return 0.0
    total = reliacode.summarize(reliacode.read_ledger(path), prices).total
    return float(total.cost or 0.0)


def _seconds(start: str, end: str) -> float:
    def at(text: str) -> datetime:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))

    return (at(end) - at(start)).total_seconds()


def slice_record(run_dir: Path, prices: Any) -> dict[str, Any]:
    """A slice's counts after it ran: whether it finished, its works and cost, its cost per
    work, how often its batch requests read the cache, its second asks, failures, missing codes,
    time, and how far its largest prompt and answer went past its warm-up's. No id, no text."""
    run_dir = Path(run_dir)
    events = _events(run_dir)
    ends = [e for e in events if e.get("event") == "end"]
    last = ends[-1] if ends else None
    complete = bool(
        last and last.get("stopped") is None and last.get("codes_done") == last.get("codes_total")
    )
    cost = ledger_cost(run_dir, prices)
    out: dict[str, Any] = {"run_id": run_dir.name, "complete": complete, "cost": cost}
    if not complete:
        out["stopped"] = last.get("stopped") if last else "no end line"
        out["detail"] = last.get("detail") if last else None
        return out
    r = score.run_record(run_dir)
    coding = r["coding_calls"]
    counted = coding["calls"] - coding["failed"]
    read = coding["read_the_cache"] + coding["read_and_wrote"]
    starts = [e for e in events if e.get("event") == "start"]
    out.update(
        {
            "works": r["works"],
            "codes": r["codes"],
            "missing_codes": r["missing"],
            "cost_per_work": cost / r["works"] if r["works"] else None,
            "batch_requests": coding["calls"],
            "batch_requests_failed": coding["failed"],
            "hit_rate": read / counted if counted else None,
            "read_the_cache": coding["read_the_cache"],
            "wrote_the_cache": coding["wrote_the_cache"],
            "read_and_wrote": coding["read_and_wrote"],
            "neither": coding["neither"],
            "tokens": coding["tokens"],
            "warm_ups": r["warm_up_calls"]["calls"],
            "warm_up_cost": r["warm_up_calls"]["cost"],
            "warm_up_prompt_tokens": r["warm_up_calls"]["largest_prompt"],
            "warm_up_completion_tokens": r["warm_up_calls"]["largest_completion"],
            "largest_prompt": coding["largest_prompt"],
            "largest_completion": coding["largest_completion"],
            "largest_prompt_past_the_warm_up": r["largest_prompt_past_the_warm_up"],
            "largest_completion_past_the_warm_up": r["largest_completion_past_the_warm_up"],
            "second_asks": r["second_asks"],
            "ask_problems": r["ask_problems"],
            "failed_requests": last.get("failed") or {},
            "resubmissions": r["resubmissions"],
            "cut_off_by_the_limit": r["cut_off_by_the_limit"],
            "refused": r["refused"],
            "batches": [
                {
                    k: b[k]
                    for k in ("phase", "ask", "requests", "seconds_from_creation_to_end", "cost")
                }
                for b in r["batches"]
            ],
            "started_utc": starts[0]["at_utc"] if starts else None,
            "ended_utc": last["at_utc"],
            "seconds": _seconds(starts[0]["at_utc"], last["at_utc"]) if starts else None,
        }
    )
    return out


def progress(
    plan: Mapping[str, Any],
    records: Mapping[int, Mapping[str, Any]],
    *,
    next_slice: int | None = None,
    reported: Iterable[int] = (),
    cap: float = CAP,
    floor: float = HIT_FLOOR,
    other_spend: float = 0.0,
) -> dict[str, Any]:
    """The stop rule over the slices run so far (``records``, by slice number): the spend, the
    projection and the decision, with its exit code. ``reported`` names slices whose low cache
    rate the maintainer has already been told of. ``other_spend`` is any spend outside the
    slices (a diagnostic call), counted against the cap."""
    population = int(plan["population_works"])
    limits = {s["slice"]: s["cost_limit"] for s in plan["slices"]}
    done = {k: r for k, r in records.items() if r.get("complete")}
    spent = other_spend + sum(r["cost"] for r in records.values())
    works_done = sum(r["works"] for r in done.values())
    cost_done = sum(r["cost"] for r in done.values())
    mean = cost_done / works_done if works_done else None
    left = population - works_done
    projection = spent + left * mean if mean is not None else None
    out: dict[str, Any] = {
        "cap": cap,
        "slices_done": sorted(done),
        "works_done": works_done,
        "works_left": left,
        "spent": spent,
        "mean_cost_per_work": mean,
        "projection": projection,
    }
    unfinished = sorted(k for k, r in records.items() if not r.get("complete"))
    if unfinished:
        k = unfinished[0]
        return {**out, "decision": f"slice {k} has not finished: resume it", "code": RESUME}
    if projection is not None and projection > cap:
        return {
            **out,
            "decision": f"stop: the projection ${projection:.2f} passes the cap ${cap:.2f}",
            "code": STOP_PROJECTION,
        }
    if done:
        latest = max(done)
        rate = done[latest].get("hit_rate")
        if rate is not None and rate < floor and latest not in set(reported):
            return {
                **out,
                "decision": (
                    f"report: slice {latest} read the cache on {rate:.1%} of its batch requests, "
                    f"under {floor:.0%}"
                ),
                "code": REPORT_CACHE,
            }
    if next_slice is not None:
        limit = limits[next_slice]
        out["next_slice"] = next_slice
        out["next_cost_limit"] = limit
        if spent + limit > cap:
            return {
                **out,
                "decision": (
                    f"stop: the spend so far ${spent:.2f} plus slice {next_slice}'s cost limit "
                    f"${limit:.2f} could pass the cap ${cap:.2f}"
                ),
                "code": STOP_CAP,
            }
    return {**out, "decision": "go on", "code": GO_ON}


def slice_line(number: int, r: Mapping[str, Any]) -> str:
    """One line for a slice: counts and money only."""
    if not r.get("complete"):
        return f"slice {number}: not finished ({r.get('stopped')}: {r.get('detail')})"
    minutes = (r["seconds"] or 0) / 60
    return (
        f"slice {number}: {r['works']} works, ${r['cost']:.4f} (${r['cost_per_work']:.7f} a work); "
        f"the cache read by {r['hit_rate']:.1%} of {r['batch_requests']} batch requests; "
        f"{r['second_asks']} second asks; failed requests {r['failed_requests'] or 0}; "
        f"{r['missing_codes']} missing codes; {minutes:.0f} min"
    )


# -- the table ------------------------------------------------------------------------------------


def table_rows(
    run_dir: Path, number: int, names: Sequence[str], manifest: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """A slice's works as rows of the table: one per work, its codes, the merged flag, its run,
    slice, model and provenance, and the variables without a code with their reasons."""
    by_work: dict[str, dict[str, Any]] = {}
    columns = [
        "id",
        "variable",
        "code",
        "missing_reason",
        "model_requested",
        "model_returned",
        "model_license",
        "provenance",
        "prompt_hash",
        "codebook_hash",
        "answered_utc",
    ]
    for path in tagging.part_paths(Path(run_dir)):
        for r in pq.read_table(path, columns=columns).to_pylist():
            row = by_work.setdefault(
                r["id"],
                {
                    "id": r["id"],
                    "slice": number,
                    "run_id": manifest["run_id"],
                    "model": r["model_requested"],
                    "model_returned": r["model_returned"],
                    "model_license": r["model_license"],
                    "provenance": r["provenance"],
                    "codebook_hash": r["codebook_hash"],
                    "prompt_hash": r["prompt_hash"],
                    "answered_utc": r["answered_utc"],
                    "_reasons": {},
                },
            )
            row[r["variable"]] = r["code"]
            if r["code"] is None:
                row["_reasons"][r["variable"]] = r["missing_reason"] or "no reason recorded"
    out = []
    for row in by_work.values():
        codes = {(row["id"], v): row.get(v) for v in release.MERGED_FROM}
        row[release.MERGED] = release.merged_codes(codes)[(row["id"], release.MERGED)]
        reasons = row.pop("_reasons")
        for v in names:
            row.setdefault(v, None)
        row["missing_variables"] = [v for v in names if row[v] is None]
        row["missing_reason"] = "; ".join(sorted(set(reasons.values()))) or None
        out.append(row)
    return out


def table_schema(names: Sequence[str]) -> pa.Schema:
    fields = [
        ("id", pa.string()),
        ("slice", pa.int16()),
        ("run_id", pa.string()),
        ("model", pa.string()),
        ("model_returned", pa.string()),
        ("model_license", pa.string()),
        ("provenance", pa.string()),
        ("codebook_hash", pa.string()),
        ("prompt_hash", pa.string()),
        ("answered_utc", pa.string()),
        *[(v, pa.string()) for v in names],
        (release.MERGED, pa.string()),
        ("missing_variables", pa.list_(pa.string())),
        ("missing_reason", pa.string()),
    ]
    return pa.schema(fields)


def table_summary(rows: Sequence[Mapping[str, Any]], names: Sequence[str]) -> dict[str, Any]:
    """Counts of the table: works, works with a missing code, missing codes by variable and by
    kind of reason, and every variable's codes. No id."""
    missing = Counter(v for r in rows for v in r["missing_variables"])
    kinds: Counter[str] = Counter()
    for r in rows:
        if r["missing_reason"]:
            for part in r["missing_reason"].split("; "):
                for kind in score.reason_kinds(part):
                    kinds[kind] += 1
    codes = {
        v: dict(Counter(r[v] for r in rows if r[v] is not None).most_common())
        for v in [*names, release.MERGED]
    }
    return {
        "works": len(rows),
        "works_with_a_missing_code": sum(1 for r in rows if r["missing_variables"]),
        "missing_codes_by_variable": dict(sorted(missing.items())),
        "works_missing_by_kind_of_reason": dict(sorted(kinds.items())),
        "provenance": dict(Counter(r["provenance"] for r in rows)),
        "models": dict(Counter(r["model_returned"] for r in rows)),
        "slices": dict(sorted(Counter(r["slice"] for r in rows).items())),
        "codes": codes,
    }


# -- the repeatability check ----------------------------------------------------------------------


def repeatability(
    codebook: Any,
    gold_run: score.Codes,
    population: score.Codes,
    ids: Iterable[str],
    *,
    seed: int = score.SEED,
    resamples: int = score.RESAMPLES,
) -> dict[str, Any]:
    """The gold works, tagged again in the population run, against the gold run: per tag the
    works compared, the percent agreement, alpha and kappa with their intervals, and each run's
    works marked present; also the merged flag. Reported only, so no verdict."""
    wanted = set(ids)
    a = {k: v for k, v in gold_run.items() if k[0] in wanted}
    b = {k: v for k, v in population.items() if k[0] in wanted}
    rows = score.between_runs(codebook, a, b, seed=seed, resamples=resamples)
    works = {w for w, _ in a} & {w for w, _ in b}
    from commatlas.agreement import indicator_codebook

    (merged,) = score._figures(
        indicator_codebook("commatlas_merged_flags", [release.MERGED]),
        release.merged_codes(a),
        release.merged_codes(b),
        [release.MERGED],
        works,
        ("first", "second"),
        seed=seed,
        resamples=resamples,
        flags={release.MERGED},
    )
    keep = (
        "tag",
        "works",
        "percent",
        "alpha",
        "alpha_low",
        "alpha_high",
        "kappa",
        "kappa_low",
        "kappa_high",
        "missing",
        "present_by_side",
    )
    return {
        "works_asked": len(wanted),
        "works_in_the_gold_run": len({w for w, _ in a}),
        "works_in_the_population_run": len({w for w, _ in b}),
        "works_compared": len(works),
        "seed": seed,
        "resamples": resamples,
        "note": (
            "The same model's codes twice under the frozen set-up: the gold run's and the "
            "population run's, on the gold works. Reported only; it gates nothing. A flag or "
            "topic marked present on fewer than 5 works by either run gets no alpha."
        ),
        "tags": [{k: r.get(k) for k in keep} for r in [*rows, merged]],
    }
