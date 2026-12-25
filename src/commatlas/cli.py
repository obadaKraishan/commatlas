"""Command line: ``commatlas usage | count | harvest | check | estimate | normalize |
sample-language | journals ...``.

Exit codes: 0 success, 1 an error, 2 bad input or a list that fails validation, 3 a budget stop,
4 an estimate over a limit set with --limit-works or --limit-gzip-gb.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import shlex
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from commatlas import __version__
from commatlas.client import HTTPStatusError, OpenAlexClient, OpenAlexError, StopHarvest
from commatlas.config import MissingKeyError, Paths, load_api_key
from commatlas.discover import (
    apply_verification,
    candidates_from_csv,
    merge_proposals,
    propose_journals,
    verify_journal,
)
from commatlas.estimate import (
    DEFAULT_BYTES_PER_WORK,
    DEFAULT_GZIP_RATIO,
    DEFAULT_SECONDS_PER_PAGE_HIGH,
    count,
    estimate_backfill,
    seconds_per_page_from_log,
)
from commatlas.exclusions import ExclusionsError
from commatlas.harvest import (
    DEFAULT_PER_PAGE,
    MAX_PER_PAGE,
    RawDirUnavailable,
    add_params,
    check_manifest,
    ensure_raw_dir,
    harvest_journal,
    is_complete,
    journal_dir,
    journal_query,
    latest_manifest,
    stop_kind,
    works_query,
)
from commatlas.journals import (
    ORIGINS,
    JournalListError,
    check_journals,
    find_journal,
    load_journals,
    normalize_issn,
    write_journals,
)
from commatlas.usage import DEFAULT_DAILY_CAP_USD, UsageLog, credits_to_usd, utc_now

EXIT_ERROR, EXIT_INPUT, EXIT_BUDGET, EXIT_LIMIT = 1, 2, 3, 4


def _run_id(command: str) -> str:
    return f"{utc_now():%Y%m%dT%H%M%SZ}-{command}"


def _client(args: argparse.Namespace, paths: Paths, command: str) -> OpenAlexClient:
    return OpenAlexClient(
        load_api_key(), UsageLog(paths.usage_log), run_id=_run_id(command), cap_usd=args.cap
    )


def _dates(args: argparse.Namespace) -> dict[str, object]:
    if getattr(args, "year", None) is not None:
        return {"year": args.year}
    return {"from_date": args.from_date, "to_date": args.to_date}


# -- commands --------------------------------------------------------------------------------


def cmd_usage(args: argparse.Namespace, paths: Paths) -> int:
    day = args.day or f"{utc_now():%Y-%m-%d}"
    log = UsageLog(paths.usage_log)
    rows = [r for r in log.rows() if r.get("date_utc") == day]
    credits = log.credits_on(day)
    print(
        f"{day} (UTC): {len(rows)} logged responses, {credits} credits = "
        f"${credits_to_usd(credits):.4f}"
    )
    print(
        f"cap: ${args.cap:.2f}; left under the cap: "
        f"${max(0.0, args.cap - credits_to_usd(credits)):.4f}"
    )
    last = next((r for r in reversed(rows) if r.get("remaining")), None)
    if last:
        print(
            f"last server report: limit {last['daily_limit']}, "
            f"remaining {last['remaining']} credits"
        )
    return 0


def cmd_count(args: argparse.Namespace, paths: Paths) -> int:
    issns = [normalize_issn(i) for i in args.issn]
    url = works_query(issns, **_dates(args)).url
    if args.corpus:
        url = add_params(url, corpus=args.corpus)
    n = count(_client(args, paths, "count"), url, purpose=f"count corpus={args.corpus or 'core'}")
    print(f"{n} works ({url})")
    return 0


def resume_command(args: argparse.Namespace) -> str:
    """The command that repeats this harvest, with the dates pinned (so a resume tomorrow asks
    for the same works and skips the journals that are complete)."""
    parts = ["uv", "run", "commatlas"]
    if args.data_dir:
        parts += ["--data-dir", str(args.data_dir)]
    if args.cap != DEFAULT_DAILY_CAP_USD:
        parts += ["--cap", f"{args.cap:g}"]
    parts.append("harvest")
    if args.all:
        parts.append("--all")
    else:
        for issn in args.issn or []:
            parts += ["--issn", issn]
        for sid in args.source_id or []:
            parts += ["--source-id", sid]
    if args.allow_pending:
        parts.append("--allow-pending")
    if args.year is not None:
        parts += ["--year", str(args.year)]
    else:
        parts += ["--from-date", args.from_date, "--to-date", args.to_date]
    if args.per_page != DEFAULT_PER_PAGE:
        parts += ["--per-page", str(args.per_page)]
    if args.max_pages is not None:
        parts += ["--max-pages", str(args.max_pages)]
    return " ".join(shlex.quote(part) for part in parts)


def _report_stop(
    args: argparse.Namespace,
    client: OpenAlexClient,
    *,
    kind: str,
    reason: str,
    done: int,
    total: int,
) -> int:
    """Print why the harvest stopped and, for a budget stop, when and how to resume."""
    now = utc_now()
    spent = credits_to_usd(client.credits_today())
    print(f"STOPPED: {reason}")
    print(f"  {done} of {total} journals are complete; {total - done} are left.")
    if kind != "budget":
        print("  This is not a budget stop, so waiting will not help: check the query.")
        return EXIT_BUDGET
    reset = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), timezone.utc)
    hours, minutes = divmod(int((reset - now).total_seconds()) // 60, 60)
    print(f"  Spent today (UTC {now:%Y-%m-%d}): ${spent:.4f} of the ${args.cap:.2f} cap.")
    print(
        f"  OpenAlex resets the daily budget at midnight UTC: {reset:%Y-%m-%d %H:%M} UTC "
        f"({reset.astimezone():%Y-%m-%d %H:%M %Z} local time), in {hours} h {minutes:02d} min."
    )
    print("  Resume after that with:")
    print(f"    {resume_command(args)}")
    print("  Complete journals are skipped; an unfinished one is harvested again into a new file.")
    return EXIT_BUDGET


def cmd_harvest(args: argparse.Namespace, paths: Paths) -> int:
    journals = load_journals(paths.journals)
    if args.all:
        targets = [j for j in journals if j.include == "yes"]
    else:
        targets = []
        wanted = [("ISSN", i, find_journal(journals, i)) for i in args.issn or []]
        by_source = {j.openalex_source_id: j for j in journals if j.openalex_source_id}
        wanted += [("source", i, by_source.get(i)) for i in args.source_id or []]
        for kind, value, journal in wanted:
            if journal is None:
                print(f"error: {kind} {value} is not in {paths.journals}", file=sys.stderr)
                return EXIT_INPUT
            if journal.include != "yes" and not args.allow_pending:
                print(
                    f"error: {journal.name} is include={journal.include}; only include=yes "
                    "journals are harvested (or pass --allow-pending)",
                    file=sys.stderr,
                )
                return EXIT_INPUT
            targets.append(journal)
    dates = _dates(args)
    client = _client(args, paths, "harvest")
    before = harvested = works = pages = credits = 0
    for index, journal in enumerate(targets, 1):
        tag = f"[{index}/{len(targets)}] {journal.name} [{journal.key}]"
        out_dir = journal_dir(paths.raw, journal.key)
        previous = None
        if not args.redo:
            previous = latest_manifest(out_dir, journal_query(journal, **dates).url)
        if previous is not None and is_complete(previous, out_dir):
            before += 1
            print(f"{tag}: complete in {previous['run_id']} ({previous['works']} works), skipped")
            continue
        try:
            result = harvest_journal(
                client,
                journal,
                raw_dir=paths.raw,
                run_id=client.run_id,
                per_page=args.per_page,
                max_pages=args.max_pages,
                **dates,
            )
        except StopHarvest as exc:  # the budget was spent before this journal started
            return _report_stop(
                args,
                client,
                kind=stop_kind(exc),
                reason=str(exc),
                done=before + harvested,
                total=len(targets),
            )
        except OpenAlexError as exc:  # recorded in the journal's manifest
            print(f"error: {tag}: {exc}", file=sys.stderr)
            print(
                f"  {before + harvested} of {len(targets)} journals are complete.", file=sys.stderr
            )
            print(f"  After fixing the cause, resume with: {resume_command(args)}", file=sys.stderr)
            return EXIT_ERROR
        works, pages, credits = works + result.works, pages + result.pages, credits + result.credits
        state = "complete" if result.complete else f"STOPPED ({result.stop_reason})"
        print(
            f"{tag}: {result.works} works ({result.unique_ids} unique; meta.count "
            f"{result.meta_count}) in {result.pages} pages, {result.credits} credits = "
            f"${result.cost_usd:.4f}, {result.elapsed_s:.1f} s, "
            f"{result.bytes_gz / 1e6:.1f} MB gzip, {state}"
        )
        print(f"  -> {out_dir / result.jsonl}")
        if result.complete:
            harvested += 1
        elif result.stop_kind != "max_pages":
            return _report_stop(
                args,
                client,
                kind=result.stop_kind,
                reason=result.stop_reason,
                done=before + harvested,
                total=len(targets),
            )
    print(
        f"done: {before + harvested} of {len(targets)} journals complete ({harvested} harvested "
        f"now, {before} before); this run: {works} works, {pages} pages, {credits} credits = "
        f"${credits_to_usd(credits):.4f}"
    )
    return 0


def cmd_check(args: argparse.Namespace, paths: Paths) -> int:
    """Check the latest harvest, for the given dates, of every include=yes journal."""
    journals = [j for j in load_journals(paths.journals) if j.include == "yes"]
    ensure_raw_dir(paths.raw)
    dates = _dates(args)
    rows, failed = [], 0
    totals = {"works": 0, "bytes_gz": 0, "bytes_uncompressed": 0, "credits": 0}
    for journal in journals:
        out_dir = journal_dir(paths.raw, journal.key)
        manifest = latest_manifest(out_dir, journal_query(journal, **dates).url)
        problems = check_manifest(manifest, out_dir, deep=args.deep)
        failed += bool(problems)
        m = manifest or {}
        for key in totals:
            totals[key] += int(m.get(key) or 0)
        rows.append(
            {
                "issn_l": journal.issn_l,
                "name": journal.name,
                "origin": journal.origin,
                "sjr_quartile": journal.sjr_quartile,
                "run_id": m.get("run_id", ""),
                "complete": m.get("complete", ""),
                "works": m.get("works", ""),
                "meta_count": m.get("meta_count", ""),
                "unique_ids": m.get("unique_ids", ""),
                "pages": m.get("pages", ""),
                "credits": m.get("credits", ""),
                "bytes_gz": m.get("bytes_gz", ""),
                "bytes_uncompressed": m.get("bytes_uncompressed", ""),
                "problems": " | ".join(problems),
            }
        )
        if problems:
            print(f"FAIL {journal.name} [{journal.issn_l}]: {'; '.join(problems)}")
    print(
        f"{len(journals)} journals checked{' (deep)' if args.deep else ''}: "
        f"{len(journals) - failed} passed, {failed} failed. {totals['works']} works, "
        f"{totals['credits']} credits, {totals['bytes_gz'] / 1e9:.2f} GB gzip "
        f"({totals['bytes_uncompressed'] / 1e9:.2f} GB uncompressed)"
    )
    if args.report:
        with Path(args.report).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["issn_l"])
            writer.writeheader()
            writer.writerows(rows)
    return 0 if failed == 0 else EXIT_ERROR


def cmd_normalize(args: argparse.Namespace, paths: Paths) -> int:
    from commatlas.exclusions import load_exclusions
    from commatlas.language import load_changes
    from commatlas.normalize import NormalizeError, normalize, write_summary  # pyarrow

    out = Path(args.out) if args.out else paths.interim / "works.parquet"
    summary_path = Path(args.summary) if args.summary else out.with_name(f"{out.stem}_summary.json")
    dates = _dates(args)
    exclusions = load_exclusions(paths.exclusions)
    changes_path = paths.data / "language_changes.csv"
    language_changes = load_changes(changes_path)
    try:
        summary = normalize(
            load_journals(paths.journals),
            paths.raw,
            out,
            dates=dates,
            exclusions=exclusions,
            language_changes=language_changes,
            allow_missing=args.allow_missing,
        )
    except NormalizeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    write_summary(
        summary,
        summary_path,
        table=str(out),
        dates=dates,
        written_utc=f"{utc_now():%Y-%m-%dT%H:%M:%SZ}",
    )
    d = summary.to_dict()
    with_abstract = sum(y["with_abstract"] for y in d["abstract_coverage_by_year"].values())
    print(
        f"{out}: {summary.rows} works from {summary.journals_read} journals "
        f"({summary.duplicates} repeated ids dropped; "
        f"{len(summary.journals_missing)} journals missing)"
    )
    print(
        f"  excluded: {summary.rows_excluded} works ({d['excluded_by_rule']}) by "
        f"{len(exclusions)} rows of {paths.exclusions.name}; the counts below leave them out"
    )
    print(f"  types: {d['by_type']}")
    print(f"  origins: {d['by_origin']}")
    print(f"  abstracts: {with_abstract} of {d['rows_in_dataset']}")
    print(
        f"  language check: {len(language_changes)} rows of {changes_path.name}; "
        f"{d['language_check_changes']}"
    )
    print(f"  gold-set population: {d['gold_population']}")
    print(f"  license group (by the primary location): {d['license_group']}")
    print(f"  summary -> {summary_path}")
    return 0


def cmd_quality(args: argparse.Namespace, paths: Paths) -> int:
    """Review lists for the maintainer and the rule-based exclusions."""
    from commatlas.exclusions import load_exclusions, replace_rules, write_exclusions
    from commatlas.quality import (
        JMLE_RULES,
        QUALITY_COLUMNS,
        QualityError,
        communication_shares,
        excluded_ids,
        jmle_exclusions,
        journal_diagnostics,
        low_share_columns,
        low_share_rows,
        read_decisions,
        read_rows,
        share_bands,
        write_review,
    )
    from commatlas.sjr import read_sjr_csv

    table = Path(args.table) if args.table else paths.interim / "works.parquet"
    try:
        rows = read_rows(table)
    except (QualityError, FileNotFoundError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    journals = load_journals(paths.journals)
    jmle = jmle_exclusions(rows)
    merged = replace_rules(load_exclusions(paths.exclusions), jmle, JMLE_RULES)
    excluded = excluded_ids(rows, merged, journals)
    sjr_csv = Path(args.sjr_csv) if args.sjr_csv else None
    if sjr_csv is None:
        found = sorted(paths.external.glob("sjr_communication_*.csv"))
        sjr_csv = found[-1] if found else None
    coverage: dict[str, str] = {}
    sjr_by_rank: dict[str, Any] = {}
    if sjr_csv and sjr_csv.is_file():
        edition, sjr_journals, _ = read_sjr_csv(sjr_csv)
        editions = {j.sjr_edition for j in journals if j.sjr_edition}
        if editions and editions != {edition}:
            print(f"error: {sjr_csv.name} is the {edition} edition; the list uses {editions}")
            return EXIT_INPUT
        coverage = {str(j.rank): j.coverage for j in sjr_journals}
        sjr_by_rank = {str(j.rank): j for j in sjr_journals}
    else:
        print("note: no SJR export found, so the coverage checks are left blank")
    shares = communication_shares(rows, excluded)
    journal_of = {r["id"]: r["journal_key"] for r in rows}
    drawn: dict[str, Counter[str]] = {}
    for design in sorted((paths.data / "gold").glob("samples_*.csv")):
        version = design.stem.removeprefix("samples_")
        with design.open(newline="", encoding="utf-8") as handle:
            for d in csv.DictReader(handle):
                key = f"{d['sample']}_{version}"
                drawn.setdefault(key, Counter())[journal_of.get(d["id"], "")] += 1
    review = paths.results / "low_share_review.csv"
    decided = {
        r.get("issn_l", "")
        for r in (read_decisions(review) if review.is_file() else [])
        if (r.get("decision") or "").strip() or (r.get("note") or "").strip()
    }
    low, no_works = low_share_rows(
        journals,
        shares,
        top=args.top,
        below=args.below,
        sjr=sjr_by_rank,
        drawn=drawn,
        decided=decided,
    )
    diag = journal_diagnostics(rows, journals, coverage=coverage, excluded=excluded)
    rules = Counter(e.rule for e in merged)
    print(
        f"{table}: {len(rows)} works; exclusions {dict(sorted(rules.items()))} flag {len(excluded)}"
    )
    flags = Counter(f for d in diag for f in d["flags"].split(";") if f)
    print(f"review flags (for a look, not exclusions): {dict(flags.most_common())}")
    if low:
        shares_listed = sorted(
            float(r["communication_share"]) for r in low if r["communication_share"]
        )
        in_scope = sum(r["tag_scope"] == "yes" for r in low)
        print(
            f"review list: {len(low)} journals ({in_scope} in the tagging scope, "
            f"{len(low) - in_scope} out of it), shares "
            + (f"{shares_listed[0]:.3f} to {shares_listed[-1]:.3f}" if shares_listed else "none")
            + f"; {len(no_works)} in-scope journals have no works"
        )
    print(f"  {'share band':<12}{'journals':>9}{'works':>9}{'gold population':>17}")
    for band in share_bands(journals, shares):
        print(
            f"  {band['band']:<12}{band['journals']:>9}{band['works']:>9,}"
            f"{band['gold_population']:>17,}"
        )
    listed = {r["issn_l"] for r in low}
    for key, counts in drawn.items():
        print(
            f"  {key}: {sum(counts[i] for i in listed)} of {sum(counts.values())} works "
            "come from journals on the review list"
        )
    if args.write:
        write_exclusions(paths.exclusions, merged)
        kept_low = write_review(review, low, low_share_columns(sorted(drawn)))
        kept_q = write_review(paths.results / "quality_review.csv", diag, QUALITY_COLUMNS)
        print(
            f"wrote {paths.exclusions} ({len(merged)} rows), "
            f"{review} ({len(low)} rows, {kept_low} decisions "
            f"kept), {paths.results / 'quality_review.csv'} ({len(diag)} rows, {kept_q} kept)"
        )
    return 0


def cmd_score(args: argparse.Namespace, paths: Paths) -> int:
    """Score tagging runs against reference codes by the validation plan (``commatlas.score``):
    the gold standard's files, or, for development, the pilot's two sheets and their consensus.
    With several runs, each pair's cells where one matches the reference and the other does not,
    and their agreement with each other. Codes and counts only."""
    import itertools

    import reliacode

    from commatlas import score
    from commatlas.agreement import agreed_cells
    from commatlas.coding import CodingError, read_sheet

    try:
        codebook = _codebook(args)
        names = [v.name for v in codebook.variables]
        if args.reference:
            if not args.reference_topics:
                raise ValueError("--reference needs --reference-topics")
            reference = score.read_reference(Path(args.reference))
            topics = score.read_reference(Path(args.reference_topics))
            kind = "gold standard (the cells on which the two coders agree)"
        elif args.pilot_sheets:
            if not args.consensus:
                raise ValueError("--pilot-sheets needs --consensus")
            sheets = [read_sheet(Path(f)) for f in args.pilot_sheets]
            cells, topic_rows, _ = agreed_cells(
                sheets[0], sheets[1], codebook, resolved=score.resolved_codes(Path(args.consensus))
            )
            reference, topics = score.as_codes(cells), score.as_codes(topic_rows)
            kind = "development: the pilot's codes (agreed cells and the consensus)"
        else:
            raise ValueError("give --reference and --reference-topics, or --pilot-sheets")
        runs = {Path(r).name: Path(r) for r in args.runs}
        codes = {name: score.run_codes(path) for name, path in runs.items()}
        for flag, given in (
            ("--champion", args.champion),
            ("--challenger", args.challenger),
            ("--accept", args.accept),
        ):
            unknown = [Path(r).name for r in given or () if Path(r).name not in runs]
            if unknown:
                raise ValueError(f"{flag} names a run that is not scored: {unknown[0]}")
        if bool(args.champion) != bool(args.challenger):
            raise ValueError("give --champion and --challenger together, two runs each")
    except (reliacode.CodebookError, CodingError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    missing_ref = sum(1 for c in reference.values() if c is None)
    record: dict[str, Any] = {
        "reference": {
            "kind": kind,
            "works": len({w for w, _ in reference}),
            "cells_without_a_reference_code": missing_ref,
            "codebook": codebook.content_hash(),
        },
        "runs": {},
        "pairs": {},
    }
    breaking: dict[str, int] = {}
    for name, path in runs.items():
        scored = score.score(
            codebook, reference, topics, codes[name], seed=args.seed, resamples=args.resamples
        )
        missing, missing_works = score.run_missing(path)
        breaking[name] = score.breaking_works(codes[name], missing_works)
        record["runs"][name] = {
            "record": score.run_record(path),
            "score": scored,
            "rule_breaks": score.rule_breaks(codes[name]),
            "missing": missing,
            "works_breaking_a_rule": breaking[name],
            "matches": {v: score.matches(reference, codes[name], v) for v in names},
        }
    for a, b in itertools.combinations(runs, 2):
        record["pairs"][f"{a} | {b}"] = {
            "paired": score.paired(reference, codes[a], codes[b], names),
            "between_runs": score.between_runs(
                codebook, codes[a], codes[b], seed=args.seed, resamples=args.resamples
            ),
            "same_cells": score.same_cells(codebook, codes[a], codes[b]),
        }
    if args.accept:
        a, b = (Path(r).name for r in args.accept)
        record["acceptance"] = {
            "runs": [a, b],
            **score.acceptance_rule(reference, (codes[a], codes[b]), (breaking[a], breaking[b])),
        }
    if args.champion:
        champ = [Path(r).name for r in args.champion]
        chall = [Path(r).name for r in args.challenger]
        record["choice"] = {
            "champion": champ,
            "challenger": chall,
            **score.choice_rule(
                reference,
                (codes[champ[0]], codes[champ[1]]),
                (codes[chall[0]], codes[chall[1]]),
                (breaking[champ[0]], breaking[champ[1]]),
                (breaking[chall[0]], breaking[chall[1]]),
            ),
        }
    for line in score_lines(record):
        print(line)
    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {out} (codes and counts, no work id)")
    return 0


def score_lines(record: dict[str, Any]) -> list[str]:
    """The printed scores: figures and counts only."""

    def f(x: Any, spec: str = ".2f") -> str:
        return "n/a" if x is None else format(x, spec)

    ref = record["reference"]
    out = [f"reference: {ref['kind']}; {ref['works']} works"]
    for name, run in record["runs"].items():
        r, s = run["record"], run["score"]
        out.append(
            f"{name}: {s['works']} works scored; {r['codes']} codes, {r['missing']} missing, "
            f"{r['refused']} refused; {r['calls']} calls ({r['asked_again']} asked again, "
            f"{r['failed']} failed); tokens in {r['input_tokens']}, out {r['output_tokens']}"
        )
        for t in [*s["variables"], *s["topics"]]:
            interval = f"[{f(t['alpha_low'])}, {f(t['alpha_high'])}]" if t["alpha_low"] else ""
            out.append(
                f"  {t['tag']:<36}{t['works']:>4} {f(t['percent'], '.0f'):>4}%  alpha "
                f"{f(t['alpha']):>5} {interval:<14} {t['verdict']}"
            )
        b = run["rule_breaks"]
        out.append(f"  rule breaks: {b['works_with_a_break']} of {b['works']} works {b['by_rule']}")
        m = run["missing"]
        out.append(
            f"  works breaking a rule (final codes, or missing for a rule): "
            f"{run['works_breaking_a_rule']}; missing codes by kind {m['missing_codes_by_kind']}"
        )
        out.append(
            f"  second asks {r['second_asks']} by kind {r['ask_problems']}; cut off by the limit "
            f"{r['cut_off_by_the_limit']}; reasoning tokens {r['reasoning_tokens']}; served by "
            f"{r['served_by']}; cached prompt tokens {r['cached_prompt_tokens']}; "
            f"cost {f(r['cost'], '.4f')}"
        )
        if r.get("route") == "batches":
            w = r["warm_up_calls"]
            out.append(
                f"  warm-ups {w['calls']} (cost {f(w['cost'], '.6f')}); the largest completion "
                f"went {r['largest_completion_past_the_warm_up']} tokens past the warm-up's, the "
                f"largest prompt {r['largest_prompt_past_the_warm_up']}"
            )
            for b in r["batches"]:
                out.append(
                    f"  batch {b['batch']} ({b['phase']}, ask {b['ask']}): {b['requests']} "
                    f"requests, {b['seconds_from_creation_to_end']} s; read the cache "
                    f"{b['read_the_cache']}, wrote it {b['wrote_the_cache']}, both "
                    f"{b['read_and_wrote']}, neither {b['neither']}, failed {b['failed']}; cost "
                    f"{f(b['cost'], '.6f')} ({f(b['cost_per_call'], '.7f')} a request)"
                )
    for pair, p in record["pairs"].items():
        firsts = sum(v["first_only"] for v in p["paired"].values())
        seconds = sum(v["second_only"] for v in p["paired"].values())
        out.append(f"{pair}: cells only the first matches {firsts}, only the second {seconds}")
        for t in p["between_runs"]:
            if t["tag"] in ("primary_topic", "empirical", "primary_method"):
                agree = f(t["percent"], ".0f")
                out.append(f"  between runs {t['tag']:<16} {agree}%  alpha {f(t['alpha'])}")
    accept = record.get("acceptance")
    if accept:
        out.append(
            f"the rule for the native set-up: {accept['verdict']} ({accept['works']} works; "
            f"runs {', '.join(accept['runs'])})"
        )
        for v, c in accept["1_mean_matches_with_the_reference"].items():
            out.append(
                f"  1. {v}: matches {c['matches']}, mean {c['mean']} (at least {c['at_least']}); "
                f"holds {c['holds']}"
            )
        c = accept["2_works_breaking_a_rule"]
        out.append(
            f"  2. works breaking a rule: {c['works_breaking']} (at most {c['at_most']} a run); "
            f"holds {c['holds']}"
        )
        for v, c in accept["3_runs_agree_with_each_other"].items():
            out.append(
                f"  3. {v}: the runs agree on {c['same']} works (at least {c['at_least']}); "
                f"holds {c['holds']}"
            )
    choice = record.get("choice")
    if choice:
        out.append(f"the rule for the choice: {choice['verdict']} ({choice['works']} works)")
        for v, c in choice["1_agreement_with_the_reference"].items():
            out.append(
                f"  1. {v}: matches, champion {c['champion_matches']} (mean "
                f"{c['champion_mean']}), challenger {c['challenger_matches']} (mean "
                f"{c['challenger_mean']}); holds {c['holds']}"
            )
        c = choice["2_works_breaking_a_rule"]
        out.append(
            f"  2. works breaking a rule: champion {c['champion_works_breaking']}, challenger "
            f"{c['challenger_works_breaking']}; holds {c['holds']}"
        )
        for v, c in choice["3_runs_agree_with_each_other"].items():
            out.append(
                f"  3. {v}: the challenger's runs agree on {c['challenger_same']} works "
                f"({c['share']}); holds {c['holds']}"
            )
    return out


def _write_json(path: str | None, record: Mapping[str, Any]) -> None:
    if path:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {out} (codes and counts, no work id)")


def cmd_release_merged(args: argparse.Namespace, paths: Paths) -> int:
    """The merged flag (``commatlas.release``): its gold cells rebuilt from the two coders'
    sheets (ids and codes, data/interim/gold/, gitignored), scored once against a run's codes
    by the validation plan, and the decision by the rule fixed before the figure. Counts
    only."""
    import hashlib

    import reliacode

    from commatlas import release, score
    from commatlas.agreement import GOLD_COLUMNS, indicator_codebook
    from commatlas.coding import CodingError
    from commatlas.sample import write_rows

    version = _version(args, paths)
    files = [Path(args.coder_1), Path(args.coder_2)]
    run_dir = Path(args.run)
    default = f"gold_{version}_agreed_{release.MERGED}.csv"
    out = Path(args.out) if args.out else paths.interim / "gold" / default
    try:
        _, sheets, sample = _two_sheets(args, paths, files, version)
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        run = score.run_codes(run_dir)
        if out.exists() and not args.force:
            raise ValueError(f"{out} exists; pass --force to write it again")
    except (reliacode.CodebookError, CodingError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    rows, counts = release.merged_gold(sheets[0], sheets[1], _codebook(args))
    out.parent.mkdir(parents=True, exist_ok=True)
    write_rows(out, rows, GOLD_COLUMNS, overwrite=args.force)
    reliacode.read_codes(indicator_codebook("commatlas_merged_flags", [release.MERGED]), out)
    result = release.score_merged(
        score.as_codes(rows), run, seed=args.seed, resamples=args.resamples
    )
    record = {
        "merged": release.MERGED,
        "from": list(release.MERGED_FROM),
        "definition": release.MERGED_DEFINITION,
        "decided_on": release.DECIDED_ON,
        "rule": release.RULE,
        "gold": {
            "sample": sample,
            "design": f"samples_{version}.csv",
            "sheets_sha256": [hashlib.sha256(f.read_bytes()).hexdigest() for f in files],
            "file": out.name,
            **counts,
        },
        "run": {"run_id": manifest["run_id"], "model": manifest["model"]},
        **result,
    }
    s = result["score"]
    print(
        f"{release.MERGED}: {counts['works']} works coded by both coders; agreed cells "
        f"{counts['agreed']} ({counts['agreed_present']} present), differ {counts['differ']}"
    )
    interval = (
        f"[{s['alpha_low']:.2f}, {s['alpha_high']:.2f}]" if s["alpha_low"] is not None else ""
    )
    alpha = "n/a" if s["alpha"] is None else f"{s['alpha']:.2f}"
    print(
        f"  scored against {manifest['run_id']}: {s['works']} works, {s['percent']:.1f}% agree, "
        f"alpha {alpha} {interval}; present gold/model {s['present_by_side']}; {s['verdict']}"
    )
    print(f"  the decision by the rule: {result['decision']}")
    print(f"wrote {out} (ids and codes, gitignored)")
    _write_json(args.json, record)
    return 0


def cmd_release_tags(args: argparse.Namespace, paths: Paths) -> int:
    """The list of tags released, from the gold scoring and the merged flag's record, each
    with its figures, its verdict by the plan and the reason. Nothing is scored again."""
    from commatlas import release

    try:
        scores = json.loads(Path(args.scores).read_text(encoding="utf-8"))
        merged = json.loads(Path(args.merged).read_text(encoding="utf-8"))
        (run_name, run), *others = scores["runs"].items()
        if others:
            raise ValueError(f"{args.scores} scores more than one run")
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    rows = release.release_tags(run["score"], merged)
    record = {
        "decided_on": release.DECIDED_ON,
        "scores": Path(args.scores).name,
        "run": run_name,
        "merged": Path(args.merged).name,
        "rule_of_few_positives": (
            "a flag or topic marked present on fewer than 5 works by either side (the gold "
            "codes or the model's) is not validated (docs/validation-plan.md, section 2)"
        ),
        "released": [r["tag"] for r in rows if r["released"]],
        "dropped": [r["tag"] for r in rows if not r["released"] and r["kind"] != "diagnostic"],
        "tags": rows,
    }
    for r in rows:
        alpha = "n/a" if r["alpha"] is None else f"{r['alpha']:.2f}"
        mark = "released" if r["released"] else "not released"
        print(f"  {r['tag']:<36}{alpha:>6}  {r['verdict_by_the_plan']:<28} {mark}")
    print(f"released {len(record['released'])}, dropped {len(record['dropped'])}")
    _write_json(args.json, record)
    return 0


def _pack_inputs(paths: Paths, inputs_file: Path | None = None) -> Any:
    """The inputs of a pack: those a monthly build wrote beside it (VERSION-inputs.json), or
    the first version's."""
    from commatlas import pack

    if inputs_file is not None and inputs_file.exists():
        return pack.Inputs.from_json(json.loads(inputs_file.read_text(encoding="utf-8")))
    return pack.Inputs.default(paths)


