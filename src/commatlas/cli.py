"""Command line: ``commatlas usage | count | harvest | check | estimate | normalize |
sample-language | journals ...``.

Exit codes: 0 success, 1 an error, 2 bad input or a list that fails validation, 3 a budget stop,
4 an estimate over a limit set with --limit-works or --limit-gzip-gb.
"""

from __future__ import annotations

import argparse
import csv
import json
import shlex
import sys
from collections import Counter
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from commatlas import __version__
from commatlas.client import OpenAlexClient, OpenAlexError, StopHarvest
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
    from commatlas.normalize import NormalizeError, normalize, write_summary  # pyarrow

    out = Path(args.out) if args.out else paths.interim / "works.parquet"
    summary_path = Path(args.summary) if args.summary else out.with_name(f"{out.stem}_summary.json")
    dates = _dates(args)
    exclusions = load_exclusions(paths.exclusions)
    try:
        summary = normalize(
            load_journals(paths.journals),
            paths.raw,
            out,
            dates=dates,
            exclusions=exclusions,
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
    print(f"  gold-set population: {d['gold_population']}")
    print(f"  license group (D4, primary location since D5): {d['license_group']}")
    print(f"  summary -> {summary_path}")
    return 0


def cmd_quality(args: argparse.Namespace, paths: Paths) -> int:
    """Review lists for the maintainer and the rule-based exclusions (P15 D1 and D2)."""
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
    """Draw the pilot and the gold set and write their coding sheets (P15 D10)."""
    import reliacode

    from commatlas.codebook import DEFAULT_CODEBOOK, coding_columns, label, load
    from commatlas.coding import sheet_columns
    from commatlas.sample import (
        DESIGN_COLUMNS,
        coding_sheet,
        gold_population,
        sample_gold,
        write_rows,
    )

    table = Path(args.table) if args.table else paths.interim / "works.parquet"
    try:
        codebook = load(Path(args.codebook) if args.codebook else DEFAULT_CODEBOOK)
    except (reliacode.CodebookError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    cells = gold_population(table)
    design, alloc = sample_gold(
        cells, n=args.n, pilot=args.pilot, minimum=args.min_per_cell, seed=args.seed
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
        for name in ("pilot", "gold")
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
        weight = a["population"] / a["gold"] if a["gold"] else 0
        print(f"  {cell:<12}{a['population']:>11}{a['gold']:>6}{weight:>9.1f}{a['pilot']:>7}")
    print(
        f"wrote {design_path} (ids and weights), {coding}/pilot_{args.version}.csv "
        f"({len(sheets['pilot'])}) and gold_{args.version}.csv ({len(sheets['gold'])}); "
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
    """Rewrite blank CSV coding sheets from the design file, with the current codebook (P18):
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
    columns hidden (P18)."""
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
    try:
        codebook = _codebook(args)
        rows = read_sheet(path)
        design = read_design(paths.data / "gold" / f"samples_{args.version}.csv")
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
    """Agreement between two coders' sheets of one sample (provisional; see
    ``commatlas.agreement``): a tracked JSON of ids, codes and counts, a printed summary, and
    the coders' discussion workbook in data/interim/coding/ (gitignored, with titles and
    abstracts). Nothing is printed but ids, codes and counts."""
    import hashlib

    import reliacode

    from commatlas.agreement import compare, summary_lines, write_differences
    from commatlas.codebook import label
    from commatlas.coding import CodingError, check_rows, read_design, read_sheet

    version = _version(args, paths)
    files = [Path(args.coder_1), Path(args.coder_2)]
    try:
        codebook = _codebook(args)
        sheets = [read_sheet(f) for f in files]
        design = read_design(paths.data / "gold" / f"samples_{version}.csv")
    except (reliacode.CodebookError, CodingError, OSError) as exc:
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
    for line in summary_lines(result):
        print(line)
    out = Path(args.json) if args.json else paths.results / f"{sample}_{version}_agreement.json"
    record = {"design": f"samples_{version}.csv", **result.to_dict()}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out} (ids, codes and counts)")
    if args.no_differences:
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


def cmd_coding_guide(args: argparse.Namespace, paths: Paths) -> int:
    """Write the coder guide, docs/share/coder-guide.html, and print it to PDF with headless
    Chrome when one is installed (P18)."""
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
    """The weighted share of wrongly declared languages, from the filled sample (P15 D7)."""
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
    """Apply the maintainer's decisions in a review file (P18 task 1)."""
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
    """Search OpenAlex by title for the SJR journals no ISSN matched (P15 D4)."""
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
    """Check the ISSN-less sources the maintainer said yes to (P18 task 3), and include the ones
    that pass, harvested by source id."""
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
        help=f"uncompressed JSONL bytes per work (default {DEFAULT_BYTES_PER_WORK}, S1 smoke run)",
    )
    p.add_argument(
        "--gzip-ratio",
        type=float,
        default=DEFAULT_GZIP_RATIO,
        help=f"uncompressed / gzip size (default {DEFAULT_GZIP_RATIO}, S1 smoke run)",
    )
    p.add_argument("--top", type=int, default=25, help="list this many largest journals")
    p.add_argument("--limit-works", type=int, help="exit 4 if the estimate has more works")
    p.add_argument("--limit-gzip-gb", type=float, help="exit 4 if the gzip estimate is larger")
    p.add_argument("--json", help="write the estimate as JSON here")
    _add_dates(p, year=False)
    p.set_defaults(func=cmd_estimate)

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
    p.set_defaults(func=cmd_coding_check)
    p = csub.add_parser(
        "agree", help="agreement between two coders' sheets (provisional); never prints text"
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
    p.set_defaults(func=cmd_coding_agree)

    p = csub.add_parser("guide", help="write the coder guide (HTML, and PDF with Chrome)")
    p.add_argument("--out", help="the HTML file (default docs/share/coder-guide.html)")
    p.add_argument("--codebook", help="the codebook (default codebooks/commatlas_v0.yaml)")
    p.add_argument("--no-pdf", action="store_true", help="write the HTML only")
    p.set_defaults(func=cmd_coding_guide)

    p = sub.add_parser("language-check", help="weighted error rate of declared languages")
    p.add_argument("--sample", help="the filled CSV (default data/interim/language_check.csv)")
    p.add_argument("--json", help="write the result as JSON here")
    p.set_defaults(func=cmd_language_check)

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