def _release_root(args: argparse.Namespace, paths: Paths) -> Path:
    """Where the packs are: --pack-root (a monthly update's, on the data drive), or
    data/release."""
    root = getattr(args, "pack_root", None)
    return Path(root) if root else paths.data / "release"


def cmd_release_build(args: argparse.Namespace, paths: Paths) -> int:
    """The release pack in data/release/VERSION/ (gitignored): the tables as Parquet and
    gzipped CSV, the start-here files, fields.csv, codebook.csv, the rebuild scripts,
    LICENSES.md, the card and the manifest. No network call."""
    from commatlas import pack, pack_check

    manifest = pack.build(
        paths, version=args.version, with_gold=args.with_gold, xlsx_limit=args.xlsx_limit
    )
    for line in pack_check.summary_lines(manifest):
        print(line)
    x = manifest["xlsx"]
    held = "the whole table" if x["whole"] else f"a sample of {x['rows']:,} works"
    print(
        f"workbook: {x['file']} ({held}); the whole table's workbook was "
        f"{x['whole_bytes'] / 1e6:,.1f} MB"
    )
    for problem in manifest["excel"]["problems"]:
        print(f"Excel: {problem}")
    print(f"gold: {manifest['gold']}")
    print(f"next: commatlas release check --version {args.version}")
    return 0


def cmd_release_check(args: argparse.Namespace, paths: Paths) -> int:
    """Every rule the pack must pass (commatlas.pack_check); exit 1 on any failure."""
    from commatlas import pack_check

    root = _release_root(args, paths)
    pack_dir = Path(args.pack) if args.pack else root / args.version
    inputs_file = (
        Path(args.inputs) if args.inputs else pack_dir.parent / f"{pack_dir.name}-inputs.json"
    )
    failures, measured = pack_check.check(pack_dir, _pack_inputs(paths, inputs_file))
    print(
        f"{pack_dir.name}: {measured.get('works', 0):,} works, {measured.get('tagged', 0):,} "
        f"tagged, {measured.get('abstracts', 0):,} abstracts; start-here CSV "
        f"{measured.get('start_here', {}).get('rows', 0):,} rows, longest cell "
        f"{measured.get('start_here', {}).get('longest_cell', 0):,} characters"
    )
    for f in pack_check.short(failures):
        print(f"FAIL: {f}")
    print("the pack passes every check" if not failures else f"{len(failures)} failures")
    return 1 if failures else 0


def cmd_release_card(args: argparse.Namespace, paths: Paths) -> int:
    """A card-only change: the pack's README.md rendered again by the committed code (for
    example once the version's own DOI is in ``citation.py``), the manifest's entry for it
    updated, then the release check. No other file changes; no network call."""
    from commatlas import pack

    root = _release_root(args, paths)
    pack_dir = Path(args.pack) if args.pack else root / args.version
    try:
        out = pack.recard(pack_dir)
    except (pack.PackError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    same = out["before"] == out["after"]
    print(
        f"{pack_dir.name}: README.md {'unchanged' if same else 'rendered again'} "
        f"({out['before'][:12]} -> {out['after'][:12]}), by commit {out['commit'][:12]}"
    )
    return cmd_release_check(
        argparse.Namespace(version=args.version, pack=str(pack_dir), pack_root=None, inputs=None),
        paths,
    )


def cmd_release_kaggle(args: argparse.Namespace, paths: Paths) -> int:
    """The Kaggle copy, prepared only: data/release/VERSION-kaggle/ with the pack's files but
    the card (hard links; each gzipped CSV unpacked, as Kaggle shows it), dataset-metadata.json
    and the cover; then its checks. No call to Kaggle."""
    from commatlas import card, kaggle_meta

    root = _release_root(args, paths)
    pack_dir = root / args.version
    out = root / f"{args.version}-kaggle"
    if args.check_only:
        meta = json.loads((out / kaggle_meta.METADATA_NAME).read_text(encoding="utf-8"))
    else:
        meta = kaggle_meta.build(pack_dir, out)
    for line in kaggle_meta.summary(meta):
        print(line)
    manifest = json.loads((pack_dir / "manifest.json").read_text(encoding="utf-8"))
    failures = kaggle_meta.check(out, manifest, card.text_problems, pack_dir=pack_dir)
    for f in failures:
        print(f"FAIL: {f}")
    print(f"{out.name}: passes" if not failures else f"{len(failures)} failures")
    return 1 if failures else 0


def cmd_release_zenodo_description(args: argparse.Namespace, paths: Paths) -> int:
    """The description of the version's Zenodo record, rendered from its manifest (HTML, as
    Zenodo stores it); printed, or written to ``--out``. No network call."""
    from commatlas import zenodo_text

    root = _release_root(args, paths)
    path = root / args.version / "manifest.json"
    if not path.exists():
        print(f"error: no manifest at {path}", file=sys.stderr)
        return EXIT_INPUT
    text = zenodo_text.render(json.loads(path.read_text(encoding="utf-8")))
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"wrote {args.out} ({len(text):,} characters)")
    else:
        print(text)
    return 0


def cmd_release_rebuild_check(args: argparse.Namespace, paths: Paths) -> int:
    """The live check of rebuild_abstracts.py: at most --limit free single-record lookups
    through the cost-capped client (each logged in data/usage_log.csv), on a seeded draw of
    the works whose abstract does not ship. Counts only."""
    import importlib.util
    import random

    from commatlas import pack

    if args.limit > 10:
        print("error: the live check makes at most 10 lookups", file=sys.stderr)
        return EXIT_INPUT
    spec = importlib.util.spec_from_file_location(
        "rebuild_abstracts", "scripts/rebuild_abstracts.py"
    )
    script = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(script)  # type: ignore[union-attr]
    works = pack.release_dir(paths.data, args.version) / "works.parquet"
    items = script.wanted(script.read_works(works))
    draw = random.Random(args.seed).sample(items, min(args.limit, len(items)))
    client = _client(args, paths, "release rebuild-check")

    def fetch(work_id: str) -> dict | None:
        url = f"{client_base()}/works/{work_id}?select={script.SELECT}"
        masked = f"{client_base()}/works/W-masked?select={script.SELECT}"
        try:
            payload, _ = client.get_json(
                url, purpose="rebuild check: one work", expected_credits=0, log_url=masked
            )
        except HTTPStatusError as exc:
            if exc.status == 404:
                return None
            raise RuntimeError(str(exc.status)) from None
        return payload

    counts = script.rebuild(draw, fetch)
    print(
        f"{len(items):,} works whose abstract does not ship; {len(draw)} drawn (seed {args.seed}): "
        + ", ".join(f"{s} {counts[s]}" for s in script.STATUSES)
    )
    _write_json(
        args.json,
        {
            "what": "the live check of rebuild_abstracts.py: free single-record lookups, logged",
            "works_whose_abstract_does_not_ship": len(items),
            "drawn": len(draw),
            "seed": args.seed,
            "counts": dict(counts),
        },
    )
    return 0


class CountingLog(UsageLog):
    """The usage log, counting the rows (calls, retries included) and credits this process
    appends, so a command can stop before passing its own limit on calls."""

    def __init__(self, path: Path):
        super().__init__(path)
        self.appended = 0
        self.credits = 0

    def append(self, record: Any) -> None:
        super().append(record)
        self.appended += 1
        self.credits += int(record.credits_used or 0)


#: The fields the drift lookups ask for (free single-record lookups).
DRIFT_SELECT = "id,title,display_name,abstract_inverted_index,updated_date"
#: The most lookups the drift measurement may make, retries included (the maintainer).
DRIFT_MAX_CALLS = 220


def cmd_drift(args: argparse.Namespace, paths: Paths) -> int:
    """The drift measurement (``commatlas.drift``): a seeded sample of the works tagged in
    1.0.0, each read again by one free single-record lookup (logged, the work id masked), and
    every change of its title or abstract sorted into a kind; the rule over the pooled changes.
    Counts only; the per-work records (ids and kinds, no text) go to data/interim/drift/. Exit 5
    when (b) word order is more than half of the changes."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from commatlas import drift
    from commatlas.normalize import rebuild_abstract

    if args.max_calls > DRIFT_MAX_CALLS:
        print(f"error: the measurement makes at most {DRIFT_MAX_CALLS} calls", file=sys.stderr)
        return EXIT_INPUT
    table = Path(args.table) if args.table else paths.interim / "works.parquet"
    tags = (
        Path(args.tags)
        if args.tags
        else paths.interim / "tags" / "population-v1" / "population_v1_tags.parquet"
    )
    try:
        tagged = set(pq.read_table(tags, columns=["id"])["id"].to_pylist())
        rows = {}
        columns = ["id", "publication_date", "publication_year", "title", "abstract"]
        for batch in pq.ParquetFile(table).iter_batches(columns=[*columns, "updated_date"]):
            for r in batch.to_pylist():
                if r["id"] in tagged:
                    rows[r["id"]] = r
        chosen = drift.draw(
            ((w, r["publication_year"]) for w, r in rows.items()), args.sample, args.seed
        )
        log = CountingLog(paths.usage_log)
        client = OpenAlexClient(
            load_api_key(), log, run_id=_run_id("drift"), cap_usd=args.cap, max_retries=2
        )
    except (OSError, ValueError, MissingKeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    records = []
    stopped = None
    for wid in chosen:
        if log.appended + 3 > args.max_calls:  # one lookup can take three calls (two retries)
            stopped = f"the limit of {args.max_calls} calls"
            break
        url = f"{client_base()}/works/{wid}?select={DRIFT_SELECT}"
        masked = f"{client_base()}/works/W-masked?select={DRIFT_SELECT}"
        try:
            payload, _ = client.get_json(
                url, purpose="drift: one work", expected_credits=0, log_url=masked
            )
        except HTTPStatusError as exc:
            if exc.status != 404:
                print(f"error: a lookup answered HTTP {exc.status}", file=sys.stderr)
                return EXIT_ERROR
            payload = None
        except StopHarvest as exc:
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_BUDGET
        rebuilt = rebuild_abstract(payload.get("abstract_inverted_index")) if payload else None
        records.append(drift.compare(wid, rows[wid], payload, rebuilt))
    summary = drift.summarize(records, args.window_from)
    out_dir = paths.interim / "drift"
    out_dir.mkdir(parents=True, exist_ok=True)
    detail = out_dir / f"drift_{args.seed}.parquet"
    pq.write_table(pa.Table.from_pylist(records), detail)
    result = {
        "what": (
            "the drift measurement: works tagged in 1.0.0 read again by free single-record "
            "lookups (logged, ids masked), each change of title or abstract sorted into a kind; "
            "counts only"
        ),
        "sample": args.sample,
        "seed": args.seed,
        "draw": "the tagging population of 1.0.0, proportionally by publication year",
        "population": len(rows),
        "calls": log.appended,
        "credits": log.credits,
        "max_calls": args.max_calls,
        "stopped": stopped,
        "normalized_form": "Unicode NFKC, lower case, punctuation (category P) removed, "
        "white space collapsed",
        **summary,
    }
    r = summary["rule"]
    print(
        f"{len(records)} of {len(chosen)} drawn works read ({log.appended} calls, "
        f"{log.credits} credits); by status {summary['by_status']}"
    )
    for field in drift.FIELDS:
        c = summary[field]["changed"]
        kinds = {k: v["count"] for k, v in summary[field]["by_kind"].items()}
        print(f"  {field}: {c['count']} of {c['of']} changed; by kind {kinds}")
    print(
        f"  pooled: {r['changes']} changes, (a) formatting {r['formatting']}, (b) word order "
        f"{r['word_order']}: {r['decision']} ({r['why']})"
    )
    if stopped:
        print(f"  stopped at {stopped}")
    print(f"  per-work records (ids and kinds, no text): {detail}")
    _write_json(args.json, result)
    return 5 if r["decision"] == drift.STOP else 0


#: The store of the monthly update (default data/monthly, a symlink to the data drive).
MONTHLY_DIR_ENV = "COMMATLAS_MONTHLY_DIR"
#: The Mac's disk must keep at least this much free (the maintainer, 2026-11-26).
MIN_FREE_BYTES = 5 * 1024**3


def _monthly_store(args: argparse.Namespace, paths: Paths) -> Any:
    import os

    from commatlas import monthly

    root = args.store or os.environ.get(MONTHLY_DIR_ENV) or paths.data / "monthly"
    return monthly.Store(Path(root))


def _codes(store: Any) -> Any:
    from commatlas.codebook import DEFAULT_CODEBOOK, load
    from commatlas.codestore import CodeStore

    return CodeStore(store.codes_dir, [v.name for v in load(DEFAULT_CODEBOOK).variables])


def _free_disk_problem(*folders: Path) -> str | None:
    """A message when the home disk or a folder's disk has less than MIN_FREE_BYTES free."""
    import shutil

    for folder in (Path.home(), *folders):
        probe = folder
        while not probe.exists():
            probe = probe.parent
        free = shutil.disk_usage(probe).free
        if free < MIN_FREE_BYTES:
            return f"{probe} has {free / 1024**3:.1f} GB free, under the 5 GB floor"
    return None


def cmd_monthly_init(args: argparse.Namespace, paths: Paths) -> int:
    """The monthly update's store: a copy of version 1.0.0's internal works table and
    exclusions, the codes store seeded with its codes (keyed by the text each was made from),
    and the state. No network call; counts only."""
    from commatlas import monthly
    from commatlas.codestore import StoreError

    store = _monthly_store(args, paths)
    problem = _free_disk_problem(store.root)
    if problem:
        print(f"error: {problem}", file=sys.stderr)
        return EXIT_INPUT
    tags = paths.interim / "tags" / "population-v1" / "population_v1_tags.parquet"
    try:
        out = monthly.init(
            store,
            _codes(store),
            works=Path(args.works) if args.works else paths.interim / "works.parquet",
            exclusions=paths.exclusions,
            tags=Path(args.tags) if args.tags else tags,
        )
    except (monthly.MonthlyStop, StoreError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    print(
        f"store {store.root}: version {out['version']} as the base; the codes store seeded with "
        f"{out['added']:,} of {out['works']:,} works' codes"
    )
    return 0


def cmd_monthly_rekey(args: argparse.Namespace, paths: Paths) -> int:
    """The codes store re-keyed by the normalized text key (``monthly.rekey``): every row kept,
    every stored plain key checked against its text first, the old folder kept beside. With
    ``--dry-run``, the counts only. No network call; counts only."""
    from commatlas import monthly

    store = _monthly_store(args, paths)
    problem = _free_disk_problem(store.root)
    if problem:
        print(f"error: {problem}", file=sys.stderr)
        return EXIT_INPUT
    try:
        counts = monthly.rekey(store, _codes(store), dry_run=args.dry_run)
    except (monthly.MonthlyStop, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    print(json.dumps(counts, indent=1))
    print(
        f"{'would re-key' if args.dry_run else 're-keyed'} {counts['parts']} parts: "
        f"{counts['rows_before']:,} rows before, {counts['rows_after']:,} after; "
        f"{counts['rows_whose_key_changed']:,} keys changed; "
        f"{counts['rows_repeating_an_earlier_part']:,} rows repeat an earlier part's work and key"
    )
    return 0


def cmd_monthly_run(args: argparse.Namespace, paths: Paths) -> int:
    """One monthly run (``commatlas.monthly``): the estimate, the 24-month re-pull, the check,
    normalize, the works not returned, the merge, the diff, the selection, the tagging under
    the cap by the frozen set-up, the build and the release check. Each stage is recorded
    once done, so the same command resumes. Counts only."""
    import json as _json

    from commatlas import language, monthly
    from commatlas.usage import UsageLog

    store = _monthly_store(args, paths)
    run_date = date.fromisoformat(args.run_date) if args.run_date else utc_now().date()
    run = monthly.Run(store, paths, run_date, log=lambda line: print(line, flush=True))
    try:
        problem = _free_disk_problem(store.root)
        if problem:
            raise monthly.MonthlyStop(problem, EXIT_INPUT)
        run.load_or_start(args.version, args.tag_cap)
        journals = load_journals(paths.journals)
        known = _json.loads((paths.results / "language_names.json").read_text())["known_languages"]
        freezes = sorted((paths.data / "gold").glob("freeze_*.json"))

        def client(purpose: str) -> OpenAlexClient:
            return OpenAlexClient(
                load_api_key(),
                UsageLog(paths.usage_log),
                run_id=_run_id(f"monthly-{purpose}"),
                cap_usd=args.cap,
            )

        def tagger() -> Any:
            if not freezes:
                raise monthly.MonthlyStop("no freeze file in data/gold", EXIT_INPUT)
            return monthly.FrozenTagger(
                paths,
                run,
                gold_run=paths.interim / "tags" / "gold-v2-claude-haiku-5-5",
                freeze=freezes[-1],
                server_json=paths.interim / "tags" / "population-v1" / "server.json",
                plan_file=paths.results / "population_v1_plan.json",
            )

        print(
            f"monthly run {run_date}: version {run.record['version']} after "
            f"{run.record['base_version']}, window {run.record['window']['from']} to "
            f"{run.record['window']['to']}, tagging cap ${run.record['tag_cap']:.2f}"
        )
        monthly.run_stages(
            run,
            journals=journals,
            codes=_codes(store),
            client=client,
            method_b=language.MethodB,
            known=known,
            tagger=None if args.no_tag else tagger,
            root=Path("."),
            tag_cap=run.record["tag_cap"],
            max_estimate=args.max_estimate,
            with_gold=not args.without_gold,
            until=args.until,
            plan_only=args.plan_only,
        )
        code = 0
    except monthly.MonthlyStop as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        code = exc.code
    except (MissingKeyError, OpenAlexError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        code = EXIT_ERROR
    if run.record:
        text = monthly.report(run.record)
        run.file("report.md").write_text(text, encoding="utf-8")
        if args.report:
            Path(args.report).write_text(text, encoding="utf-8")
        print(text)
    return code


def cmd_monthly_report(args: argparse.Namespace, paths: Paths) -> int:
    """The diff report of a run (counts only), for the pull request's description."""
    from commatlas import monthly

    store = _monthly_store(args, paths)
    path = store.run_dir(date.fromisoformat(args.run_date)) / "run.json"
    if not path.exists():
        print(f"error: no run of {args.run_date} in {store.root}", file=sys.stderr)
        return EXIT_INPUT
    text = monthly.report(json.loads(path.read_text(encoding="utf-8")))
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


def cmd_monthly_next(args: argparse.Namespace, paths: Paths) -> int:
    """What the next monthly run builds: the last delivered version and the next one. Reads
    the store's state only; writes nothing."""
    from commatlas import monthly

    store = _monthly_store(args, paths)
    try:
        n = monthly.next_run(store)
    except monthly.MonthlyStop as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return exc.code
    print(f"the last delivered version: {n['base']}; the next run builds {n['next']}")
    return 0


def cmd_monthly_carry(args: argparse.Namespace, paths: Paths) -> int:
    """A version that carries the last delivered version's data unchanged (no pull, no
    tagging), built by the committed code with the tables it adds; its inputs, a counts-only
    report and the release check. No network call."""
    from commatlas import monthly

    store = _monthly_store(args, paths)
    try:
        out = monthly.carry(store, paths, version=args.version, root=Path("."))
    except monthly.MonthlyStop as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return exc.code
    print(
        f"built {out['version']}, carrying {out['carries']}: {out['files']} files, "
        f"{out['bytes'] / 1e6:,.1f} MB; the release check {out['release_check']}"
    )
    print(f"its report (counts only): {out['report']}")
    return 0


def cmd_monthly_public(args: argparse.Namespace, paths: Paths) -> int:
    """Whether the store's last delivered version is the one the dataset's main holds, asked
    signed out (``monthly.compare_public``). One sentence on the output; the reason why main
    could not be read goes to the error output. Writes nothing."""
    from commatlas import hfpage, monthly

    store = _monthly_store(args, paths)
    try:
        store.base()  # the store first: without it there is nothing to ask for
        commit, manifest = hfpage.main_manifest(args.dataset)
        code, sentence = monthly.compare_public(store, manifest)
    except hfpage.PageCheckError as exc:
        print(f"SIGNED-OUT CHECK FAILED, nothing could be told: {exc}", file=sys.stderr)
        print(monthly.UNREAD_SENTENCE)
        return monthly.PUBLIC_UNREAD
    except monthly.MonthlyStop as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return exc.code
    print(f"{args.dataset}: main is at {commit}", file=sys.stderr)
    print(sentence)
    return code


def cmd_monthly_versions(args: argparse.Namespace, paths: Paths) -> int:
    """The versions the store's state holds, one a line with tabs, for the publish script:
    ``delivered VERSION``, then ``withdrawn VERSION PULL_REQUEST PACK_FOLDER``. Writes nothing."""
    from commatlas import monthly

    store = _monthly_store(args, paths)
    try:
        lines = [("delivered", v) for v in store.released()]
        lines += [
            ("withdrawn", w["version"], str(w["pr"]), str(w["pack"])) for w in store.withdrawn()
        ]
    except monthly.MonthlyStop as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        return exc.code
    for line in lines:
        print("\t".join(line))
    return 0


def cmd_monthly_withdraw(args: argparse.Namespace, paths: Paths) -> int:
    """The last delivered version taken back, when its draft pull request was closed without a
    merge (``monthly.withdraw``). It sends no request and moves no file."""
    from commatlas import monthly

    store = _monthly_store(args, paths)
    try:
        out = monthly.withdraw(store, version=args.version, pr=args.pr, reason=args.reason)
    except monthly.MonthlyStop as exc:
        print(f"refused: {exc} Nothing was written.", file=sys.stderr)
        return exc.code
    except (OSError, ValueError, KeyError) as exc:
        print(
            f"error: the store could not be read or written: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return EXIT_ERROR
    print(
        f"taken back: {out['version']} (pull request #{out['pr']}, the run of {out['run']}). Its "
        "files stay where they are; the monthly job moves its pack aside at its next start"
    )
    print(f"the last delivered version: {out['base']}; the next run builds {out['next']}")
    print(
        f"WARNING: only for a pull request that was closed without a merge. If #{out['pr']} was "
        "merged, this was a mistake: put it back before the next run"
    )
    return 0


def client_base() -> str:
    from commatlas.config import API_BASE

    return API_BASE


# -- the dataset's page on Hugging Face (signed out; the publish script's checks) --------------


def cmd_page_visibility(args: argparse.Namespace, paths: Paths) -> int:
    """Whether the dataset is public, asked with no credentials at all. Exits 0 as expected."""
    from commatlas import hfpage

    try:
        state, status = hfpage.visibility(args.dataset)
    except hfpage.PageCheckError as exc:
        print(f"SIGNED-OUT CHECK FAILED, nothing could be told: {exc}")
        return 2
    print(
        f"Signed out (no token, no cookie, no netrc): {args.dataset} answered HTTP {status}: "
        f"{state}."
    )
    if state != args.expect.replace("-", " "):
        print(f"STOP: {args.dataset} is {state}, and this step expects it {args.expect}.")
        return 1
    return 0


def _withdrawn_pack(text: str) -> tuple[int, str]:
    """``N=PACK`` as the pull request's number and the pack's folder."""
    number, sep, pack = text.partition("=")
    if not (sep and pack and number.isdigit()):
        raise argparse.ArgumentTypeError(f"{text!r} is not N=PACK")
    return int(number), pack


def cmd_page_history(args: argparse.Namespace, paths: Paths) -> int:
    """Every commit any ref of the dataset reaches holds released files only (counts, commit
    ids, refs and paths only; nothing is downloaded)."""
    from commatlas import hfpage

    def manifest_of(pack: str) -> tuple[dict, str]:
        data = (Path(pack) / hfpage.MANIFEST_FILE).read_bytes()
        return json.loads(data), hfpage.git_blob_id(data)

    manifests = [manifest_of(pack) for pack in args.pack]
    withdrawn = [(*manifest_of(pack), number) for number, pack in args.withdrawn]
    if args.listing:
        listing = json.loads(Path(args.listing).read_text(encoding="utf-8"))
        how = f"the listing {args.listing}"
    else:
        try:
            listing = hfpage.fetch_history(args.dataset)
        except hfpage.PageCheckError as exc:
            print(f"SIGNED-OUT CHECK FAILED, nothing could be told: {exc}")
            return 2
        how = "signed out (no token, no cookie, no netrc)"
    if args.save:
        Path(args.save).write_text(json.dumps(listing, indent=1) + "\n", encoding="utf-8")
    refs = listing.get("refs") or {}
    commits = listing.get("commits") or {}
    files = sum(len(c.get("files") or []) for c in commits.values())
    print(
        f"{args.dataset}, {how}: {len(refs)} ref(s) ("
        + ", ".join(f"{r} -> {(e.get('target') or '')[:8]}" for r, e in sorted(refs.items()))
        + f"), {len(commits)} commit(s) reached, {files} file entries; released versions: "
        + ", ".join(m["version"] for m, _ in manifests)
    )
    for m, _, number in withdrawn:
        print(
            f"taken back: {m['version']}, whose files count in {hfpage.pull_request_ref(number)} "
            "only (closed without a merge)"
        )
    problems = hfpage.history_problems(listing, manifests, withdrawn)
    for p in problems:
        print(f"  PROBLEM: {p}")
    if problems:
        print(f"STOP: {len(problems)} problem(s) in the dataset's history.")
        return 1
    print(
        "History passed: every commit any ref reaches holds released files only"
        + (" (and, in its own pull request, a version taken back)." if withdrawn else ".")
    )
    return 0


def cmd_page_headings(args: argparse.Namespace, paths: Paths) -> int:
    """The card's headings against the rendered page's, in order, down to the last one."""
    from commatlas import hfpage

    card = Path(args.card).read_text(encoding="utf-8")
    if args.page:
        html = Path(args.page).read_text(encoding="utf-8")
    else:
        try:
            r = hfpage.signed_out_get(args.url)
        except hfpage.PageCheckError as exc:
            print(f"SIGNED-OUT CHECK FAILED: {exc}")
            return 2
        if r.status_code != 200:
            print(f"STOP: {args.url} answered HTTP {r.status_code} signed out; nothing to compare.")
            return 1
        html = r.text
    want = hfpage.card_headings(card)
    problems = hfpage.heading_problems(card, html)
    missing = sum(p.startswith("not on the page") for p in problems)
    last = want[-1] if want else None
    shown = "shown" if last and not any(repr(last) in p for p in problems) else "NOT SHOWN"
    print(f"The card has {len(want)} headings; the page shows {len(want) - missing}.")
    print(f"The last heading, {last!r}: {shown}.")
    for p in problems:
        print(f"  PROBLEM: {p}")
    return 1 if problems else 0


def cmd_release_by_category(args: argparse.Namespace, paths: Paths) -> int:
    """A diagnostic of the two main variables: agreement per category on the gold scoring's
    reference and run (counts and one-vs-rest figures, no work id)."""
    import reliacode

    from commatlas import release, score

    try:
        codebook = _codebook(args)
        reference = score.read_reference(Path(args.reference))
        run = score.run_codes(Path(args.run))
    except (reliacode.CodebookError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    by_name = {v.name: v for v in codebook.variables}
    record = {"run": Path(args.run).name, "variables": {}}
    for name in ("primary_topic", "primary_method"):
        d = release.by_category(
            reference,
            run,
            name,
            list(by_name[name].codes),
            seed=args.seed,
            resamples=args.resamples,
        )
        record["variables"][name] = d
        print(f"{name}: {d['agree']} of {d['works']} works agree")
        for c in d["categories"]:
            alpha = c["one_vs_rest_alpha"]
            alpha = "n/a" if alpha is None else f"{alpha:.2f}"
            print(
                f"  {c['category']:<28} gold {c['reference']:>3} model {c['model']:>3} "
                f"both {c['both']:>3}  one-vs-rest alpha {alpha}"
            )
    _write_json(args.json, record)
    return 0


def _population_settings(manifest: Mapping[str, Any], run: str, factor: float) -> Any:
    """The settings of a slice: the reference run's, with the slice's run id and warm-up."""
    from dataclasses import fields

    from commatlas import tagging

    names = {f.name for f in fields(tagging.Settings)}
    values = {k: manifest[k] for k in names if k in manifest}
    values["variables"] = tuple(manifest["variables"])
    values.update(run_id=run, warm_up_factor=factor)
    return tagging.Settings(**values)


def _slice_command(
    m: Mapping[str, Any], row: Mapping[str, Any], args: argparse.Namespace, server: Path
) -> list[str]:
    """The `commatlas tag` command of one slice, every setting from the reference run."""
    cmd = ["uv", "run", "commatlas", "tag", "--run-id", row["run_id"], "--model", m["model"]]
    cmd += ["--model-license", m["model_license"], "--base-url", m["base_url"]]
    cmd += ["--api-key-env", m["api_key_env"], "--backend", m["backend"], "--batches"]
    cmd += ["--recipe", m["recipe"], "--cache", m["cache"], "--thinking", json.dumps(m["thinking"])]
    cmd += ["--effort", m["effort"], "--max-tokens", str(m["max_tokens"])]
    if m["temperature"] is None:
        cmd.append("--no-temperature")
    cmd += ["--api-version", m["api_version"], "--attempts", str(m["attempts"])]
    cmd += ["--part-size", str(m["part_size"]), "--answer-reserve", str(m["answer_reserve"])]
    cmd += ["--prices", args.prices, "--poll-every", f"{args.poll_every:g}"]
    cmd += ["--server-json", str(server), "--works", "population", "--slice", str(row["slice"])]
    cmd += ["--slice-size", str(args.slice_size), "--same-as", args.same_as]
    cmd += ["--freeze", args.freeze, "--warm-up-factor", f"{args.warm_up_factor:g}"]
    cmd += ["--cost-limit", f"{row['cost_limit']:.2f}", "--call-limit", str(row["call_limit"])]
    return [*cmd, "--load-secret"]


def cmd_population_plan(args: argparse.Namespace, paths: Paths) -> int:
    """The dry run of every slice of the population (``commatlas.population``): sizes,
    batches, warm-ups and cost limits, and each slice's `commatlas tag` command. No call is
    made; counts only."""
    import hashlib

    import reliacode

    from commatlas import population, tagging

    table = paths.interim / "works.parquet"
    try:
        codebook = _codebook(args)
        gold_dir = Path(args.same_as)
        manifest = json.loads((gold_dir / tagging.MANIFEST).read_text(encoding="utf-8"))
        prices = tagging.load_prices(Path(args.prices))
        price = prices.price(manifest["model"])
        if price is None:
            raise ValueError(f"{args.prices} has no price for {manifest['model']}")
        records = [json.loads(Path(f).read_text(encoding="utf-8")) for f in args.warm_ups_from]
        fit = population.warm_up_fit(population.warm_up_points(records))
        gold = set(tagging.read_ids_file(Path(args.gold_ids)))
        ids = tagging.population_ids(table)
        texts = dict(tagging.read_units(table, ids))
    except (reliacode.CodebookError, tagging.TaggingError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    settings = _population_settings(manifest, population.run_id(1), args.warm_up_factor)
    backend = tagging.make_backend(settings)  # built only to size the requests: nothing is sent
    names = list(manifest["variables"])
    out_dir = Path(args.out_dir) if args.out_dir else paths.interim / "tags" / "population-v1"
    out_dir.mkdir(parents=True, exist_ok=True)
    server = out_dir / "server.json"
    server.write_text(json.dumps(manifest["server"], indent=2) + "\n", encoding="utf-8")
    rows = []
    for k in range(1, tagging.slice_count(len(ids), args.slice_size) + 1):
        chosen = tagging.slice_ids(ids, k, args.slice_size)
        unit_texts = [texts[w] for w in chosen]
        sizes = tagging.request_sizes(codebook, unit_texts, backend, names)
        row = population.plan_slice(
            k,
            unit_texts,
            len(gold & set(chosen)),
            sizes,
            fit=fit,
            factor=args.warm_up_factor,
            max_tokens=int(manifest["max_tokens"]),
            price=price,
            cache=manifest["cache"],
        )
        row["command"] = shlex.join(_slice_command(manifest, row, args, server))
        rows.append(row)
        print(
            f"slice {k:>2}: {row['works']} works ({row['gold_works_inside']} gold), longest "
            f"{row['longest_unit_characters']} characters, warm-up {row['warm_up_characters']} "
            f"(~{row['warm_up_prompt_tokens_predicted']} prompt tokens), "
            f"{row['batches_for_ask_1']} batches, cost limit ${row['cost_limit']:.2f}"
        )
    plan = {
        "what": (
            "The population run's slices, planned before any of their calls: counts and limits "
            "only (no id, no text)."
        ),
        "population_works": len(ids),
        "slice_size": args.slice_size,
        "gold_run": manifest["run_id"],
        "gold_works_inside": sum(r["gold_works_inside"] for r in rows),
        "freeze": Path(args.freeze).name,
        "prices": {
            "file": args.prices,
            "read_on": str(prices.read_on),
            "sha256": hashlib.sha256(Path(args.prices).read_bytes()).hexdigest(),
        },
        "warm_up_factor": args.warm_up_factor,
        "warm_up_fit": {
            "intercept_tokens": fit[0],
            "tokens_a_character": fit[1],
            "points": population.warm_up_points(records),
            "from": [Path(f).name for f in args.warm_ups_from],
        },
        "cost_limit_rule": (
            "the reserve reliacode keeps back before the first round: every request as large as "
            "the warm-up's prompt (predicted, raised by 2%) and an answer of max_tokens, all "
            "input written to the 1h cache, at the batch price; plus three warm-ups at the "
            "synchronous price. A ceiling on the reserve, not the spend."
        ),
        "cap": population.CAP,
        "hit_rate_floor": population.HIT_FLOOR,
        "slices": rows,
        "batches_for_ask_1": sum(r["batches_for_ask_1"] for r in rows),
    }
    print(
        f"{len(rows)} slices, {sum(r['works'] for r in rows)} works ({plan['gold_works_inside']} "
        f"gold), {plan['batches_for_ask_1']} batches for ask 1; cost limits "
        f"${min(r['cost_limit'] for r in rows):.2f} to ${max(r['cost_limit'] for r in rows):.2f}"
    )
    print(f"wrote {server} (the reference run's server description)")
    _write_json(args.json, plan)
    return 0


def _slice_records(plan: Mapping[str, Any], tags: Path, prices: Any) -> dict[int, Any]:
    from commatlas import population

    out = {}
    for s in plan["slices"]:
        run_dir = tags / s["run_id"]
        if (run_dir / "manifest.json").exists():
            out[s["slice"]] = population.slice_record(run_dir, prices)
    return out


def cmd_population_check(args: argparse.Namespace, paths: Paths) -> int:
    """The stop rule, before the next slice: each slice so far in one line, the spend, the
    projection and the decision, as the exit code (0 go on; 10 stop, the projection passes the
    cap; 11 report, a slice read the cache too seldom; 12 stop, the next slice's limit could
    pass the cap; 13 resume an unfinished slice). Counts only."""
    from commatlas import population, tagging

    try:
        plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
        prices = tagging.load_prices(Path(plan["prices"]["file"]))
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    tags = Path(args.tags_dir) if args.tags_dir else paths.interim / "tags"
    records = _slice_records(plan, tags, prices)
    other = sum(population.ledger_cost(Path(d), prices) for d in args.other_ledger or ())
    result = population.progress(
        plan,
        records,
        next_slice=args.next,
        reported=args.reported or (),
        cap=args.cap,
        other_spend=other,
    )
    for k in sorted(records):
        print(population.slice_line(k, records[k]))
    projection = result["projection"]
    shown = "n/a" if projection is None else f"${projection:.2f}"
    print(
        f"spent ${result['spent']:.4f} of ${result['cap']:.2f}; {result['works_done']} works done, "
        f"{result['works_left']} left; projection {shown}: {result['decision']}"
    )
    out = Path(args.json) if args.json else tags / "population-v1" / "progress.json"
    _write_json(str(out), {"plan": Path(args.plan).name, "slices": records, **result})
    return int(result["code"])


def cmd_population_table(args: argparse.Namespace, paths: Paths) -> int:
    """The model's codes, one row per work of the population, every variable and the merged
    flag, in data/interim (gitignored); its counts beside it. Every population id once."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    import reliacode

    from commatlas import population, tagging

    try:
        codebook = _codebook(args)
        plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    except (reliacode.CodebookError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    names = [v.name for v in codebook.variables]
    tags = Path(args.tags_dir) if args.tags_dir else paths.interim / "tags"
    rows: list[dict[str, Any]] = []
    for s in plan["slices"]:
        run_dir = tags / s["run_id"]
        manifest = json.loads((run_dir / tagging.MANIFEST).read_text(encoding="utf-8"))
        part = population.table_rows(run_dir, s["slice"], names, manifest)
        if len(part) != s["works"]:
            print(
                f"error: slice {s['slice']} has {len(part)} works in its parts, not {s['works']}",
                file=sys.stderr,
            )
            return EXIT_INPUT
        rows += part
    seen = Counter(r["id"] for r in rows)
    twice = sum(1 for n in seen.values() if n > 1)
    expected = set(tagging.population_ids(paths.interim / "works.parquet"))
    if twice or set(seen) != expected:
        print(
            f"error: {twice} works appear twice; {len(expected - set(seen))} population works "
            f"are missing and {len(set(seen) - expected)} are not in the population",
            file=sys.stderr,
        )
        return EXIT_INPUT
    out = Path(args.out) if args.out else tags / "population-v1" / population.TABLE
    out.parent.mkdir(parents=True, exist_ok=True)
    rows.sort(key=lambda r: r["id"])
    pq.write_table(pa.Table.from_pylist(rows, schema=population.table_schema(names)), out)
    summary = population.table_summary(rows, names)
    print(
        f"wrote {out}: {summary['works']} works, every population id once; "
        f"{summary['works_with_a_missing_code']} with a missing code (ids and codes, gitignored)"
    )
    _write_json(args.json, {"table": out.name, **summary})
    return 0


def cmd_population_repeat(args: argparse.Namespace, paths: Paths) -> int:
    """The repeatability check: the gold works, tagged again in the slices, against the gold
    run, per tag. Reported only. Counts only."""
    import pyarrow.parquet as pq
    import reliacode

    from commatlas import population, score, tagging

    try:
        codebook = _codebook(args)
        plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
        ids = tagging.read_ids_file(Path(args.gold_ids))
        gold = score.run_codes(Path(args.gold_run))
    except (reliacode.CodebookError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    tags = Path(args.tags_dir) if args.tags_dir else paths.interim / "tags"
    wanted = set(ids)
    codes: dict[tuple[str, str], Any] = {}
    for s in plan["slices"]:
        for path in tagging.part_paths(tags / s["run_id"]):
            for r in pq.read_table(path, columns=["id", "variable", "code"]).to_pylist():
                if r["id"] in wanted:
                    codes[(r["id"], r["variable"])] = r["code"]
    result = population.repeatability(
        codebook, gold, codes, ids, seed=args.seed, resamples=args.resamples
    )
    record = {"gold_run": Path(args.gold_run).name, "plan": Path(args.plan).name, **result}
    print(
        f"repeatability: {result['works_compared']} of {result['works_asked']} gold works "
        "compared, the gold run against the population run"
    )
    for t in result["tags"]:
        alpha = "n/a" if t["alpha"] is None else f"{t['alpha']:.2f}"
        print(f"  {t['tag']:<36}{t['works']:>4} {t['percent']:>6.1f}%  alpha {alpha}")
    _write_json(args.json, record)
    return 0


def _json_object(flag: str, text: str | None) -> dict[str, Any]:
    """A command-line JSON object (empty when not given)."""
    if not text:
        return {}
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError(f"{flag} should be a JSON object, such as '{{\"reasoning\": {{}}}}'")
    return value


def cmd_tag(args: argparse.Namespace, paths: Paths) -> int:
    """Tag works with the codebook through an OpenAI-compatible endpoint (see
    ``commatlas.tagging``): resumable, written in checked parts, with reliacode's ledger and a
    budget. Nothing is printed but ids, counts and paths. ``--dry-run`` makes no call."""
    from datetime import date

    import reliacode

    from commatlas import tagging
    from commatlas.codebook import label
    from commatlas.coding import CodingError, read_design
    from commatlas.config import load_named_secret

    table = Path(args.units) if args.units else paths.interim / "works.parquet"
    try:
        codebook = _codebook(args)
        if args.units:
            # A table of units made for this run (the Kaggle kernel's private dataset): its ids
            # were checked against the population before it was made.
            if not args.ids:
                raise ValueError("--units needs --ids, the works to tag")
            wanted = tagging.read_ids_file(Path(args.ids))
            outside = sorted(set(wanted) - set(tagging.table_ids(table)))
            if outside:
                raise ValueError(f"{len(outside)} of the ids are not in {table.name}")
            ids = sorted(set(wanted))
            kind = f"ids:{Path(args.ids).name}"
        elif args.ids:
            wanted = tagging.read_ids_file(Path(args.ids))
            ids = tagging.select_ids(None, table, ids=wanted)
            kind = f"ids:{Path(args.ids).name}"
        else:
            design = (
                read_design(paths.data / "gold" / f"samples_{_version(args, paths)}.csv")
                if args.works in ("pilot", "gold")
                else []
            )
            ids = tagging.select_ids(args.works, table, design=design)
            kind = args.works
        if args.slice is not None:
            if args.works != "population":
                raise ValueError("--slice is a slice of the population: give --works population")
            population = len(ids)
            ids = tagging.slice_ids(ids, args.slice, args.slice_size)
            kind = tagging.slice_kind(args.slice, population, args.slice_size)
        settings = tagging.Settings(
            run_id=args.run_id,
            model=args.model,
            model_license=args.model_license,
            base_url=args.base_url,
            api_key_env=args.api_key_env,
            temperature=None if args.no_temperature else args.temperature,
            seed=args.seed,
            max_tokens=args.max_tokens,
            structured_output=not args.no_structured_output,
            attempts=args.attempts,
            part_size=args.part_size,
            variables=tuple(args.variables or ()),
            model_revision=args.model_revision,
            context_tokens=args.context_tokens,
            answer_reserve=args.answer_reserve,
            workers=args.workers,
            extra_body=_json_object("--extra-body", args.extra_body),
            recipe=args.recipe,
            backend=args.backend,
            route="batches" if args.batches else "sync",
            cache=args.cache,
            thinking=_json_object("--thinking", args.thinking) or None,
            effort=args.effort,
            api_version=args.api_version,
            poll_every=args.poll_every,
            warm_up_factor=args.warm_up_factor,
        )
        tagging.check_settings(settings)
        server = (
            json.loads(Path(args.server_json).read_text(encoding="utf-8"))
            if args.server_json
            else {}
        )
        if args.longest_unit_json:
            longest = json.loads(Path(args.longest_unit_json).read_text(encoding="utf-8"))
        elif not args.units:
            longest = tagging.longest_unit(
                codebook, table, tagging.population_ids(table), args.recipe
            )
        else:
            longest = {}
        manifest = tagging.manifest_for(
            codebook,
            settings,
            tagging.selection_record(kind, ids),
            label(codebook),
            server=server,
            longest_unit=longest,
        )
        if args.same_as or args.freeze:
            if not (args.same_as and args.freeze and args.prices):
                raise ValueError("--same-as and --freeze go together, with --prices")
            import hashlib

            reference = json.loads(
                (Path(args.same_as) / tagging.MANIFEST).read_text(encoding="utf-8")
            )
            freeze = json.loads(Path(args.freeze).read_text(encoding="utf-8"))
            differences = tagging.frozen_differences(
                manifest,
                reference,
                freeze,
                prices_sha256=hashlib.sha256(Path(args.prices).read_bytes()).hexdigest(),
                reliacode_commit=tagging.installed_reliacode_commit(),
            )
            if differences:
                for line in differences:
                    print(f"  differs from the frozen set-up: {line}", file=sys.stderr)
                raise ValueError(
                    f"{len(differences)} settings differ from the frozen set-up: nothing is sent"
                )
            print(
                f"frozen set-up: every fixed setting equals {reference['run_id']}'s and the "
                f"freeze file's ({Path(args.freeze).name}); only the run id and the works differ"
            )
        if args.load_secret:
            if not args.api_key_env:
                raise ValueError("--load-secret needs --api-key-env, the variable's name")
            found = load_named_secret(args.api_key_env)
            print(
                f"{args.api_key_env}: {'found' if found else 'not found'} for this process "
                "(the value is never shown)"
            )
            if not found:
                raise ValueError(f"{args.api_key_env} is not in the secrets file")
        counter = tagging.hf_token_counter(args.tokenizer) if args.tokenizer else None
        given_prices = args.price_in is not None or args.price_out is not None
        if args.prices and (given_prices or args.prices_read_on):
            raise ValueError("give --prices, or --price-in, --price-out and --prices-read-on")
        if (
            args.cost_limit is not None
            and not args.prices
            and not (args.price_in is not None and args.price_out is not None)
        ):
            raise ValueError(
                "a cost limit needs the prices: --prices FILE, or --price-in and --price-out "
                "(USD per million)"
            )
        prices = None
        if args.prices:
            prices = tagging.load_prices(Path(args.prices))
            if prices.price(args.model) is None:
                raise ValueError(f"{args.prices} has no price for {args.model}")
        elif given_prices:
            if args.price_in is None or args.price_out is None or not args.prices_read_on:
                raise ValueError("give --price-in, --price-out and --prices-read-on together")
            prices = tagging.price_table(
                args.model, date.fromisoformat(args.prices_read_on), args.price_in, args.price_out
            )
        budget = reliacode.Budget(
            cost_limit=args.cost_limit, token_limit=args.token_limit, call_limit=args.call_limit
        )
    except (reliacode.CodebookError, CodingError, tagging.TaggingError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    names = manifest["variables"]
    print(
        f"run {args.run_id}: {len(ids)} works ({kind}) x {len(names)} variables = "
        f"{len(ids) * len(names)} codes; model {args.model} ({args.model_license})"
    )
    run_dir = Path(args.run_dir) if args.run_dir else paths.interim / "tags" / args.run_id
    context = settings.context_tokens
    if longest:
        bound = longest.get("largest_call_byte_bound_tokens") or longest.get("largest_call_tokens")
        print(
            f"  longest unit: {longest.get('longest_unit_characters')} characters; largest call "
            f"{bound} tokens (bound); context {context or 'not set'}"
        )
    if args.dry_run:
        try:
            units = tagging.read_units(table, ids)
        except (tagging.TaggingError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_INPUT
        if args.recipe == "per_unit":
            prompt = tagging.unit_prompt(codebook, names)
            refused = sum(
                not tagging.fits(codebook, names[0], text, manifest, counter, prompt)[0]
                for _, text in units
            )
            print(f"  one call per work; unit prompt {prompt.hash}")
            if settings.route == "batches":
                # The backend is built only to size the requests: no request is sent.
                sizes = tagging.request_sizes(
                    codebook, (t for _, t in units), tagging.make_backend(settings), names
                )
                print(
                    f"  batches: {len(sizes)} requests for ask 1, {sum(sizes)} bytes (mean "
                    f"{sum(sizes) / len(sizes):.0f}, largest {max(sizes)} a request), in "
                    f"{tagging.batches_needed(sizes)} batches of at most 240 MiB; a warm-up "
                    "before each round"
                )
                longest_text = max(len(t) for _, t in units)
                warm = tagging.warm_up_text(
                    math.ceil(settings.warm_up_factor * longest_text),
                    max(len(t.encode("utf-8")) for _, t in units),
                )
                print(
                    f"  the warm-up text: {len(warm)} characters, {settings.warm_up_factor} times "
                    f"the longest text here ({longest_text} characters)"
                )
        else:
            refused = sum(
                not tagging.fits(codebook, v, text, manifest, counter)[0]
                for _, text in units
                for v in names
            )
        print(f"dry run: {refused} calls would be refused for the context; no call is made")
        print(f"  nothing is written; the run would go to {run_dir}")
        return 0
    try:
        units = tagging.read_units(table, ids)
        done = tagging.execute(
            codebook,
            units,
            run_dir,
            manifest,
            budget=budget,
            prices=prices,
            backend_factory=tagging.make_backend,
            settings=settings,
            count_tokens=counter,
            on_part=lambda path, n: print(f"  wrote {path.name}: {n} codes", flush=True),
            **(
                {
                    "adopt_batch": args.adopt_batch,
                    "resubmit_unconfirmed": args.resubmit_unconfirmed,
                    "echo": lambda line: print(line, flush=True),
                }
                if settings.route == "batches"
                else {}
            ),
        )
    except (tagging.TaggingError, reliacode.LedgerError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    outcome, totals = done.outcome, done.totals
    print(
        f"coded {outcome.pairs_coded} this start ({outcome.missing} without a code, "
        f"{outcome.refused} of them refused for the context); "
        f"{outcome.pairs_done} of {outcome.pairs_total} done; ledger: {done.calls_in_ledger} calls"
    )
    cost = "n/a" if totals.cost is None else f"{totals.cost:.4f} USD"
    print(
        f"  ledger totals: tokens in {totals.input_tokens}, out {totals.output_tokens}; "
        f"cost {cost}; {totals.failed} failed calls; {done.seconds:.0f} s this start"
    )
    end = json.loads((run_dir / tagging.INVOCATIONS).read_text(encoding="utf-8").splitlines()[-1])
    if settings.route == "batches":
        print(
            f"  cache read {totals.cache_read_tokens}, written {totals.cache_write_tokens} tokens "
            f"(the ledger); {len(done.warm_ups)} warm-ups this start; second asks by kind "
            f"{end['ask_problems']}; failed requests {end['failed'] or 0}"
        )
        for b in done.batches:
            print(
                f"  batch, ask {b['ask']}: {b['requests']} requests, {b['succeeded']} succeeded, "
                f"{b['errored']} errored, {b['expired']} expired, {b['canceled']} canceled; "
                f"{b['seconds']} s from creation to end"
            )
    else:
        print(
            f"  served by {end['served_by']}; cached prompt tokens {end['cached_prompt_tokens']}; "
            f"second asks by kind {end['ask_problems']}"
        )
    if outcome.stopped == "budget":
        print(f"stopped at {outcome.detail}: raise it and run the same command to resume")
        return EXIT_BUDGET
    if outcome.stopped == "backend":
        if outcome.detail == "batch_unconfirmed":
            print(
                "stopped: a batch's creation could not be confirmed. Check the Batches page of "
                "the Claude Console, then run the same command with --adopt-batch ID (it was "
                "created) or --resubmit-unconfirmed (it was not)"
            )
            return EXIT_INPUT
        print(f"stopped: the server failed ({outcome.detail}); run the same command to resume")
        return EXIT_INPUT
    return 0


def cmd_codebook(args: argparse.Namespace, paths: Paths) -> int:
    """Validate the codebook with reliacode and print its content hash and variables."""
    import reliacode

    from commatlas.codebook import DEFAULT_CODEBOOK, load

    path = Path(args.path) if args.path else DEFAULT_CODEBOOK
    try:
        codebook = load(path)
    except (reliacode.CodebookError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    print(f"{path}: valid reliacode codebook {codebook.name!r} version {codebook.version}")
    print(f"content hash: {codebook.content_hash()}")
    for v in codebook.variables:
        print(f"  {v.name:<36}{len(v.categories):>4} categories")
    return 0


def cmd_sample_gold(args: argparse.Namespace, paths: Paths) -> int:
    """Draw the pilot and the gold set and write their coding sheets."""
    import reliacode

    from commatlas.codebook import DEFAULT_CODEBOOK, coding_columns, label, load
    from commatlas.coding import sheet_columns
    from commatlas.sample import (
        DESIGN_COLUMNS,
        coding_sheet,
        gold_population,
        language_column,
        sample_gold,
        write_rows,
    )

    table = Path(args.table) if args.table else paths.interim / "works.parquet"
    try:
        codebook = load(Path(args.codebook) if args.codebook else DEFAULT_CODEBOOK)
    except (reliacode.CodebookError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    if (paths.data / "language_changes.csv").is_file() and language_column(table) != "tag_language":
        print(
            f"error: {table} predates the language check (it has no tag_language column); run "
            "`commatlas normalize` again first, so the population uses the checked languages",
            file=sys.stderr,
        )
        return EXIT_INPUT
    kept_pilot = None
    if args.keep_pilot:
        from commatlas.coding import read_design

        kept_pilot = [
            r
            for r in read_design(paths.data / "gold" / f"samples_{args.keep_pilot}.csv")
            if r["sample"] == "pilot"
        ]
    cells = gold_population(table)
    design, alloc = sample_gold(
        cells,
        n=args.n,
        pilot=args.pilot,
        minimum=args.min_per_cell,
        seed=args.seed,
        pilot_rows=kept_pilot,
    )
    names = {j.key: j.name for j in load_journals(paths.journals)}
    variables = coding_columns(codebook)
    columns = sheet_columns(variables)
    coding = paths.interim / "coding"
    sheets = {
        name: coding_sheet(
            table,
            design,
            sample=name,
            variables=variables,
            codebook_label=label(codebook),
            journal_names=names,
            seed=args.seed,
        )
        for name in (("gold",) if kept_pilot is not None else ("pilot", "gold"))
    }
    design_path = paths.data / "gold" / f"samples_{args.version}.csv"
    for path in (design_path, *(coding / f"{n}_{args.version}.csv" for n in sheets)):
        if path.exists() and not args.force:
            print(f"error: {path} exists and may hold coding; pass --force", file=sys.stderr)
            return EXIT_INPUT
    write_rows(design_path, design, DESIGN_COLUMNS, overwrite=args.force)
    for name, rows in sheets.items():
        write_rows(coding / f"{name}_{args.version}.csv", rows, columns, overwrite=args.force)
    population = sum(a["population"] for a in alloc.values())
    print(f"population: {population} works in {len(alloc)} cells (seed {args.seed})")
    print(f"  {'cell':<12}{'population':>11}{'gold':>6}{'weight':>9}{'pilot':>7}")
    for cell, a in alloc.items():
        frame = a["population"] - a.get("pilot_in_population", 0)
        weight = frame / a["gold"] if a["gold"] else 0
        print(f"  {cell:<12}{a['population']:>11}{a['gold']:>6}{weight:>9.1f}{a['pilot']:>7}")
    if kept_pilot is not None:
        inside = sum(a.get("pilot_in_population", 0) for a in alloc.values())
        print(
            f"  the pilot of {args.keep_pilot} is kept ({len(kept_pilot)} works, {inside} of them "
            "still in the population) and left out of the gold draw"
        )
    written = ", ".join(f"{n}_{args.version}.csv ({len(rows)})" for n, rows in sheets.items())
    print(
        f"wrote {design_path} (ids and weights) and {coding}/: {written}; "
        f"codebook {label(codebook)}"
    )
    return 0


def newest_design(paths: Paths) -> str:
    """The newest design version present in data/gold (``samples_v2.csv`` -> "v2"), or "v0"."""
    import re

    found = []
    for path in (paths.data / "gold").glob("samples_v*.csv"):
        match = re.fullmatch(r"samples_v(\d+)\.csv", path.name)
        if match:
            found.append(int(match.group(1)))
    return f"v{max(found)}" if found else "v0"


def _version(args: argparse.Namespace, paths: Paths) -> str:
    if not getattr(args, "version", None):
        args.version = newest_design(paths)
    return str(args.version)


def _codebook(args: argparse.Namespace) -> Any:
    from commatlas.codebook import DEFAULT_CODEBOOK, load

    return load(Path(args.codebook) if getattr(args, "codebook", None) else DEFAULT_CODEBOOK)


def cmd_coding_csv(args: argparse.Namespace, paths: Paths) -> int:
    """Rewrite blank CSV coding sheets from the design file, with the current codebook:
    the same works in the same order. A sheet that holds any code is never replaced."""
    _version(args, paths)
    import reliacode

    from commatlas.codebook import coding_columns, label
    from commatlas.coding import CodingError, coded_cells, design_seed, read_design, sheet_columns
    from commatlas.sample import coding_sheet, write_rows

    table = Path(args.table) if args.table else paths.interim / "works.parquet"
    design_path = paths.data / "gold" / f"samples_{args.version}.csv"
    try:
        codebook = _codebook(args)
        design = read_design(design_path)
        seed = design_seed(design)
    except (reliacode.CodebookError, CodingError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    variables = coding_columns(codebook)
    names = {j.key: j.name for j in load_journals(paths.journals)}
    samples = [args.sample] if args.sample else ["pilot", "gold"]
    for name in samples:
        path = paths.interim / "coding" / f"{name}_{args.version}.csv"
        if path.exists():
            filled = coded_cells(path, variables)
            if filled:
                print(f"error: {path} holds {filled} codes; move it away first", file=sys.stderr)
                return EXIT_INPUT
            if not args.force:
                print(f"error: {path} exists; pass --force to rewrite it", file=sys.stderr)
                return EXIT_INPUT
        rows = coding_sheet(
            table,
            design,
            sample=name,
            variables=variables,
            codebook_label=label(codebook),
            journal_names=names,
            seed=seed,
        )
        write_rows(path, rows, sheet_columns(variables), overwrite=True)
        print(f"wrote {path}: {len(rows)} works, codebook {label(codebook)}")
    return 0


def cmd_coding_sheet(args: argparse.Namespace, paths: Paths) -> int:
    """Write a coder's xlsx sheet from the blank CSV sheet: the same rows in the same order,
    with dropdowns, the method flags at "absent", and the journal, year and bookkeeping
    columns hidden."""
    _version(args, paths)
    import reliacode

    from commatlas.codebook import coding_columns, label
    from commatlas.coding import CODER_RE, CodingError, coded_cells, read_sheet, write_xlsx

    coder = args.coder.upper()
    if not CODER_RE.match(coder):
        print(
            f"error: --coder takes 2 to 4 letters (initials), not {args.coder!r}", file=sys.stderr
        )
        return EXIT_INPUT
    coding = paths.interim / "coding"
    source = coding / f"{args.sample}_{args.version}.csv"
    target = coding / f"{args.sample}_{args.version}_{coder}.xlsx"
    try:
        codebook = _codebook(args)
        rows = read_sheet(source)
    except (reliacode.CodebookError, CodingError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    variables, current = coding_columns(codebook), label(codebook)
    labels = sorted({r.get("codebook", "") for r in rows})
    if labels != [current]:
        print(
            f"error: {source.name} was written under {', '.join(labels) or 'no codebook'}, not "
            f"{current}; rewrite it first with `commatlas coding csv --force`",
            file=sys.stderr,
        )
        return EXIT_INPUT
    filled = coded_cells(source, variables)
    if filled:
        print(
            f"error: {source} holds {filled} codes; a coder's sheet starts blank", file=sys.stderr
        )
        return EXIT_INPUT
    if target.exists():
        filled = coded_cells(target, variables)
        if filled:
            print(f"error: {target} holds {filled} codes; move it away first", file=sys.stderr)
            return EXIT_INPUT
        if not args.force:
            print(f"error: {target} exists; pass --force to rewrite it", file=sys.stderr)
            return EXIT_INPUT
    write_xlsx(target, rows, codebook, coder=coder, sample=args.sample, codebook_label=current)
    print(
        f"wrote {target}: {len(rows)} works, in the order of {source.name}, for coder {coder}; "
        f"codebook {current}"
    )
    return 0


def cmd_coding_check(args: argparse.Namespace, paths: Paths) -> int:
    """Check a returned coding sheet (.xlsx or .csv) against the design file and the codebook.
    Problems are printed by work id and variable; titles, abstracts and notes never are."""
    _version(args, paths)
    import reliacode

    from commatlas.codebook import coding_columns, label
    from commatlas.coding import CodingError, check_rows, read_design, read_sheet

    path = Path(args.file)
    design_path = (
        Path(args.design) if args.design else paths.data / "gold" / f"samples_{args.version}.csv"
    )
    try:
        codebook = _codebook(args)
        rows = read_sheet(path)
        design = read_design(design_path)
    except (reliacode.CodebookError, CodingError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    result = check_rows(
        rows, design, codebook, codebook_label=label(codebook), complete=args.complete
    )
    coders = ", ".join(c for c in result.coders if c) or "none"
    print(
        f"{path.name}: {result.rows} rows, sample {result.sample or 'unknown'} "
        f"({result.expected} works in the design), coder {coders}"
    )
    marked = sum(result.cannot_code.values())
    if marked:
        reasons = ", ".join(f"{k} {n}" for k, n in sorted(result.cannot_code.items()))
        print(f"cannot code: {marked} row{'' if marked == 1 else 's'} ({reasons})")
        if result.cannot_code_from_notes:
            print(
                f"  {result.cannot_code_from_notes} of them read from the note: the sheet has no "
                "cannot_code column, and the row is blank with a note that the work is not in "
                "English"
            )
    cells = (result.rows - marked) * len(coding_columns(codebook))
    blank = sum(result.not_coded.values())
    if blank:
        print(f"not coded: {blank} of {cells} cells")
        for name, n in result.not_coded.items():
            print(f"  {name:<36}{n:>5}")
    else:
        print(f"coded: all {cells} cells")
    if result.problems:
        print(f"{len(result.problems)} problems:")
        for problem in result.problems:
            print(f"  {problem}")
        return 1
    print("no problems")
    return 0


def cmd_coding_agree(args: argparse.Namespace, paths: Paths) -> int:
    """Agreement between two coders' sheets of one sample, with reliacode's figures (see
    ``commatlas.agreement``): a tracked JSON of ids, codes and counts, a printed summary, and
    the coders' discussion workbook in data/interim/coding/ (gitignored, with titles and
    abstracts). Nothing is printed but ids, codes and counts.

    The JSON also holds the weighted percent agreement, each coder's code distributions, the
    spread of differences over works, an earlier record beside this one (``--beside``) and the
    order check (``--blocks``). ``--blind`` writes no work id and no workbook, for the time
    before the coders may see where they differ."""
    import hashlib

    import reliacode

    from commatlas.agreement import (
        beside,
        blind_record,
        code_distributions,
        compare,
        difference_spread,
        extra_lines,
        summary_lines,
        weighted_agreement,
        write_differences,
    )
    from commatlas.codebook import label
    from commatlas.coding import CodingError, check_rows, read_design, read_sheet
    from commatlas.order_effects import order_check
    from commatlas.order_effects import summary_lines as order_lines

    version = _version(args, paths)
    files = [Path(args.coder_1), Path(args.coder_2)]
    try:
        codebook = _codebook(args)
        sheets = [read_sheet(f) for f in files]
        design = read_design(paths.data / "gold" / f"samples_{version}.csv")
        earlier = json.loads(Path(args.beside).read_text(encoding="utf-8")) if args.beside else None
    except (reliacode.CodebookError, CodingError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    current = label(codebook)
    checks = [check_rows(rows, design, codebook, codebook_label=current) for rows in sheets]
    if len({c.sample for c in checks}) != 1 or not checks[0].sample:
        print("error: the two sheets are not of one sample of the design", file=sys.stderr)
        return EXIT_INPUT
    sample = checks[0].sample
    for name, c in zip(("coder_1", "coder_2"), checks, strict=True):
        if c.problems:
            print(
                f"note: {name}'s sheet has {len(c.problems)} problems in `coding check`; a value "
                "that is not a code counts as missing"
            )
    hashes = [hashlib.sha256(f.read_bytes()).hexdigest() for f in files]
    result = compare(
        sheets[0],
        sheets[1],
        codebook,
        sample=sample,
        codebook_label=current,
        hashes=hashes,
        resamples=args.resamples,
        seed=args.seed,
    )
    for name, digest in zip(("coder_1", "coder_2"), hashes, strict=True):
        print(f"{name}: sheet sha256 {digest[:12]}…")
    ids = [[r["id"] for r in s if r.get("id")] for s in sheets]
    record = {
        "design": f"samples_{version}.csv",
        **result.to_dict(),
        "sheets_same_ids": set(ids[0]) == set(ids[1]),
        "sheets_same_order": ids[0] == ids[1],
    }
    sampled = [r for r in design if r.get("sample") == sample]
    record["weighted"] = weighted_agreement(
        sheets[0],
        sheets[1],
        result,
        codebook,
        sampled,
        resamples=args.resamples,
        seed=args.seed,
    )
    record["distributions"] = code_distributions(sheets[0], sheets[1], result, codebook)
    record["spread"] = difference_spread(sheets[0], sheets[1], result)
    if earlier is not None:
        record["beside"] = beside(earlier, record)
    if args.blocks:
        record["order"] = order_check(
            sheets[0],
            sheets[1],
            codebook,
            blocks=args.blocks,
            resamples=args.resamples,
            permutations=args.permutations,
            seed=args.seed,
        )
    if args.blind:
        blind_record(record)
    for line in summary_lines(result, blind=args.blind):
        print(line)
    for line in extra_lines(record):
        print(line)
    if "order" in record:
        for line in order_lines(record["order"]):
            print(line)
    out = Path(args.json) if args.json else paths.results / f"{sample}_{version}_agreement.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    kind = "codes and counts, no work id" if args.blind else "ids, codes and counts"
    print(f"wrote {out} ({kind})")
    if args.no_differences or args.blind:
        if args.blind:
            print("blind: no work id is written and no discussion workbook is made")
        return 0
    coding = paths.interim / "coding"
    target = (
        Path(args.differences)
        if args.differences
        else coding / f"{sample}_{version}_differences.xlsx"
    )
    if target.exists() and not args.force:
        print(
            f"error: {target} exists and may hold the coders' notes; pass --force to replace it",
            file=sys.stderr,
        )
        return EXIT_INPUT
    try:
        master = read_sheet(coding / f"{sample}_{version}.csv")
    except (CodingError, OSError) as exc:
        print(
            f"error: the sample's CSV sheet, for the titles and abstracts: {exc}", file=sys.stderr
        )
        return EXIT_INPUT
    texts = {r["id"]: (r.get("title", ""), r.get("abstract", "")) for r in master}
    n = write_differences(target, result, texts, codebook)
    print(
        f"wrote {target}: {n} rows on {len({d['id'] for d in result.differences})} works, and "
        f"{len(result.agreed_ids)} works agreed on everything"
    )
    return 0


def _two_sheets(
    args: argparse.Namespace, paths: Paths, files: Sequence[Path], version: str
) -> tuple[Any, list[list[dict[str, str]]], str]:
    """The codebook and two coders' returned sheets of one sample of the design, checked as
    `coding check --complete` checks them. Raises ValueError when they are not."""
    from commatlas.codebook import label
    from commatlas.coding import check_rows, read_design, read_sheet

    codebook = _codebook(args)
    sheets = [read_sheet(f) for f in files]
    design = read_design(paths.data / "gold" / f"samples_{version}.csv")
    current = label(codebook)
    checks = [
        check_rows(rows, design, codebook, codebook_label=current, complete=True) for rows in sheets
    ]
    sample = checks[0].sample
    if not sample or checks[1].sample != sample:
        raise ValueError("the two sheets are not of one sample of the design")
    problems = sum(len(c.problems) for c in checks)
    if problems:
        raise ValueError(
            f"the sheets have {problems} problems in `coding check --complete`; fix them first"
        )
    return codebook, sheets, sample


def cmd_coding_gold_standard(args: argparse.Namespace, paths: Paths) -> int:
    """The gold standard for scoring model tags: the cells on which the two coders agree, in
    reliacode's long form (coder "gold"), in data/interim/gold/ (gitignored). One CSV holds the
    codebook variables and one the topics as a set; a JSON beside them holds counts only.
    Nothing is printed but counts."""
    import hashlib
    from datetime import datetime, timezone

    import reliacode

    from commatlas.agreement import (
        GOLD_COLUMNS,
        GOLD_RULE,
        agreed_cells,
        agreed_counts,
        topic_codebook,
    )
    from commatlas.codebook import label
    from commatlas.coding import CodingError
    from commatlas.sample import write_rows

    version = _version(args, paths)
    files = [Path(args.coder_1), Path(args.coder_2)]
    try:
        codebook, sheets, sample = _two_sheets(args, paths, files, version)
    except (reliacode.CodebookError, CodingError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    current = label(codebook)
    folder = Path(args.out_dir) if args.out_dir else paths.interim / "gold"
    stem = f"{sample}_{version}_agreed"
    targets = [folder / f"{stem}.csv", folder / f"{stem}_topics.csv", folder / f"{stem}.json"]
    if any(t.exists() for t in targets) and not args.force:
        print(f"error: {targets[0]} exists; pass --force to write it again", file=sys.stderr)
        return EXIT_INPUT
    cells, topics, pairing = agreed_cells(sheets[0], sheets[1], codebook)
    folder.mkdir(parents=True, exist_ok=True)
    write_rows(targets[0], cells, GOLD_COLUMNS, overwrite=args.force)
    write_rows(targets[1], topics, GOLD_COLUMNS, overwrite=args.force)
    # Both files must read back as reliacode codes, every value checked.
    reliacode.read_codes(codebook, targets[0])
    reliacode.read_codes(topic_codebook(codebook.variables[0].codes), targets[1])
    counts, topic_counts = agreed_counts(cells), agreed_counts(topics)
    reasons = Counter(item["reason"] for item in pairing.left_out)
    record = {
        "sample": sample,
        "design": f"samples_{version}.csv",
        "codebook": current,
        "sheets_sha256": [hashlib.sha256(f.read_bytes()).hexdigest() for f in files],
        "works": len(pairing.works),
        "left_out": {"works": len(pairing.left_out), "by_reason": dict(sorted(reasons.items()))},
        "rule": GOLD_RULE,
        "files": [t.name for t in targets[:2]],
        "variables": counts,
        "topics": topic_counts,
        "written_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    targets[2].write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"sample {sample}: {len(pairing.works)} works coded by both coders; ids and codes only")
    print(f"  {'variable':<36}{'agreed':>7}{'differ':>7}")
    for c in [*counts, *topic_counts]:
        print(f"  {c['variable']:<36}{c['agreed']:>7}{c['differ']:>7}")
    for target in targets:
        print(f"wrote {target}")
    return 0


def cmd_coding_recheck(args: argparse.Namespace, paths: Paths) -> int:
    """Make the blind recheck copies (see ``commatlas.recheck``): a tracked design file of ids,
    seed and orders, and one blank xlsx per coder in data/interim/coding/recheck/, from the
    sample's CSV sheet. A copy that holds any code is never replaced."""
    version = _version(args, paths)
    import reliacode

    from commatlas.codebook import coding_columns, label
    from commatlas.coding import (
        CodingError,
        check_rows,
        coded_cells,
        read_design,
        read_sheet,
        write_xlsx,
    )
    from commatlas.recheck import (
        DESIGN_COLUMNS,
        SAMPLE,
        about_lines,
        design_rows,
        draw,
        eligible,
        sheet_coder,
        sheet_name,
    )
    from commatlas.sample import write_rows

    files = [Path(args.coder_1), Path(args.coder_2)]
    try:
        codebook = _codebook(args)
        sheets = [read_sheet(f) for f in files]
        design = read_design(paths.data / "gold" / f"samples_{version}.csv")
    except (reliacode.CodebookError, CodingError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    current, variables = label(codebook), coding_columns(codebook)
    checks = [
        check_rows(rows, design, codebook, codebook_label=current, complete=True) for rows in sheets
    ]
    sample = checks[0].sample
    if not sample or checks[1].sample != sample:
        print("error: the two sheets are not of one sample of the design", file=sys.stderr)
        return EXIT_INPUT
    try:
        initials = [sheet_coder(c) for c in checks]
    except CodingError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    if initials[0] == initials[1]:
        print("error: the two sheets name the same coder", file=sys.stderr)
        return EXIT_INPUT
    source = f"{sample}_{version}"
    design_path = paths.data / "gold" / f"recheck_{source}.csv"
    folder = paths.interim / "coding" / "recheck"
    targets = [folder / sheet_name(args.not_before, source, i) for i in initials]
    if design_path.exists() and not args.force:
        print(f"error: {design_path} exists; pass --force to draw again", file=sys.stderr)
        return EXIT_INPUT
    for target in targets:
        if target.exists():
            filled = coded_cells(target, variables)
            if filled:
                print(
                    f"error: a recheck copy holds {filled} codes; move it away first",
                    file=sys.stderr,
                )
                return EXIT_INPUT
            if not args.force:
                print("error: a recheck copy exists; pass --force to rewrite it", file=sys.stderr)
                return EXIT_INPUT
    try:
        master = read_sheet(paths.interim / "coding" / f"{source}.csv")
    except (CodingError, OSError) as exc:
        print(
            f"error: the sample's CSV sheet, for the titles and abstracts: {exc}", file=sys.stderr
        )
        return EXIT_INPUT
    if sorted({r.get("codebook", "") for r in master}) != [current] or coded_cells(
        paths.interim / "coding" / f"{source}.csv", variables
    ):
        print(
            f"error: {source}.csv is not a blank sheet under {current}; rewrite it first with "
            "`commatlas coding csv --force`",
            file=sys.stderr,
        )
        return EXIT_INPUT
    pool = eligible(sheets[0], sheets[1], checks, variables)
    try:
        works, orders = draw(pool, args.n, args.seed)
    except CodingError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    by_id = {r["id"]: r for r in master}
    rows = design_rows(works, orders, source=source, seed=args.seed, not_before=args.not_before)
    write_rows(design_path, rows, DESIGN_COLUMNS, overwrite=True)
    print(
        f"eligible: {len(pool)} works coded by both coders with no problem in either sheet; "
        f"drew {len(works)} with seed {args.seed}"
    )
    print(f"wrote {design_path} (ids, seed and each coder's order)")
    for name, coder, order, target in zip(
        ("coder_1", "coder_2"), initials, orders, targets, strict=True
    ):
        write_xlsx(
            target,
            [by_id[w] for w in order],
            codebook,
            coder=coder,
            sample=f"{SAMPLE} of {sample} {version}",
            codebook_label=current,
            about_lines=about_lines(len(order), args.not_before),
        )
        print(f"wrote {name}'s recheck copy, {target.parent}/{target.name.rsplit('_', 1)[0]}_…")
    print(f"  not to be opened before {args.not_before}; codebook {current}")
    return 0


def cmd_coding_recheck_score(args: argparse.Namespace, paths: Paths) -> int:
    """Score one coder's recheck: the gold sheet (first pass) against the recheck copy (second
    pass) on the recheck works; a tracked JSON of figures and counts, no work id."""
    import reliacode

    from commatlas.codebook import label
    from commatlas.coding import CodingError, check_rows, read_design, read_sheet
    from commatlas.recheck import coder_order, score, sheet_coder, summary_lines

    design_path = (
        Path(args.design)
        if args.design
        else paths.data / "gold" / f"recheck_gold_{newest_design(paths)}.csv"
    )
    try:
        codebook = _codebook(args)
        first, second = read_sheet(Path(args.gold_sheet)), read_sheet(Path(args.recheck_sheet))
        design = read_design(design_path)
    except (reliacode.CodebookError, CodingError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    current = label(codebook)
    ids = {r["id"] for r in design}
    check_2 = check_rows(second, design, codebook, codebook_label=current, complete=True)
    first_rows = [r for r in first if r.get("id") in ids]
    check_1 = check_rows(first_rows, design, codebook, codebook_label=current, complete=True)
    try:
        coders = {sheet_coder(check_1), sheet_coder(check_2)}
    except CodingError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    if len(coders) != 1:
        print(
            "error: the two sheets name different coders; a recheck is one coder's", file=sys.stderr
        )
        return EXIT_INPUT
    if [r["id"] for r in second] != coder_order(design, args.coder):
        print(
            f"error: the recheck copy's order is not {args.coder}'s order in {design_path.name}",
            file=sys.stderr,
        )
        return EXIT_INPUT
    for name, check in (("gold sheet", check_1), ("recheck copy", check_2)):
        if check.problems:
            print(f"note: the {name} has {len(check.problems)} problems in `coding check`:")
            for problem in check.problems:
                print(f"  {problem}")
    result = score(
        first,
        second,
        design,
        codebook,
        coder=args.coder,
        codebook_label=current,
        resamples=args.resamples,
        seed=args.seed,
    )
    for line in summary_lines(result):
        print(line)
    out = Path(args.json) if args.json else paths.results / f"{design_path.stem}_{args.coder}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out} (figures and counts, no work id)")
    return 0


def cmd_coding_consensus(args: argparse.Namespace, paths: Paths) -> int:
    """The coders' agreed codes from a filled discussion workbook, as a tracked CSV of ids and
    codes. With both sheets, each work's full consensus row is checked against the
    cross-variable rules. Never prints a title, an abstract or the coders' text."""
    import reliacode

    from commatlas.agreement import CONSENSUS_COLUMNS, consensus_rows, read_consensus
    from commatlas.coding import CodingError, read_sheet, rule_problems
    from commatlas.sample import write_rows

    path = Path(args.workbook)
    try:
        codebook = _codebook(args)
        agreed, problems = read_consensus(path, codebook)
    except (reliacode.CodebookError, OSError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    works = sorted({a["id"] for a in agreed})
    print(f"{path.name}: {len(agreed)} agreed codes on {len(works)} works")
    if args.sheets:
        try:
            sheets = [read_sheet(Path(f)) for f in args.sheets]
        except (CodingError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_INPUT
        variables = [v.name for v in codebook.variables]
        codes = {v.name: set(v.codes) for v in codebook.variables}
        full, missing = consensus_rows(agreed, sheets[0], sheets[1], variables)
        problems += missing
        for wid, row in sorted(full.items()):
            valid = {v: c for v, c in row.items() if c in codes[v]}
            problems += [f"{wid} {v}: {m}" for v, m in rule_problems(valid)]
        print(f"  the full consensus rows of {len(full)} works checked against the rules")
    out = (
        Path(args.out)
        if args.out
        else paths.results / f"{path.stem.removesuffix('_differences')}_consensus.csv"
    )
    write_rows(out, agreed, CONSENSUS_COLUMNS, overwrite=True)
    print(f"wrote {out} (ids and codes)")
    if problems:
        print(f"{len(problems)} problems:")
        for problem in problems:
            print(f"  {problem}")
        return 1
    print("no problems")
    return 0


def cmd_coding_guide(args: argparse.Namespace, paths: Paths) -> int:
    """Write the coder guide, docs/share/coder-guide.html, and print it to PDF with headless
    Chrome when one is installed."""
    import subprocess

    import reliacode

    from commatlas.codebook import label
    from commatlas.coding import CodingError, find_chrome, guide_html, print_pdf

    try:
        codebook = _codebook(args)
    except (reliacode.CodebookError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    out = Path(args.out) if args.out else Path("docs/share/coder-guide.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    page = guide_html(
        codebook, codebook_label=label(codebook), generated_on=f"{utc_now():%Y-%m-%d}"
    )
    out.write_text(page, encoding="utf-8")
    print(f"wrote {out} (codebook {label(codebook)})")
    if args.no_pdf:
        return 0
    chrome = find_chrome()
    if chrome is None:
        print("note: no Chrome or Chromium found, so no PDF was printed")
        return 0
    pdf = out.with_suffix(".pdf")
    try:
        print_pdf(out, pdf, chrome)
    except (subprocess.SubprocessError, CodingError, OSError) as exc:
        print(f"error: printing the PDF failed: {exc}", file=sys.stderr)
        return EXIT_INPUT
    print(f"wrote {pdf} ({pdf.stat().st_size:,} bytes) with headless Chrome")
    return 0


def cmd_language_check(args: argparse.Namespace, paths: Paths) -> int:
    """The weighted share of wrongly declared languages, from the filled sample."""
    from commatlas.sample import language_error_rate

    path = Path(args.sample) if args.sample else paths.interim / "language_check.csv"
    result = language_error_rate(path)
    if not result["checked"]:
        print(f"{path}: no manual checks yet (manual_language is empty)")
        return 0

    def pct(x: float | None) -> str:
        return "n/a" if x is None else f"{x:.2%}"

    print(f"{path}: {result['checked']} checked, {result['errors']} declared wrongly")
    print(
        f"  weighted error rate: {pct(result['weighted_error_rate'])} overall; English "
        f"{pct(result['weighted_error_rate_english'])}; other languages "
        f"{pct(result['weighted_error_rate_other_languages'])} (few checks per stratum: rough)"
    )
    for name, st in result["strata"].items():
        print(f"  {name:<14}{st['size']:>8} works  {st['errors']}/{st['checked']} wrong")
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


LANGUAGE_COLUMNS = [
    "id",
    "type",
    "language",
    "has_abstract",
    "journal_tag_scope",
    "excluded",
    "publication_year",
    "journal_key",
    "journal_sjr_quartile",
]


def _in_language_scope(r: dict[str, Any]) -> bool:
    """The works the language check reads: articles and reviews with an abstract, in a journal
    in the tagging scope, not excluded."""
    return (
        r["type"] in ("article", "review")
        and r["journal_tag_scope"] == "yes"
        and bool(r["has_abstract"])
        and not r["excluded"]
    )


def cmd_language_calibrate(args: argparse.Namespace, paths: Paths) -> int:
    """Run both methods on the hand-checked language sample and compare them with the manual
    languages: ids, codes and numbers only. For fixing the thresholds before the batch."""
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    from commatlas.language import EN, MethodB, check, settings
    from commatlas.sample import pa_strings

    sample = Path(args.sample) if args.sample else paths.interim / "language_check.csv"
    table = Path(args.table) if args.table else paths.interim / "works.parquet"
    with sample.open(newline="", encoding="utf-8") as handle:
        checked = [
            {k: r.get(k, "") for k in ("id", "declared_language", "manual_language")}
            for r in csv.DictReader(handle)
            if (r.get("manual_language") or "").strip()
        ]
    t = pq.read_table(table, columns=["id", "abstract"])
    t = t.filter(pc.is_in(t["id"], pa_strings([r["id"] for r in checked])))
    abstracts = {r["id"]: r["abstract"] for r in t.to_pylist() if r["abstract"]}
    method_b = MethodB()
    rows = []
    for r in checked:
        text = abstracts.get(r["id"])
        manual = r["manual_language"].strip().lower()
        row = {**r, "manual_is_english": manual == EN}
        if text:
            res = check(text, method_b)
            row.update(
                status=res.status,
                words=res.words,
                english_share=round(res.english_share, 3),
                method_b_language=res.b_language,
                method_b_english=round(res.b_english, 3),
            )
        else:
            row["status"] = "no_abstract"
        rows.append(row)
    print(f"{sample.name}: {len(rows)} works checked by hand; {len(abstracts)} with an abstract")
    head = f"{'id':<13}{'declared':>9}{'manual':>7}{'words':>6}{'share':>7}{'B':>5}{'P(en)':>7}"
    print(f"  {head}  status")
    for r in rows:
        if r["status"] == "no_abstract":
            print(
                f"  {r['id']:<13}{r['declared_language']:>9}{r['manual_language']:>7}  no abstract"
            )
            continue
        print(
            f"  {r['id']:<13}{r['declared_language']:>9}{r['manual_language']:>7}{r['words']:>6}"
            f"{r['english_share']:>7.3f}{r['method_b_language']:>5}{r['method_b_english']:>7.3f}"
            f"  {r['status']}"
        )
    table_counts = Counter(
        ("manual en" if r["manual_is_english"] else "manual other", r["status"]) for r in rows
    )
    print("  counts:")
    for (manual, status), n in sorted(table_counts.items()):
        print(f"    {manual:<13}{status:<18}{n:>4}")
    out = Path(args.json) if args.json else paths.results / "language_calibration.json"
    record = {
        "settings": settings(),
        "sample": sample.name,
        "works": len(rows),
        "counts": [
            {"manual": m, "status": s, "works": n} for (m, s), n in sorted(table_counts.items())
        ],
        "works_checked": rows,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out} (ids, codes and numbers)")
    return 0


def cmd_language_detect(args: argparse.Namespace, paths: Paths) -> int:
    """The language check over every in-scope article and review with an abstract.

    Writes the per-work results (gitignored, no text), the tracked list of works whose
    language changes across the English line (``data/language_changes.csv``), and tracked
    JSONs of counts and of the naming rule. Prints counts only."""
    import time

    import pyarrow as pa
    import pyarrow.parquet as pq

    from commatlas.language import (
        EN,
        STATUSES,
        MethodB,
        change_rows,
        check,
        known_languages,
        naming_record,
        settings,
        tag_language,
        write_changes,
    )
    from commatlas.sample import decade

    table = Path(args.table) if args.table else paths.interim / "works.parquet"
    out = Path(args.out) if args.out else paths.interim / "language_results.parquet"
    changes_path = Path(args.changes) if args.changes else paths.data / "language_changes.csv"
    summary_path = Path(args.json) if args.json else paths.results / "language_check.json"
    names_path = paths.results / "language_names.json"
    method_b = MethodB()
    names = {j.key: j.name for j in load_journals(paths.journals)}
    started, clock = utc_now(), time.perf_counter()
    rows: list[dict[str, Any]] = []
    source = pq.ParquetFile(table)
    for batch in source.iter_batches(columns=[*LANGUAGE_COLUMNS, "abstract"], batch_size=5000):
        for r in batch.to_pylist():
            if not _in_language_scope(r):
                continue
            res = check(r["abstract"], method_b)
            rows.append(
                {
                    "id": r["id"],
                    "declared_language": r["language"],
                    "status": res.status,
                    "detected_language": res.detected or None,
                    "words": res.words,
                    "english_share": round(res.english_share, 4),
                    "method_b_language": res.b_language or None,
                    "method_b_english": round(res.b_english, 4),
                    "tag_language": None,  # named below, once the declared counts are known
                    "journal_key": r["journal_key"],
                    "decade": decade(r["publication_year"]),
                    "quartile_group": r["journal_sjr_quartile"] or "none",
                }
            )
            if len(rows) % args.progress == 0:
                print(
                    f"  {len(rows):,} works checked, {time.perf_counter() - clock:.0f} s",
                    flush=True,
                )
    seconds = time.perf_counter() - clock
    known = known_languages(r["declared_language"] for r in rows)
    for r in rows:
        r["tag_language"] = tag_language(
            r["declared_language"], r["status"], r["detected_language"], known=known
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows), out, compression="zstd")

    def group(declared: str | None) -> str:
        return "en" if declared == EN else ("none" if not declared else "other")

    def move(r: dict[str, Any]) -> str:
        if r["tag_language"] == r["declared_language"] or (
            not r["tag_language"] and not r["declared_language"]
        ):
            return ""
        return "leaves" if r["declared_language"] == EN else "joins"

    changes = change_rows(rows)
    write_changes(changes_path, changes)
    names = naming_record(rows, known)
    names_path.parent.mkdir(parents=True, exist_ok=True)
    names_path.write_text(json.dumps(names, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    by_status = Counter((group(r["declared_language"]), r["status"]) for r in rows)
    moves = Counter(move(r) for r in rows if move(r))
    unsure = [s for s in STATUSES if s.startswith("unsure")]

    def tally(selected: list[dict[str, Any]]) -> dict[str, int]:
        c = Counter(move(r) or "" for r in selected)
        s = Counter(r["status"] for r in selected)
        return {
            "works": len(selected),
            "declared_en_detected_not_en": c["leaves"],
            "declared_other_detected_en": c["joins"],
            **{s_: s[s_] for s_ in unsure},
        }

    by_decade: dict[str, list[dict[str, Any]]] = {}
    by_journal: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_decade.setdefault(str(r["decade"]), []).append(r)
        by_journal.setdefault(r["journal_key"], []).append(r)
    top = sorted(
        by_journal.items(),
        key=lambda kv: (-sum(1 for r in kv[1] if move(r)), names.get(kv[0], kv[0])),
    )[:10]
    before = Counter(
        f"{r['quartile_group']}/{r['decade']}" for r in rows if r["declared_language"] == EN
    )
    after = Counter(f"{r['quartile_group']}/{r['decade']}" for r in rows if r["tag_language"] == EN)
    design_moves = {}
    version = newest_design(paths)
    design_path = paths.data / "gold" / f"samples_{version}.csv"
    if design_path.is_file():
        tag_of = {r["id"]: r["tag_language"] for r in rows}
        with design_path.open(newline="", encoding="utf-8") as handle:
            for d in csv.DictReader(handle):
                key = f"{d['sample']}_{version}"
                entry = design_moves.setdefault(key, {"works": 0, "leave_the_population": 0})
                entry["works"] += 1
                entry["leave_the_population"] += tag_of.get(d["id"]) != EN
    record = {
        "settings": settings(),
        "run": {
            "started_utc": f"{started:%Y-%m-%dT%H:%M:%SZ}",
            "seconds": round(seconds, 1),
            "table": table.name,
            "scope": "articles and reviews with an abstract, in the tagging scope, not excluded",
        },
        "works_checked": len(rows),
        "status_by_declared": {
            g: {s: by_status[(g, s)] for s in STATUSES} for g in ("en", "other", "none")
        },
        "changes": {
            "declared_en_detected_not_en": moves["leaves"],
            "declared_other_detected_en": moves["joins"],
        },
        "by_decade": {d: tally(v) for d, v in sorted(by_decade.items())},
        "top_journals_by_changes": [
            {"journal": names.get(k, k), "issn_l": k, **tally(v)} for k, v in top
        ],
        "population": {
            "declared_english": sum(before.values()),
            "with_the_check": sum(after.values()),
        },
        "samples": design_moves,
    }
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    rate = len(rows) / max(seconds, 1e-9)
    print(f"{table.name}: {len(rows):,} works checked in {seconds:.0f} s ({rate:,.0f} per second)")
    for g in ("en", "other", "none"):
        counts = ", ".join(f"{s} {by_status[(g, s)]:,}" for s in STATUSES)
        print(f"  declared {g}: {counts}")
    print(
        f"  changes: declared English, detected not English {moves['leaves']:,}; declared "
        f"another language or none, detected English {moves['joins']:,}"
    )
    print("  population (in-scope articles and reviews with an abstract, in English):")
    print(f"    declared English {sum(before.values()):,}; with the check {sum(after.values()):,}")
    print(f"    {'cell':<12}{'declared':>10}{'checked':>10}")
    for cell in sorted(set(before) | set(after)):
        print(f"    {cell:<12}{before[cell]:>10,}{after[cell]:>10,}")
    for key, entry in design_moves.items():
        leave, works = entry["leave_the_population"], entry["works"]
        print(f"  {key}: {leave} of {works} works leave the population")
    _print_names(names)
    print(
        f"wrote {out} (no text), {changes_path} ({len(changes):,} works), {summary_path} and "
        f"{names_path}"
    )
    return 0


def _print_names(names: dict[str, Any]) -> None:
    leaves = names["declared_en_detected_not_en"]
    print(
        f"  names: {len(names['known_languages'])} languages declared for at least "
        f"{names['min_declared']} works of the scope ({', '.join(names['known_languages'])})"
    )
    print(
        f"    declared English, detected not English {leaves['works']:,}: {leaves['named']:,} "
        f"named, {leaves['und']:,} und"
    )
    print(f"    named: {leaves['named_by_language']}")
    print(f"    und, by the library's guess: {leaves['und_by_library_language']}")


#: The per-work results the naming rule reads: ids, codes and numbers, no text.
RESULT_COLUMNS = [
    "id",
    "declared_language",
    "status",
    "detected_language",
    "method_b_language",
    "english_share",
    "method_b_english",
]


def cmd_language_names(args: argparse.Namespace, paths: Paths) -> int:
    """Name the detected languages by the corpus rule, from the check's per-work results,
    without running the check again. The works on either side of the English line must stay
    those of the changes file; with ``--write`` it rewrites that file, adding the library's
    guess, and writes ``results/language_names.json``."""
    import pyarrow.parquet as pq

    from commatlas.language import (
        LanguageError,
        change_rows,
        known_languages,
        naming_record,
        read_changes,
        tag_language,
        write_changes,
    )

    results = Path(args.results) if args.results else paths.interim / "language_results.parquet"
    changes_path = Path(args.changes) if args.changes else paths.data / "language_changes.csv"
    names_path = Path(args.json) if args.json else paths.results / "language_names.json"
    try:
        rows = pq.read_table(results, columns=RESULT_COLUMNS).to_pylist()
        before = {r["work_id"]: r for r in read_changes(changes_path)}
    except (LanguageError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    known = known_languages(r["declared_language"] for r in rows)
    for r in rows:
        r["tag_language"] = tag_language(
            r["declared_language"], r["status"], r["detected_language"], known=known
        )
        if r["id"] in before:
            r["method_version"] = before[r["id"]]["method_version"]
    changes = change_rows(rows)
    after = {r["work_id"]: r for r in changes}
    keys = ("declared_language", "status")
    differ = sorted(
        set(before) ^ set(after)
        | {w for w in set(before) & set(after) if any(before[w][k] != after[w][k] for k in keys)}
    )
    if differ:
        print(
            f"error: {len(differ)} works differ from {changes_path.name} on the English line "
            f"(for example {', '.join(differ[:3])}); the naming rule must not move a work",
            file=sys.stderr,
        )
        return EXIT_INPUT
    renamed = sum(before[w]["detected_language"] != after[w]["detected_language"] for w in after)
    names = naming_record(rows, known)
    print(
        f"{results.name}: {len(rows):,} works; {changes_path.name}: {len(changes):,} works, the "
        f"same on the English line; {renamed:,} detected languages renamed"
    )
    _print_names(names)
    if not args.write:
        print("nothing written (pass --write)")
        return 0
    write_changes(changes_path, changes)
    names_path.parent.mkdir(parents=True, exist_ok=True)
    names_path.write_text(json.dumps(names, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {changes_path} ({len(changes):,} works, ids and codes) and {names_path}")
    return 0


def cmd_language_glance(args: argparse.Namespace, paths: Paths) -> int:
    """A seeded sample of works whose language the check changed, with their titles and
    abstracts, for the maintainer to look at (gitignored). Prints counts only."""
    import random

    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    from commatlas.language import EN
    from commatlas.sample import pa_strings

    results = Path(args.results) if args.results else paths.interim / "language_results.parquet"
    table = Path(args.table) if args.table else paths.interim / "works.parquet"
    out = Path(args.out) if args.out else paths.interim / "language_glance.xlsx"
    if out.exists() and not args.force:
        print(
            f"error: {out} exists and may hold answers; pass --force to replace it", file=sys.stderr
        )
        return EXIT_INPUT
    r = pq.read_table(results, columns=["id", "declared_language", "tag_language"]).to_pylist()
    leaves = sorted(x["id"] for x in r if x["declared_language"] == EN and x["tag_language"] != EN)
    joins = sorted(x["id"] for x in r if x["declared_language"] != EN and x["tag_language"] == EN)
    rng = random.Random(args.seed)
    half = args.n // 2
    take_l = min(len(leaves), max(half, args.n - len(joins)))
    take_j = min(len(joins), args.n - take_l)
    picked = sorted(rng.sample(leaves, take_l)) + sorted(rng.sample(joins, take_j))
    lang = {x["id"]: x for x in r}
    t = pq.read_table(table, columns=["id", "title", "abstract"])
    texts = {x["id"]: x for x in t.filter(pc.is_in(t["id"], pa_strings(picked))).to_pylist()}
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    ws = wb.active
    ws.title = "glance"
    columns = [
        "id",
        "title",
        "abstract",
        "declared",
        "detected",
        "is the detected language right? yes / no",
    ]
    ws.append(columns)
    for wid in picked:
        ws.append(
            [
                wid,
                texts.get(wid, {}).get("title") or "",
                texts.get(wid, {}).get("abstract") or "",
                lang[wid]["declared_language"] or "none",
                lang[wid]["tag_language"] or "none",
                "",
            ]
        )
    for j, width in enumerate([13, 40, 90, 10, 10, 22], start=1):
        ws.column_dimensions[chr(64 + j)].width = width
        head = ws.cell(row=1, column=j)
        head.font, head.fill = Font(bold=True), PatternFill("solid", fgColor="DDDDDD")
        head.alignment = Alignment(wrap_text=True, vertical="top")
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(vertical="top", wrap_text=c.column in (2, 3))
    dv = DataValidation(type="list", formula1='"yes,no"', allow_blank=True)
    dv.add(f"F2:F{len(picked) + 1}")
    ws.add_data_validation(dv)
    ws.freeze_panes = "B2"
    about = wb.create_sheet("about")
    for line in (
        "A five-minute look before gold coding starts.",
        "Each row is a work whose language the check changed: declared is what OpenAlex says, "
        "detected is what both methods of the check agree on. For each, answer yes or no in the "
        "last column: is the detected language right?",
        f"{take_l} works declared English and detected not English, then {take_j} declared in "
        "another language or none and detected English. Seeded sample "
        f"(seed {args.seed}) of {len(leaves)} and {len(joins)}.",
        "It holds titles and abstracts: keep it private.",
    ):
        about.append([line])
    about.column_dimensions["A"].width = 110
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(
        f"wrote {out}: {take_l} of {len(leaves)} works that leave the population and "
        f"{take_j} of {len(joins)} that join it (seed {args.seed})"
    )
    return 0


def cmd_sample_language(args: argparse.Namespace, paths: Paths) -> int:
    from commatlas.sample import language_sample, write_sample  # pyarrow

    table = Path(args.table) if args.table else paths.interim / "works.parquet"
    out = Path(args.out) if args.out else paths.interim / "language_check.csv"
    rows, strata = language_sample(table, n=args.n, seed=args.seed)
    write_sample(rows, out, overwrite=args.force)
    print(f"{out}: {len(rows)} works (seed {args.seed}) from {len(strata)} strata")
    for name, c in strata.items():
        print(f"  {name:<14}{c['works']:>9} works  {c['sampled']:>3} sampled")
    if args.strata:
        Path(args.strata).write_text(json.dumps(strata, indent=2) + "\n", encoding="utf-8")
    return 0


def _group_table(title: str, groups: dict[str, Any]) -> None:
    print(f"by {title}:")
    print(
        f"  {'':<15}{'journals':>9}{'works':>10}{'pages':>8}{'cost':>9}"
        f"{'minutes':>14}{'GB raw':>8}{'GB gzip':>8}"
    )
    for name, g in groups.items():
        print(
            f"  {name:<15}{g.journals:>9}{g.works:>10,}{g.pages:>8,}{g.cost_usd:>9.4f}"
            f"{f'{g.minutes_low:.0f} to {g.minutes_high:.0f}':>14}"
            f"{g.gb_uncompressed:>8.2f}{g.gb_gzip:>8.2f}"
        )


def cmd_fulltext_count(args: argparse.Namespace, paths: Paths) -> int:
    """The open-license works of the tagging scope in a version's works table (no request), then
    one count through the client of those for which OpenAlex holds a cached PDF or a parsed
    TEI XML. ``--dry-run`` prints the calls and their cost and makes none. Aggregates only."""
    from commatlas import fulltext

    table = fulltext.table_counts(args.works)
    journals = load_journals(paths.journals)
    qs = fulltext.queries(journals, from_date=args.from_date, to_date=args.to_date)
    plan = fulltext.plan(qs)
    print(
        f"the table: {table['population']:,} articles and reviews in the tagging scope, "
        f"{table['open_license']:,} with an open license"
    )
    print(
        f"the count: {plan['calls']} group-by calls over {plan['batches']} batches, "
        f"${plan['cost_usd']:.4f} at OpenAlex's list price"
    )
    if args.dry_run:
        print("dry run: no call made")
        return 0
    openalex = fulltext.run(_client(args, paths, "fulltext"), qs)
    result = {
        "what": "open-license articles and reviews of the tagging scope, and OpenAlex's cached "
        "full texts of them (aggregates only)",
        "version": args.version,
        "dates": {"from": args.from_date, "to": args.to_date},
        "table": table,
        "plan": plan,
        "openalex": openalex,
        "cost": fulltext.reading_cost(openalex),
        "prices": fulltext.PRICES,
    }
    for kind, v in openalex.items():
        print(f"OpenAlex {kind}: {v['works']:,} works")
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if args.md:
        Path(args.md).write_text(fulltext.markdown(result), encoding="utf-8")
    return 0


def cmd_estimate(args: argparse.Namespace, paths: Paths) -> int:
    journals = [j for j in load_journals(paths.journals) if j.include == "yes"]
    log = UsageLog(paths.usage_log)
    spp = args.seconds_per_page or seconds_per_page_from_log(log.rows(), purpose_prefix="harvest")
    est = estimate_backfill(
        _client(args, paths, "estimate"),
        journals,
        from_date=args.from_date,
        to_date=args.to_date,
        per_page=args.per_page,
        seconds_per_page=spp,
        seconds_per_page_high=max(spp, args.seconds_per_page_high),
        bytes_per_work=args.bytes_per_work,
        gzip_ratio=args.gzip_ratio,
    )
    for j in sorted(est.journals, key=lambda j: -j.works)[: args.top]:
        print(f"{j.works:>7} works {j.pages:>5} pages  {j.name} [{j.issn_l}] {j.origin}")
    for u in est.unmatched_sources:
        print(f"  note: {u['works']} works under {u['source_id']} ({u['name']}), not in the list")
    for sid in est.shared_sources:
        print(f"  note: {sid} came back for two batches (a shared ISSN); counted once")
    _group_table("origin", est.by_origin)
    _group_table("SJR quartile (Communication)", est.by_sjr_quartile)
    print(
        f"total: {len(est.journals)} journals, {est.works:,} works "
        f"({est.unmatched_works:,} under other source ids), {est.pages:,} pages, "
        f"{est.credits:,} credits = ${est.cost_usd:.4f}, about {est.seconds / 60:.0f} to "
        f"{est.seconds_high / 60:.0f} min at {spp} to {est.seconds_per_page_high} s/page; "
        f"raw about {est.gb_uncompressed:.2f} GB, {est.gb_gzip:.2f} GB gzip"
    )
    if args.json:
        Path(args.json).write_text(json.dumps(est.to_dict(), indent=2) + "\n", encoding="utf-8")
    over = []
    if args.limit_works is not None and est.works > args.limit_works:
        over.append(f"{est.works:,} works > {args.limit_works:,}")
    if args.limit_gzip_gb is not None and est.bytes_gzip > args.limit_gzip_gb * 1e9:
        over.append(f"{est.gb_gzip:.2f} GB gzip > {args.limit_gzip_gb:g} GB")
    if over:
        print(f"OVER THE LIMIT: {'; '.join(over)}. Do not harvest before review.")
        return EXIT_LIMIT
    if args.limit_works is not None or args.limit_gzip_gb is not None:
        print("within the limits")
    return 0


def cmd_journals_validate(args: argparse.Namespace, paths: Paths) -> int:
    journals = load_journals(paths.journals)
    counts = {v: sum(1 for j in journals if j.include == v) for v in ("yes", "pending", "no")}
    print(f"{paths.journals}: {len(journals)} journals OK ({counts})")
    print(f"  {'origin':<15}{'yes':>6}{'pending':>9}{'no':>6}")
    for origin in ORIGINS:
        row = [sum(1 for j in journals if j.origin == origin and j.include == v) for v in counts]
        if any(row):
            print(f"  {origin:<15}{row[0]:>6}{row[1]:>9}{row[2]:>6}")
    included = [j for j in journals if j.include == "yes"]
    in_scope = sum(1 for j in included if j.tag_scope == "yes")
    out_of_scope = len(included) - in_scope
    print(f"  tag_scope of the {len(included)} included: yes {in_scope}, no {out_of_scope}")
    return 0


def cmd_journals_verify(args: argparse.Namespace, paths: Paths) -> int:
    journals = load_journals(paths.journals, strict=False)
    wanted = set(args.include.split(","))
    client = _client(args, paths, "verify")
    out, report, bad = [], [], 0
    for journal in journals:
        if journal.include not in wanted or not journal.issns:
            out.append(journal)
            continue
        result = verify_journal(client, journal)
        bad += not result.ok
        mark = "ok " if result.ok else "BAD"
        print(
            f"{mark} {journal.name} -> {result.source_id} {result.openalex_name!r} {result.issn_l}"
        )
        for problem in result.problems:
            print(f"      {problem}")
        report.append(result)
        if args.write:
            journal = apply_verification(journal, result)
        out.append(journal)
    if args.write:
        write_journals(paths.journals, out)
    if args.report:
        rows = [
            {
                **r.__dict__,
                "issns": ";".join(r.issns),
                "societies": ";".join(r.societies),
                "problems": " | ".join(r.problems),
            }
            for r in report
        ]
        with Path(args.report).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["name"])
            writer.writeheader()
            writer.writerows(rows)
    print(f"{len(report)} checked, {bad} with problems")
    return 0 if bad == 0 else EXIT_ERROR


def cmd_journals_propose(args: argparse.Namespace, paths: Paths) -> int:
    journals = load_journals(paths.journals, strict=False)
    if args.from_evidence:
        known = {j.openalex_source_id for j in journals}
        proposals = [c for c in candidates_from_csv(args.from_evidence) if c.source_id not in known]
        stats = {"from_evidence": str(args.from_evidence), "proposed": len(proposals)}
    else:
        proposals, stats, pool = propose_journals(
            _client(args, paths, "propose"),
            journals,
            from_date=args.from_date,
            to_date=args.to_date,
            min_works=args.min_works,
            min_share=args.min_share,
        )
    since = int(args.from_date[:4])
    merged, skipped = merge_proposals(journals, proposals, since_year=since)
    print(json.dumps({**stats, "skipped_duplicates": len(skipped)}, indent=2))
    if args.pool and not args.from_evidence:
        known = {j.openalex_source_id for j in journals}
        rows = [{**c.to_dict(), "listed": c.source_id in known} for c in pool]
        with Path(args.pool).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["source_id"])
            writer.writeheader()
            writer.writerows(rows)
    if args.evidence and not args.from_evidence:
        rows = [c.to_dict() for c in proposals]
        with Path(args.evidence).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["source_id"])
            writer.writeheader()
            writer.writerows(rows)
    if args.write:
        write_journals(paths.journals, merged)
        print(f"wrote {len(merged) - len(journals)} pending rows to {paths.journals}")
    return 0


def cmd_journals_sjr(args: argparse.Namespace, paths: Paths) -> int:
    from commatlas.sjr import SjrFileError, match_sjr, merge_sjr, read_sjr_csv

    try:
        edition, sjr_journals, types = read_sjr_csv(args.csv)
    except SjrFileError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    print(
        f"{args.csv}: SJR {edition}, {len(sjr_journals)} journals "
        f"(rows by type: {dict(types.most_common())})"
    )
    journals = load_journals(paths.journals)
    cache: dict[str, Any] = {}
    if args.cache and Path(args.cache).is_file():
        cache = json.loads(Path(args.cache).read_text(encoding="utf-8"))
        print(f"lookup cache: {len(cache)} ISSNs from {args.cache}")
    matches = match_sjr(_client(args, paths, "sjr"), sjr_journals, cache=cache)
    if args.cache:
        Path(args.cache).write_text(json.dumps(cache, sort_keys=True) + "\n", encoding="utf-8")
    merged, stats = merge_sjr(
        journals,
        matches,
        edition=edition,
        size=len(sjr_journals),
        checked_on=f"{utc_now():%Y-%m-%d}",
    )
    status = Counter(m.status for m in matches)
    renamed = sum(1 for m in matches if m.status == "matched" and m.similarity < 0.85)
    print(f"matching: {dict(status.most_common())}; {renamed} matched names differ (< 0.85)")
    for what, n in sorted(stats.items()):
        print(f"  {n:>5}  {what}")
    if args.report:
        rows = [m.report_row() for m in matches]
        with Path(args.report).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["sjr_rank"])
            writer.writeheader()
            writer.writerows(rows)
    problems = check_journals(merged)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return EXIT_INPUT
    if args.write:
        write_journals(paths.journals, merged)
        counts = Counter(j.include for j in merged)
        print(f"wrote {len(merged)} journals to {paths.journals} ({dict(counts.most_common())})")
    return 0


def cmd_journals_apply_review(args: argparse.Namespace, paths: Paths) -> int:
    """Apply the maintainer's decisions in a review file."""
    from commatlas.exclusions import load_exclusions, write_exclusions
    from commatlas.quality import apply_review, read_decisions

    review = Path(args.review) if args.review else paths.results / "low_share_review.csv"
    journals = load_journals(paths.journals)
    exclusions = load_exclusions(paths.exclusions)
    new_journals, new_exclusions, counts, problems = apply_review(
        journals, exclusions, read_decisions(review), on=f"{utc_now():%Y-%m-%d}"
    )
    if problems:
        print("\n".join(problems), file=sys.stderr)
        print("nothing was changed", file=sys.stderr)
        return EXIT_INPUT
    print(f"{review}: {dict(sorted(counts.items()))}")
    list_problems = check_journals(new_journals)
    if list_problems:
        print("\n".join(list_problems), file=sys.stderr)
        return EXIT_INPUT
    if args.write:
        write_journals(paths.journals, new_journals)
        write_exclusions(paths.exclusions, new_exclusions)
        print(f"wrote {paths.journals} and {paths.exclusions}")
    else:
        print("dry run: pass --write to save the changes")
    return 0


def cmd_journals_search_unmatched(args: argparse.Namespace, paths: Paths) -> int:
    """Search OpenAlex by title for the SJR journals no ISSN matched."""
    from commatlas.quality import read_decisions
    from commatlas.sjr import apply_search, search_unmatched, unmatched_rows

    journals = load_journals(paths.journals)
    todo = unmatched_rows(journals)
    print(f"{len(todo)} unmatched SJR journals; one source search each (10 credits)")
    results = search_unmatched(_client(args, paths, "search"), journals)
    for r in results:
        b = r.best or {}
        state = "CONFIDENT" if r.confident else "no match"
        print(
            f"  {state:<9} {r.journal.name} -> {b.get('display_name', '-')!r} "
            f"(name {r.name_similarity:.2f}, shared ISSN {','.join(r.shared_issns) or '-'}, "
            f"publisher {'agrees' if r.publisher_agrees else 'differs or missing'})"
        )
    if args.report:
        report = Path(args.report)
        typed = {r["name"]: r for r in read_decisions(report)} if report.is_file() else {}
        rows = []
        for r in results:
            row = r.report_row()
            old = typed.get(row["name"], {})
            row["decision"], row["note"] = old.get("decision", ""), old.get("note", "")
            rows.append(row)
        with report.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["name"])
            writer.writeheader()
            writer.writerows(rows)
    merged, added = apply_search(journals, results, checked_on=f"{utc_now():%Y-%m-%d}")
    problems = check_journals(merged)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return EXIT_INPUT
    print(f"{added} confident matches of {len(results)}")
    if args.write and added:
        write_journals(paths.journals, merged)
        print(f"wrote {paths.journals}: {added} journals now included")
    return 0


def cmd_journals_identify(args: argparse.Namespace, paths: Paths) -> int:
    """Check the ISSN-less sources the maintainer said yes to, and include the ones that pass,
    harvested by source id."""
    from commatlas.quality import read_decisions
    from commatlas.sjr import apply_identity, check_identity, identity_targets, read_sjr_csv

    search = Path(args.search) if args.search else paths.results / "title_search_unmatched.csv"
    sjr_csv = Path(args.sjr_csv) if args.sjr_csv else None
    if sjr_csv is None:
        found = sorted(paths.external.glob("sjr_communication_*.csv"))
        sjr_csv = found[-1] if found else None
    for need, path in (("title-search file", search), ("SJR export", sjr_csv)):
        if path is None or not path.is_file():
            print(f"error: no {need} at {path or paths.external}", file=sys.stderr)
            return EXIT_INPUT
    journals = load_journals(paths.journals)
    targets, problems = identity_targets(journals, read_decisions(search))
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return EXIT_INPUT
    _, sjr_journals, _ = read_sjr_csv(sjr_csv)
    coverage = {str(j.rank): j.coverage for j in sjr_journals}
    print(f"{len(targets)} sources to check: a free source lookup and 1 credit per 100 works")
    client = _client(args, paths, "identify")
    today = f"{utc_now():%Y-%m-%d}"
    identities = [
        check_identity(client, j, sid, coverage=coverage.get(j.sjr_rank, ""), checked_on=today)
        for j, sid in targets
    ]
    for i in identities:
        prefix, share = i.top_prefix()
        print(
            f"  {'PASSES' if i.passes else 'fails':<6} {i.journal.name} = {i.source_id}: "
            f"{len(i.works)} works, top DOI prefix {prefix or '-'} {share:.0%}, "
            f"{i.in_coverage()} in SJR coverage {i.coverage or '?'}, "
            f"publisher {i.publisher or '-'!r} vs SJR {i.journal.publisher or '-'!r}"
        )
        for problem in i.failures():
            print(f"         {problem}")
    if args.report:
        rows = [i.report_row() for i in identities]
        with Path(args.report).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["name"])
            writer.writeheader()
            writer.writerows(rows)
    merged, added = apply_identity(journals, identities)
    problems = check_journals(merged)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return EXIT_INPUT
    print(f"{added} of {len(identities)} pass; the others are listed for the maintainer")
    if args.write and added:
        write_journals(paths.journals, merged)
        print(f"wrote {paths.journals}: {added} journals now included, harvested by source id")
    return 0


def cmd_journals_include_source(args: argparse.Namespace, paths: Paths) -> int:
    """Include ISSN-less sources that fail the identity gate, on the maintainer's decision and
    the identity table already written. No network call; a dry run unless --write."""
    from commatlas.quality import read_decisions
    from commatlas.sjr import include_by_decision

    search = Path(args.search) if args.search else paths.results / "title_search_unmatched.csv"
    identity = Path(args.identity) if args.identity else paths.results / "source_identity.csv"
    for need, path in (("title-search file", search), ("identity table", identity)):
        if not path.is_file():
            print(f"error: no {need} at {path}", file=sys.stderr)
            return EXIT_INPUT
    try:
        decided_on = date.fromisoformat(args.decided_on).isoformat()
    except ValueError:
        print(
            f"error: --decided-on takes a date, YYYY-MM-DD, not {args.decided_on!r}",
            file=sys.stderr,
        )
        return EXIT_INPUT
    journals = load_journals(paths.journals)
    merged, notes, problems = include_by_decision(
        journals,
        read_decisions(search),
        read_decisions(identity),
        args.source_id,
        decided_on=decided_on,
    )
    if problems:
        print("\n".join(problems), file=sys.stderr)
        print("nothing was changed", file=sys.stderr)
        return EXIT_INPUT
    for note in notes:
        print(f"  {note}")
    list_problems = check_journals(merged)
    if list_problems:
        print("\n".join(list_problems), file=sys.stderr)
        return EXIT_INPUT
    counts = Counter(j.include for j in merged)
    print(f"{len(merged)} journals ({dict(counts.most_common())})")
    if args.write:
        write_journals(paths.journals, merged)
        print(f"wrote {paths.journals}")
    else:
        print("dry run: pass --write to save the changes")
    return 0


# -- parser ----------------------------------------------------------------------------------


def _add_dates(p: argparse.ArgumentParser, *, year: bool) -> None:
    if year:
        p.add_argument("--year", type=int, help="publication year (instead of a date range)")
    p.add_argument(
        "--from-date", default="2000-01-01", help="first publication date (default 2000-01-01)"
    )
    p.add_argument(
        "--to-date", default=date.today().isoformat(), help="last publication date (default today)"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="commatlas", description=__doc__)
    parser.add_argument("--version", action="version", version=f"commatlas {__version__}")
    parser.add_argument("--data-dir", type=Path, help="data directory (default ./data)")
    parser.add_argument(
        "--cap",
        type=float,
        default=DEFAULT_DAILY_CAP_USD,
        help=f"daily OpenAlex spending cap in USD, UTC day (default {DEFAULT_DAILY_CAP_USD:.2f})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("usage", help="show the day's logged OpenAlex cost")
    p.add_argument("--day", help="UTC date YYYY-MM-DD (default today)")
    p.set_defaults(func=cmd_usage)

    p = sub.add_parser("count", help="count works for ISSNs and dates (1 credit)")
    p.add_argument("--issn", action="append", required=True)
    p.add_argument("--corpus", choices=["core", "all", "expansion"], help="OpenAlex works corpus")
    _add_dates(p, year=True)
    p.set_defaults(func=cmd_count)

    p = sub.add_parser("harvest", help="harvest works to data/raw/ as JSONL")
    who = p.add_mutually_exclusive_group(required=True)
    who.add_argument("--issn", action="append", help="a journal's ISSN (repeatable)")
    who.add_argument(
        "--source-id",
        action="append",
        help="a listed journal's OpenAlex source id (repeatable); for harvest_by=source_id rows",
    )
    who.add_argument("--all", action="store_true", help="every include=yes journal")
    p.add_argument("--allow-pending", action="store_true", help="also allow include=pending rows")
    p.add_argument(
        "--per-page",
        type=int,
        default=DEFAULT_PER_PAGE,
        help=f"results per page, 1 to {MAX_PER_PAGE} (default {DEFAULT_PER_PAGE}, supported max)",
    )
    p.add_argument("--max-pages", type=int, help="stop each journal after this many pages")
    p.add_argument(
        "--redo",
        action="store_true",
        help="harvest again even when the latest run for these dates is complete",
    )
    _add_dates(p, year=True)
    p.set_defaults(func=cmd_harvest)

    p = sub.add_parser("check", help="check the latest harvest of every include=yes journal")
    p.add_argument("--deep", action="store_true", help="also read every run file to the end")
    p.add_argument("--report", help="write a CSV with one row per journal here")
    _add_dates(p, year=True)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("estimate", help="estimate a backfill of the include=yes journals")
    p.add_argument("--per-page", type=int, default=DEFAULT_PER_PAGE)
    p.add_argument("--seconds-per-page", type=float, help="default: the median from the usage log")
    p.add_argument(
        "--seconds-per-page-high",
        type=float,
        default=DEFAULT_SECONDS_PER_PAGE_HIGH,
        help=f"the slow end of the time range (default {DEFAULT_SECONDS_PER_PAGE_HIGH})",
    )
    p.add_argument(
        "--bytes-per-work",
        type=int,
        default=DEFAULT_BYTES_PER_WORK,
        help=f"uncompressed JSONL bytes per work (default {DEFAULT_BYTES_PER_WORK}, the smoke run)",
    )
    p.add_argument(
        "--gzip-ratio",
        type=float,
        default=DEFAULT_GZIP_RATIO,
        help=f"uncompressed / gzip size (default {DEFAULT_GZIP_RATIO}, the smoke run)",
    )
    p.add_argument("--top", type=int, default=25, help="list this many largest journals")
    p.add_argument("--limit-works", type=int, help="exit 4 if the estimate has more works")
    p.add_argument("--limit-gzip-gb", type=float, help="exit 4 if the gzip estimate is larger")
    p.add_argument("--json", help="write the estimate as JSON here")
    _add_dates(p, year=False)
    p.set_defaults(func=cmd_estimate)

    p = sub.add_parser("fulltext", help="full texts OpenAlex could serve: a count, no download")
    fsub = p.add_subparsers(dest="fulltext_command", required=True)
    p = fsub.add_parser("count", help="the open-license works in scope and their cached files")
    p.add_argument("--works", required=True, help="a version's works table (Parquet)")
    p.add_argument("--version", required=True, help="the version of that table")
    p.add_argument("--dry-run", action="store_true", help="print the calls and cost; call nothing")
    p.add_argument("--json", help="write the counts as JSON here (aggregates only)")
    p.add_argument("--md", help="write the counts as a Markdown note here")
    _add_dates(p, year=False)
    p.set_defaults(func=cmd_fulltext_count)

    from commatlas import reporting_cli

    reporting_cli.add_parser(sub)

    p = sub.add_parser("normalize", help="write one Parquet row per work to data/interim/")
    p.add_argument("--out", help="the Parquet file (default data/interim/works.parquet)")
    p.add_argument("--summary", help="the summary JSON (default: next to the table)")
    p.add_argument(
        "--allow-missing", action="store_true", help="skip journals without a complete harvest"
    )
    _add_dates(p, year=True)
    p.set_defaults(func=cmd_normalize)

    p = sub.add_parser("quality", help="review lists and rule-based exclusions (no network)")
    p.add_argument("--table", help="the works table (default data/interim/works.parquet)")
    p.add_argument("--sjr-csv", help="the SJR export (default: the newest in data/external/)")
    p.add_argument("--top", type=int, default=60, help="journals on the low-share list")
    p.add_argument(
        "--below",
        type=float,
        help="list every in-scope journal under this share instead (for example 0.01)",
    )
    p.add_argument(
        "--write", action="store_true", help="write data/exclusions.csv and results/*.csv"
    )
    p.set_defaults(func=cmd_quality)

    p = sub.add_parser("sample-gold", help="draw the pilot and the gold set; write coding sheets")
    p.add_argument("--table", help="the works table (default data/interim/works.parquet)")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--n", type=int, default=300, help="gold-set size (default 300)")
    p.add_argument("--pilot", type=int, default=30, help="pilot size (default 30)")
    p.add_argument("--min-per-cell", type=int, default=10, help="gold minimum per cell (10)")
    p.add_argument("--seed", type=int, default=20261111, help="random seed (default 20261111)")
    p.add_argument("--version", default="v0", help="file suffix, after the codebook (v0)")
    p.add_argument("--force", action="store_true", help="replace existing sheets (lose coding)")
    p.add_argument(
        "--keep-pilot",
        metavar="VERSION",
        help="keep the pilot of this design (v1) and draw only the gold set, without it",
    )
    p.set_defaults(func=cmd_sample_gold)

    coding = sub.add_parser("coding", help="the coding kit: sheets for the coders, and checks")
    csub = coding.add_subparsers(dest="coding_command", required=True)
    p = csub.add_parser("csv", help="rewrite blank CSV coding sheets with the current codebook")
    p.add_argument("--sample", choices=["pilot", "gold"], help="one sample (default: both)")
    p.add_argument("--version", help="the design version (default: the newest in data/gold)")
    p.add_argument("--table", help="the works table (default data/interim/works.parquet)")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--force", action="store_true", help="rewrite an existing blank sheet")
    p.set_defaults(func=cmd_coding_csv)
    p = csub.add_parser("sheet", help="write a coder's xlsx sheet, with dropdowns")
    p.add_argument("--sample", choices=["pilot", "gold"], required=True)
    p.add_argument("--coder", required=True, help="the coder's initials (2 to 4 letters)")
    p.add_argument("--version", help="the design version (default: the newest in data/gold)")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--force", action="store_true", help="rewrite an existing blank sheet")
    p.set_defaults(func=cmd_coding_sheet)
    p = csub.add_parser("check", help="check a returned sheet (.xlsx or .csv); never prints text")
    p.add_argument("file", help="the returned sheet")
    p.add_argument("--version", help="the design version (default: the newest in data/gold)")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--complete", action="store_true", help="a blank cell is a problem too")
    p.add_argument("--design", help="another design file, such as a recheck's (data/gold/…)")
    p.set_defaults(func=cmd_coding_check)
    p = csub.add_parser(
        "recheck", help="make each coder's blind recheck copy and its tracked design file"
    )
    p.add_argument("coder_1", help="coder_1's returned sheet")
    p.add_argument("coder_2", help="coder_2's returned sheet")
    p.add_argument("--version", help="the design version (default: the newest in data/gold)")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--n", type=int, default=30, help="works in the recheck (30)")
    p.add_argument("--seed", type=int, default=20261122, help="the draw's seed (20261122)")
    p.add_argument(
        "--not-before",
        default="2026-11-28",
        help="the date in the file names: the copies are opened on or after it (2026-11-28)",
    )
    p.add_argument("--force", action="store_true", help="draw again; never replaces a coded copy")
    p.set_defaults(func=cmd_coding_recheck)
    p = csub.add_parser(
        "recheck-score", help="score one coder's recheck: first pass against second pass"
    )
    p.add_argument("gold_sheet", help="the coder's returned gold sheet (the first pass)")
    p.add_argument("recheck_sheet", help="the coder's returned recheck copy (the second pass)")
    p.add_argument("--coder", choices=["coder_1", "coder_2"], required=True)
    p.add_argument(
        "--design", help="the recheck design file (default data/gold/recheck_gold_<version>.csv)"
    )
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument(
        "--json", help="the result (default results/recheck_<sample>_<version>_<coder>.json)"
    )
    p.add_argument("--resamples", type=int, default=2000, help="bootstrap resamples (2000)")
    p.add_argument("--seed", type=int, default=20261122, help="bootstrap seed (20261122)")
    p.set_defaults(func=cmd_coding_recheck_score)
    p = csub.add_parser(
        "agree", help="agreement between two coders' sheets (reliacode); never prints text"
    )
    p.add_argument("coder_1", help="coder_1's returned sheet")
    p.add_argument("coder_2", help="coder_2's returned sheet")
    p.add_argument("--version", help="the design version (default: the newest in data/gold)")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument(
        "--json", help="the tracked result (default results/<sample>_<version>_agreement.json)"
    )
    p.add_argument("--differences", help="the discussion workbook (default data/interim/coding/)")
    p.add_argument("--no-differences", action="store_true", help="skip the discussion workbook")
    p.add_argument("--force", action="store_true", help="replace an existing discussion workbook")
    p.add_argument("--resamples", type=int, default=2000, help="bootstrap resamples (2000)")
    p.add_argument("--seed", type=int, default=20261111, help="bootstrap seed (20261111)")
    p.add_argument(
        "--blind",
        action="store_true",
        help="no work id in the JSON or the printout, and no discussion workbook",
    )
    p.add_argument(
        "--blocks", type=int, default=0, help="the order check, with this many blocks (off: 0)"
    )
    p.add_argument("--permutations", type=int, default=2000, help="order-check permutations")
    p.add_argument("--beside", help="an earlier agreement JSON (the pilot's) to show beside")
    p.set_defaults(func=cmd_coding_agree)

    p = csub.add_parser(
        "gold-standard",
        help="the agreed cells of two sheets: the gold standard (ids and codes, data/interim)",
    )
    p.add_argument("coder_1", help="coder_1's returned sheet")
    p.add_argument("coder_2", help="coder_2's returned sheet")
    p.add_argument("--version", help="the design version (default: the newest in data/gold)")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--out-dir", help="where to write (default data/interim/gold/)")
    p.add_argument("--force", action="store_true", help="write the files again")
    p.set_defaults(func=cmd_coding_gold_standard)

    p = csub.add_parser(
        "consensus", help="the agreed codes of a filled discussion workbook (ids and codes)"
    )
    p.add_argument("workbook", help="the filled discussion workbook")
    p.add_argument("--sheets", nargs=2, metavar="SHEET", help="coder_1's and coder_2's sheets")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--out", help="the CSV (default results/<sample>_<version>_consensus.csv)")
    p.set_defaults(func=cmd_coding_consensus)

    p = csub.add_parser("guide", help="write the coder guide (HTML, and PDF with Chrome)")
    p.add_argument("--out", help="the HTML file (default docs/share/coder-guide.html)")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--no-pdf", action="store_true", help="write the HTML only")
    p.set_defaults(func=cmd_coding_guide)

    p = sub.add_parser("language-check", help="weighted error rate of declared languages")
    p.add_argument("--sample", help="the filled CSV (default data/interim/language_check.csv)")
    p.add_argument("--json", help="write the result as JSON here")
    p.set_defaults(func=cmd_language_check)

    language = sub.add_parser(
        "language", help="the language check on abstracts (needs the extra: --extra language)"
    )
    lsub = language.add_subparsers(dest="language_command", required=True)
    p = lsub.add_parser("calibrate", help="both methods on the hand-checked language sample")
    p.add_argument("--sample", help="the filled CSV (default data/interim/language_check.csv)")
    p.add_argument("--table", help="the works table (default data/interim/works.parquet)")
    p.add_argument("--json", help="the result (default results/language_calibration.json)")
    p.set_defaults(func=cmd_language_calibrate)
    p = lsub.add_parser("detect", help="the batch: every in-scope article and review")
    p.add_argument("--table", help="the works table (default data/interim/works.parquet)")
    p.add_argument("--out", help="per-work results (default data/interim/language_results.parquet)")
    p.add_argument("--changes", help="the changes (default data/language_changes.csv)")
    p.add_argument("--json", help="the counts (default results/language_check.json)")
    p.add_argument("--progress", type=int, default=20000, help="print progress every N works")
    p.set_defaults(func=cmd_language_detect)
    p = lsub.add_parser("names", help="name the detected languages by the corpus rule")
    p.add_argument("--results", help="default data/interim/language_results.parquet")
    p.add_argument("--changes", help="the changes (default data/language_changes.csv)")
    p.add_argument("--json", help="the naming record (default results/language_names.json)")
    p.add_argument("--write", action="store_true", help="rewrite the changes file")
    p.set_defaults(func=cmd_language_names)
    p = lsub.add_parser("glance", help="a seeded sample of changed works, with their text")
    p.add_argument("--results", help="default data/interim/language_results.parquet")
    p.add_argument("--table", help="the works table (default data/interim/works.parquet)")
    p.add_argument("--out", help="the workbook (default data/interim/language_glance.xlsx)")
    p.add_argument("--n", type=int, default=40, help="works (default 40, half each way)")
    p.add_argument("--seed", type=int, default=20261111, help="random seed (default 20261111)")
    p.add_argument("--force", action="store_true", help="replace an existing workbook")
    p.set_defaults(func=cmd_language_glance)

    p = sub.add_parser("score", help="score tagging runs against reference codes (the plan)")
    p.add_argument("runs", nargs="+", help="tagging run folders (data/interim/tags/<run id>)")
    p.add_argument("--reference", help="the gold standard's CSV (coding gold-standard)")
    p.add_argument("--reference-topics", help="the gold standard's topics CSV")
    p.add_argument("--pilot-sheets", nargs=2, metavar="SHEET", help="the two pilot sheets")
    p.add_argument("--consensus", help="the pilot's consensus CSV (coding consensus)")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--seed", type=int, default=20261124, help="bootstrap seed (20261124)")
    p.add_argument("--resamples", type=int, default=2000, help="bootstrap resamples (2000)")
    p.add_argument("--json", help="write the scores here (codes and counts, no work id)")
    p.add_argument(
        "--champion", nargs=2, metavar="RUN", help="the planned model's two runs, for the rule"
    )
    p.add_argument(
        "--challenger", nargs=2, metavar="RUN", help="the challenger's two runs, for the rule"
    )
    p.add_argument(
        "--accept",
        nargs=2,
        metavar="RUN",
        help="two runs of the native set-up, for the rule that accepts it",
    )
    p.set_defaults(func=cmd_score)

    rel = sub.add_parser("release", help="the tags of the release: the merged flag, the list")
    rsub = rel.add_subparsers(dest="release_command", required=True)
    p = rsub.add_parser(
        "merged", help="the merged flag: gold cells from the two sheets, scored once on a run"
    )
    p.add_argument("--coder-1", required=True, help="coder_1's returned sheet")
    p.add_argument("--coder-2", required=True, help="coder_2's returned sheet")
    p.add_argument("--run", required=True, help="the run scored (data/interim/tags/<run id>)")
    p.add_argument("--version", help="the design version (default: the newest in data/gold)")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--out", help="the merged gold cells (default data/interim/gold/)")
    p.add_argument("--force", action="store_true", help="write the gold cells again")
    p.add_argument("--seed", type=int, default=20261124, help="bootstrap seed (20261124)")
    p.add_argument("--resamples", type=int, default=2000, help="bootstrap resamples (2000)")
    p.add_argument("--json", help="write the record here (codes and counts, no work id)")
    p.set_defaults(func=cmd_release_merged)
    p = rsub.add_parser("tags", help="the tags released, with their figures and reasons")
    p.add_argument("--scores", required=True, help="the gold scoring (commatlas score --json)")
    p.add_argument("--merged", required=True, help="the merged flag's record (release merged)")
    p.add_argument("--json", help="write the list here")
    p.set_defaults(func=cmd_release_tags)
    p = rsub.add_parser(
        "by-category", help="a diagnostic: the main variables' agreement per category"
    )
    p.add_argument("--reference", required=True, help="the gold standard's CSV")
    p.add_argument("--run", required=True, help="the run (data/interim/tags/<run id>)")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--seed", type=int, default=20261124, help="bootstrap seed (20261124)")
    p.add_argument("--resamples", type=int, default=2000, help="bootstrap resamples (2000)")
    p.add_argument("--json", help="write the diagnostic here")
    p.set_defaults(func=cmd_release_by_category)
    p = rsub.add_parser("build", help="the release pack in data/release/VERSION (no network)")
    p.add_argument("--version", default="1.0.0", help="the release version (1.0.0)")
    p.add_argument("--with-gold", action="store_true", help="put the gold table in the pack")
    p.add_argument(
        "--xlsx-limit",
        type=int,
        default=100_000_000,
        help="past this size (bytes) the workbook is a 1,000-work sample (100 MB)",
    )
    p.set_defaults(func=cmd_release_build)
    p = rsub.add_parser("check", help="every rule the pack must pass (exit 1 on a failure)")
    p.add_argument("--version", default="1.0.0", help="the release version (1.0.0)")
    p.add_argument("--pack", help="the pack's folder (default PACK_ROOT/VERSION)")
    p.add_argument("--pack-root", help="the folder of the packs (default data/release)")
    p.add_argument("--inputs", help="the inputs file (default VERSION-inputs.json beside the pack)")
    p.set_defaults(func=cmd_release_check)
    p = rsub.add_parser("card", help="a card-only change: README.md rendered again, then checked")
    p.add_argument("--version", required=True, help="the release version")
    p.add_argument("--pack", help="the pack's folder (default PACK_ROOT/VERSION)")
    p.add_argument("--pack-root", help="the folder of the packs (default data/release)")
    p.set_defaults(func=cmd_release_card)
    p = rsub.add_parser("kaggle", help="the Kaggle copy's folder and metadata, prepared only")
    p.add_argument("--version", default="1.0.0", help="the release version (1.0.0)")
    p.add_argument(
        "--check-only", action="store_true", help="check the folder as it is; write nothing"
    )
    p.add_argument("--pack-root", help="the folder of the packs (default data/release)")
    p.set_defaults(func=cmd_release_kaggle)
    p = rsub.add_parser(
        "zenodo-description", help="the version's Zenodo description, from its manifest (HTML)"
    )
    p.add_argument("--version", required=True, help="the release version")
    p.add_argument("--pack-root", help="the folder of the packs (default data/release)")
    p.add_argument("--out", help="write it here (default: print it)")
    p.set_defaults(func=cmd_release_zenodo_description)
    p = rsub.add_parser(
        "rebuild-check", help="rebuild_abstracts.py live: at most 10 free lookups, logged"
    )
    p.add_argument("--version", default="1.0.0", help="the release version (1.0.0)")
    p.add_argument("--limit", type=int, default=10, help="lookups, at most 10 (10)")
    p.add_argument("--seed", type=int, default=20261125, help="the draw's seed (20261125)")
    p.add_argument(
        "--cap", type=float, default=DEFAULT_DAILY_CAP_USD, help="the daily cap in USD ($0.80)"
    )
    p.add_argument("--json", help="write the counts here")
    p.set_defaults(func=cmd_release_rebuild_check)

    p = sub.add_parser(
        "drift", help="the drift measurement: tagged works read again by free lookups (<= 220)"
    )
    p.add_argument("--sample", type=int, default=200, help="works drawn (200)")
    p.add_argument("--seed", type=int, default=20261126, help="the draw's seed (20261126)")
    p.add_argument(
        "--max-calls",
        type=int,
        default=DRIFT_MAX_CALLS,
        help=f"calls at most, retries included ({DRIFT_MAX_CALLS})",
    )
    p.add_argument(
        "--window-from", default="2024-11-26", help="the window's first day, for its group"
    )
    p.add_argument("--table", help="the 1.0.0 works table (data/interim/works.parquet)")
    p.add_argument("--tags", help="the 1.0.0 codes table (population_v1_tags.parquet)")
    p.add_argument("--json", help="write the counts here")
    p.set_defaults(func=cmd_drift)

    mon = sub.add_parser("monthly", help="the monthly update: the store, a run, its report")
    msub = mon.add_subparsers(dest="monthly_command", required=True)
    p = msub.add_parser("init", help="the store: version 1.0.0's tables copied, the codes seeded")
    p.add_argument("--store", help="the store (default data/monthly, or COMMATLAS_MONTHLY_DIR)")
    p.add_argument("--works", help="the first version's internal works table")
    p.add_argument("--tags", help="the first version's codes table")
    p.set_defaults(func=cmd_monthly_init)
    p = msub.add_parser("run", help="one monthly run; the same command resumes")
    p.add_argument("--store", help="the store (default data/monthly, or COMMATLAS_MONTHLY_DIR)")
    p.add_argument("--run-date", help="the run's date, YYYY-MM-DD (default today, UTC)")
    p.add_argument("--version", help="the version to build (default: the next one)")
    p.add_argument(
        "--tag-cap", type=float, default=5.0, help="the cap on this run's tagging, USD (5)"
    )
    p.add_argument(
        "--max-estimate",
        type=float,
        default=0.30,
        help="refuse a window whose OpenAlex estimate is above this, USD (0.30)",
    )
    p.add_argument("--no-tag", action="store_true", help="tag nothing: every selected work waits")
    p.add_argument("--without-gold", action="store_true", help="leave the gold table out")
    p.add_argument("--until", help="stop after this stage")
    p.add_argument(
        "--plan-only",
        action="store_true",
        help="write the tagging's plan and projection, and stop before any model call",
    )
    p.add_argument("--report", help="also write the diff report here")
    p.set_defaults(func=cmd_monthly_run)
    p = msub.add_parser("rekey", help="the codes store re-keyed by the normalized text key")
    p.add_argument("--store", help="the store (default data/monthly, or COMMATLAS_MONTHLY_DIR)")
    p.add_argument("--dry-run", action="store_true", help="the counts only; nothing is written")
    p.set_defaults(func=cmd_monthly_rekey)
    p = msub.add_parser("report", help="the diff report of a run (counts only)")
    p.add_argument("--store", help="the store (default data/monthly, or COMMATLAS_MONTHLY_DIR)")
    p.add_argument("--run-date", required=True, help="the run's date, YYYY-MM-DD")
    p.add_argument("--out", help="write it here")
    p.set_defaults(func=cmd_monthly_report)
    p = msub.add_parser("next", help="the version the next run builds (reads the state only)")
    p.add_argument("--store", help="the store (default data/monthly, or COMMATLAS_MONTHLY_DIR)")
    p.set_defaults(func=cmd_monthly_next)
    p = msub.add_parser(
        "carry", help="a version with the last delivered one's data unchanged (no pull, no tags)"
    )
    p.add_argument("--store", help="the store (default data/monthly, or COMMATLAS_MONTHLY_DIR)")
    p.add_argument("--version", required=True, help="the version to build, for example 1.2.0")
    p.set_defaults(func=cmd_monthly_carry)
    p = msub.add_parser(
        "public",
        help="whether the last delivered version is the public one (signed out)",
        description="Whether the store's last delivered version, which the next run compares "
        "with, is the version that the dataset's main holds, asked signed out. Exit 0 when it is, "
        "3 when main is older, 4 when main is newer, 5 when main could not be read.",
    )
    p.add_argument("--store", help="the store (default data/monthly, or COMMATLAS_MONTHLY_DIR)")
    p.add_argument("--dataset", default="obadakr/commatlas")
    p.set_defaults(func=cmd_monthly_public)
    p = msub.add_parser(
        "versions", help="the state's versions: delivered, and taken back (reads the state only)"
    )
    p.add_argument("--store", help="the store (default data/monthly, or COMMATLAS_MONTHLY_DIR)")
    p.set_defaults(func=cmd_monthly_versions)
    p = msub.add_parser(
        "withdraw",
        help="take back the last delivered version, whose draft was closed without a merge",
        description="Take back the last delivered version, when its draft pull request was closed "
        "without a merge, so that the next run compares with the version before it. It sends no "
        "request, so it cannot see whether the pull request was merged: use it only when it was "
        "not. It writes the store's state once and moves no file; the codes that were made for "
        "the version stay in the store, so no work is tagged twice for the same text. Exit 0 "
        "when done, 2 when refused (nothing is written).",
    )
    p.add_argument("--store", help="the store (default data/monthly, or COMMATLAS_MONTHLY_DIR)")
    p.add_argument("--version", required=True, help="the version the draft held, X.Y.Z")
    p.add_argument("--pr", type=int, required=True, help="the pull request's number")
    p.add_argument("--reason", required=True, help="why, in a few words; kept in the state")
    p.set_defaults(func=cmd_monthly_withdraw)

    p = sub.add_parser("page", help="checks of the dataset page on Hugging Face (signed out)")
    psub = p.add_subparsers(dest="page_command", required=True)
    q = psub.add_parser("visibility", help="public or not, asked with no credentials at all")
    q.add_argument("--dataset", default="obadakr/commatlas")
    q.add_argument("--expect", required=True, choices=("public", "not-public"))
    q.set_defaults(func=cmd_page_visibility)
    q = psub.add_parser(
        "history", help="every commit any ref reaches holds released files only (signed out)"
    )
    q.add_argument("--dataset", default="obadakr/commatlas")
    q.add_argument(
        "--pack", action="append", required=True, help="a released version's pack (repeatable)"
    )
    q.add_argument(
        "--withdrawn",
        action="append",
        default=[],
        type=_withdrawn_pack,
        metavar="N=PACK",
        help="the pack of a version taken back, which went out as pull request N and was closed "
        "without a merge: its files count in that pull request only (repeatable)",
    )
    q.add_argument("--listing", help="a listing made signed in (JSON), instead of asking")
    q.add_argument("--save", help="write the listing asked signed out to this file (JSON)")
    q.set_defaults(func=cmd_page_history)
    q = psub.add_parser("headings", help="the card's headings on the rendered page, in order")
    q.add_argument("--card", required=True, help="the pack's README.md")
    where = q.add_mutually_exclusive_group(required=True)
    where.add_argument("--url", help="the page, read signed out")
    where.add_argument("--page", help="a saved copy of the page (HTML)")
    q.set_defaults(func=cmd_page_headings)

    pop = sub.add_parser("population", help="the population run in slices: plan, check, table")
    psub = pop.add_subparsers(dest="population_command", required=True)
    p = psub.add_parser("plan", help="the dry run of every slice: sizes, batches, cost limits")
    p.add_argument("--same-as", required=True, help="the reference run (the gold run's folder)")
    p.add_argument("--freeze", required=True, help="the freeze file")
    p.add_argument("--prices", required=True, help="the price table file")
    p.add_argument("--gold-ids", required=True, help="the gold works' ids (data/interim/gold)")
    p.add_argument(
        "--warm-ups-from", nargs="+", required=True, help="score records with measured warm-ups"
    )
    p.add_argument("--warm-up-factor", type=float, default=1.35, help="the warm-up's length (1.35)")
    p.add_argument("--slice-size", type=int, default=10_000, help="works per slice (10000)")
    p.add_argument("--poll-every", type=float, default=30.0, help="seconds between looks (30)")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--out-dir", help="where the server file goes (data/interim/tags/population-v1)")
    p.add_argument("--json", help="write the plan here (counts only)")
    p.set_defaults(func=cmd_population_plan)
    p = psub.add_parser("check", help="the stop rule: the spend, the projection, the decision")
    p.add_argument("--plan", required=True, help="the plan (population plan --json)")
    p.add_argument("--next", type=int, help="the slice that would run next")
    p.add_argument(
        "--reported", type=int, nargs="+", help="slices whose low cache rate was reported"
    )
    p.add_argument("--cap", type=float, default=100.0, help="the cap on the whole run (100)")
    p.add_argument("--other-ledger", nargs="+", help="other runs counted against the cap")
    p.add_argument("--tags-dir", help="the runs' folder (default data/interim/tags)")
    p.add_argument("--json", help="the progress record (default: in the runs' folder)")
    p.set_defaults(func=cmd_population_check)
    p = psub.add_parser("table", help="one row per work: every code and the merged flag")
    p.add_argument("--plan", required=True, help="the plan (population plan --json)")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--tags-dir", help="the runs' folder (default data/interim/tags)")
    p.add_argument("--out", help="the table (default data/interim/tags/population-v1/)")
    p.add_argument("--json", help="write the counts here")
    p.set_defaults(func=cmd_population_table)
    p = psub.add_parser("repeat", help="the gold works in the slices against the gold run")
    p.add_argument("--plan", required=True, help="the plan (population plan --json)")
    p.add_argument("--gold-run", required=True, help="the gold run's folder")
    p.add_argument("--gold-ids", required=True, help="the gold works' ids")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--tags-dir", help="the runs' folder (default data/interim/tags)")
    p.add_argument("--seed", type=int, default=20261124, help="bootstrap seed (20261124)")
    p.add_argument("--resamples", type=int, default=2000, help="bootstrap resamples (2000)")
    p.add_argument("--json", help="write the check here (counts only)")
    p.set_defaults(func=cmd_population_repeat)

    p = sub.add_parser(
        "tag",
        help="tag works with the codebook through an OpenAI-compatible endpoint or Anthropic's API",
    )
    p.add_argument("--run-id", required=True, help="the run, in data/interim/tags/<run id>/")
    p.add_argument("--model", required=True, help="the model's name as the server knows it")
    p.add_argument("--model-license", required=True, help="the model's license, e.g. apache-2.0")
    p.add_argument(
        "--base-url", required=True, help="e.g. http://localhost:8000/v1, https://api.anthropic.com"
    )
    p.add_argument(
        "--backend",
        choices=["openai", "anthropic"],
        default="openai",
        help="an OpenAI-compatible endpoint (default), or Anthropic's own Messages API",
    )
    p.add_argument(
        "--batches",
        action="store_true",
        help="Anthropic only: send every work by Message Batches, with a warm-up before each round",
    )
    p.add_argument("--cache", choices=["5m", "1h"], help="Anthropic only: the cache's time to live")
    p.add_argument(
        "--thinking", help='Anthropic only: the thinking setting, e.g. {"type": "adaptive"}'
    )
    p.add_argument(
        "--effort",
        choices=["low", "medium", "high", "xhigh", "max"],
        help="Anthropic only: the effort, sent as output_config.effort",
    )
    p.add_argument("--api-version", help="Anthropic only: the anthropic-version header (pinned)")
    p.add_argument(
        "--poll-every", type=float, default=60.0, help="seconds between looks at a batch (60)"
    )
    p.add_argument("--adopt-batch", help="a batch whose creation was not confirmed, to use it")
    p.add_argument(
        "--resubmit-unconfirmed",
        action="store_true",
        help="send again the requests of a batch that was checked not to exist",
    )
    p.add_argument("--api-key-env", help="the NAME of the variable that holds the key, if any")
    which = p.add_mutually_exclusive_group(required=True)
    which.add_argument("--works", choices=["pilot", "gold", "population"], help="which works")
    which.add_argument("--ids", help="a file of work ids, one per line")
    p.add_argument(
        "--slice", type=int, help="with --works population: only this slice (from 1), in id order"
    )
    p.add_argument(
        "--slice-size", type=int, default=10_000, help="works per slice of the population (10000)"
    )
    p.add_argument(
        "--same-as",
        metavar="RUN_DIR",
        help="refuse to run unless every fixed setting equals this run's (the gold run's)",
    )
    p.add_argument(
        "--freeze", help="the freeze file whose hashes, model and settings must also match"
    )
    p.add_argument(
        "--warm-up-factor",
        type=float,
        default=1.0,
        help="a batch run's warm-up text, as a multiple of its longest text in characters (1.0)",
    )
    p.add_argument("--version", help="the design version for pilot and gold (default: newest)")
    p.add_argument("--variables", nargs="+", help="only these variables (default: all)")
    p.add_argument("--call-limit", type=int, required=True, help="the most calls in the ledger")
    p.add_argument("--token-limit", type=int, help="the most tokens, input and output")
    p.add_argument("--cost-limit", type=float, help="the most USD (needs the prices)")
    p.add_argument("--price-in", type=float, help="USD per million input tokens")
    p.add_argument("--price-out", type=float, help="USD per million output tokens")
    p.add_argument("--prices-read-on", help="the date the prices were read (YYYY-MM-DD)")
    p.add_argument(
        "--prices", help="a price table file (reliacode's PriceTable as JSON), with cache prices"
    )
    p.add_argument("--temperature", type=float, default=0.0)
    p.add_argument(
        "--no-temperature",
        action="store_true",
        help="send no temperature (for a model that refuses it); recorded as not sent",
    )
    p.add_argument("--seed", type=int)
    p.add_argument(
        "--extra-body",
        help="extra request fields as a JSON object (routing, reasoning); recorded in the ledger",
    )
    p.add_argument("--max-tokens", type=int, help="a limit on each answer's tokens")
    p.add_argument("--no-structured-output", action="store_true", help="send no JSON schema")
    p.add_argument("--attempts", type=int, default=2, help="answers per code (2)")
    p.add_argument(
        "--recipe",
        choices=["per_variable", "per_unit"],
        default="per_variable",
        help="one call per variable (default), or one call per work with the codebook's rules",
    )
    p.add_argument("--part-size", type=int, default=200, help="works per part (200)")
    p.add_argument(
        "--model-revision", help="the weights' commit, when the server serves pinned weights"
    )
    p.add_argument(
        "--context-tokens", type=int, help="the server's context; longer calls are refused"
    )
    p.add_argument(
        "--answer-reserve", type=int, default=256, help="tokens kept for the answer (256)"
    )
    p.add_argument("--workers", type=int, default=1, help="calls sent at once (1)")
    p.add_argument(
        "--tokenizer", help="a Hugging Face tokenizer for exact counts (needs transformers)"
    )
    p.add_argument(
        "--units", help="a Parquet of id, title, abstract to read instead of the works table"
    )
    p.add_argument("--run-dir", help="where the run goes (default data/interim/tags/<run id>)")
    p.add_argument("--server-json", help="a JSON describing the server, kept in the manifest")
    p.add_argument("--longest-unit-json", help="a JSON of the population's longest unit")
    p.add_argument(
        "--load-secret",
        action="store_true",
        help="load the --api-key-env variable from the secrets file into this process only",
    )
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--dry-run", action="store_true", help="count the work; make no call")
    p.set_defaults(func=cmd_tag)

    p = sub.add_parser("codebook", help="validate the codebook (reliacode) and print its hash")
    p.add_argument("--path", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.set_defaults(func=cmd_codebook)

    p = sub.add_parser("sample-language", help="a seeded sample for checking declared languages")
    p.add_argument("--table", help="the works table (default data/interim/works.parquet)")
    p.add_argument("--out", help="the CSV (default data/interim/language_check.csv)")
    p.add_argument("--n", type=int, default=50, help="sample size (default 50)")
    p.add_argument("--seed", type=int, default=20261111, help="random seed (default 20261111)")
    p.add_argument("--strata", help="write the strata (sizes and sample counts) as JSON here")
    p.add_argument("--force", action="store_true", help="replace an existing sample file")
    p.set_defaults(func=cmd_sample_language)

    journals = sub.add_parser("journals", help="validate, verify or extend data/journals.csv")
    jsub = journals.add_subparsers(dest="journals_command", required=True)
    p = jsub.add_parser("validate", help="check the list (no network)")
    p.set_defaults(func=cmd_journals_validate)
    p = jsub.add_parser("verify", help="check rows against OpenAlex (free lookups)")
    p.add_argument("--include", default="yes,pending", help="which include values to check")
    p.add_argument("--write", action="store_true", help="fill ISSN-L, ISSNs, source id, publisher")
    p.add_argument("--report", help="write a CSV report here")
    p.set_defaults(func=cmd_journals_verify)
    p = jsub.add_parser("propose", help="propose Communication-subfield journals (group-bys)")
    p.add_argument("--min-works", type=int, default=200)
    p.add_argument("--min-share", type=float, default=0.5)
    p.add_argument("--write", action="store_true", help="append proposals as include=pending")
    p.add_argument("--evidence", help="write the candidates' evidence CSV here")
    p.add_argument(
        "--from-evidence", type=Path, help="re-merge from a saved evidence CSV (no API calls)"
    )
    p.add_argument("--pool", help="write every checked source, with its share, here")
    _add_dates(p, year=False)
    p.set_defaults(func=cmd_journals_propose)
    p = jsub.add_parser("sjr", help="add the SJR Communication category (free OpenAlex lookups)")
    p.add_argument("--csv", type=Path, required=True, help="the SCImago export (semicolon CSV)")
    p.add_argument("--write", action="store_true", help="write the merged list")
    p.add_argument("--report", help="write one row per SJR journal, with its match, here")
    p.add_argument("--cache", help="a JSON file of ISSN lookups to reuse and extend (for re-runs)")
    p.set_defaults(func=cmd_journals_sjr)
    p = jsub.add_parser("apply-review", help="apply the decisions of a review file")
    p.add_argument("--review", help="the review CSV (default results/low_share_review.csv)")
    p.add_argument("--write", action="store_true", help="save the changes (default: a dry run)")
    p.set_defaults(func=cmd_journals_apply_review)
    p = jsub.add_parser(
        "search-unmatched", help="search OpenAlex by title for unmatched SJR journals"
    )
    p.add_argument("--write", action="store_true", help="include the confident matches")
    p.add_argument("--report", help="write one row per search, with its best candidate, here")
    p.set_defaults(func=cmd_journals_search_unmatched)
    p = jsub.add_parser(
        "identify", help="check the ISSN-less sources said yes to, and include those that pass"
    )
    p.add_argument(
        "--search", help="the title-search file (default results/title_search_unmatched.csv)"
    )
    p.add_argument("--sjr-csv", help="the SJR export (default: the newest in data/external/)")
    p.add_argument("--report", help="write the identity table here")
    p.add_argument("--write", action="store_true", help="include the sources that pass")
    p.set_defaults(func=cmd_journals_identify)
    p = jsub.add_parser(
        "include-source",
        help="include ISSN-less sources that fail the gate, on the maintainer's decision",
    )
    p.add_argument("source_id", nargs="+", help="the OpenAlex source ids the maintainer included")
    p.add_argument("--decided-on", required=True, help="the date of the decision, YYYY-MM-DD")
    p.add_argument(
        "--search", help="the title-search file (default results/title_search_unmatched.csv)"
    )
    p.add_argument("--identity", help="the identity table (default results/source_identity.csv)")
    p.add_argument("--write", action="store_true", help="save the changes (default: a dry run)")
    p.set_defaults(func=cmd_journals_include_source)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    paths = Paths(args.data_dir) if args.data_dir else Paths.default()
    try:
        return args.func(args, paths)
    except StopHarvest as exc:
        print(f"stopped: {exc}", file=sys.stderr)
        return EXIT_BUDGET
    except (
        MissingKeyError,
        JournalListError,
        ExclusionsError,
        RawDirUnavailable,
        FileNotFoundError,
        FileExistsError,
        ValueError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    except OpenAlexError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
