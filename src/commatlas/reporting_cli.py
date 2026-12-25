"""The ``commatlas reporting`` commands: the reporting study (``docs/reporting-study.md``).

In the order of the study: ``frame`` counts the population, ``list`` asks OpenAlex which works
have a text, ``draw`` fixes the orders, ``setup`` and ``download`` get the texts. Then the pilot:
``kit`` writes its pages and sheets, ``check-sheet`` checks a coder's sheet, ``read`` is the
model's reading, ``compare`` and ``decide`` settle the differences, ``freeze`` fixes the set-up.
Nothing here prints a title or a text: ids, counts,
codes and paths only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from commatlas import content, reporting, tei
from commatlas import reporting_coding as kit
from commatlas.client import OpenAlexError, StopHarvest
from commatlas.config import Paths, load_api_key, load_named_secret
from commatlas.usage import utc_now

EXIT_ERROR, EXIT_INPUT, EXIT_BUDGET, EXIT_DRIVE, EXIT_STOP = 1, 2, 3, 4, 5


def tracked(paths: Paths) -> Path:
    """The study's tracked files: ids, counts, the seed and the word list."""
    return paths.data / "reporting"


def local(paths: Paths) -> Path:
    """The study's local files (gitignored): the downloader's logs, the list pass, the runs."""
    return paths.interim / "reporting"


def store_link(paths: Paths) -> Path:
    """A link to the study's folder on the data drive (texts, index, reading pages, sheets)."""
    return local(paths) / "drive"


def store(paths: Paths) -> content.Store:
    found = content.Store(store_link(paths))
    found.check()
    return found


def orders_path(paths: Paths) -> Path:
    return tracked(paths) / "orders_v1.csv"


def _print_cells(table: dict[str, dict[str, int]]) -> None:
    print(f"  {'group':<18}" + "".join(f"{p:>11}" for p in reporting.PERIODS) + f"{'all':>9}")
    for group, row in table.items():
        line = "".join(f"{row[p]:>11,}" for p in reporting.PERIODS)
        print(f"  {group:<18}{line}{sum(row.values()):>9,}")


def cmd_frame(args: argparse.Namespace, paths: Paths) -> int:
    works = reporting.frame(Path(args.works))
    print(f"the frame: {len(works):,} works in {len({w.source_id for w in works}):,} journals")
    _print_cells(reporting.cell_table(works))
    return 0


def cmd_list(args: argparse.Namespace, paths: Paths) -> int:
    from commatlas.cli import _client

    works = reporting.frame(Path(args.works))
    out = local(paths) / "content_list.csv"
    ids = [w.id for w in works]
    todo = [i for i in ids if i not in reporting.read_content_list(out)]
    calls = -(-len(todo) // reporting.IDS_PER_CALL)
    print(f"the list pass: {len(todo):,} works to ask, {calls} calls, ${calls * 0.0001:.4f}")
    if args.dry_run:
        print("dry run: no call made")
        return 0
    client = _client(args, paths, "reporting-list")
    listed = reporting.content_list(client, ids, out, echo=lambda s: print(s, flush=True))
    with_text = sum(1 for i in ids if listed[i]["has_xml"] == "1")
    share = with_text / len(ids)
    print(f"with a text: {with_text:,} of {len(ids):,} ({share:.1%})")
    if share < reporting.MIN_TEXT_SHARE:
        print(f"STOP: under {reporting.MIN_TEXT_SHARE:.0%} of the frame", file=sys.stderr)
        return EXIT_STOP
    return 0


def cmd_draw(args: argparse.Namespace, paths: Paths) -> int:
    table = Path(args.works)
    works = reporting.frame(table)
    source = local(paths) / "content_list.csv"
    listed = reporting.read_content_list(source)
    drawn = reporting.draw(works, listed)
    out = orders_path(paths)
    if out.exists() and not args.check:
        print(f"error: {out} exists; the orders are drawn once (--check compares)", file=sys.stderr)
        return EXIT_INPUT
    if args.check:
        tmp = local(paths) / "orders_check.csv"
        same = reporting.write_orders(tmp, drawn.rows) == _sha(out)
        tmp.unlink()
        print(f"the orders drawn again: {'the same file' if same else 'DIFFERENT'}")
        return 0 if same else 1
    digest = reporting.write_orders(out, drawn.rows)
    times = sorted(r["read_utc"] for r in listed.values())
    record: dict[str, Any] = {
        "what": "The frame, the seed and the orders of the reporting study, fixed before any "
        "text was downloaded (docs/reporting-study.md). Counts only.",
        "version": reporting.FRAME_VERSION,
        "works_table_sha256": _sha(table),
        "frame_rule": "tagged = 1, empirical = empirical, primary_license in "
        f"{', '.join(reporting.OPEN_LICENSES)}, record_status = current, language = en",
        "seed": reporting.SEED,
        "order_rule": "in each cell, by the SHA-256 (hexadecimal) of 'SEED:ID'",
        "listed_utc": [times[0], times[-1]],
        "drawn_utc": f"{utc_now():%Y-%m-%dT%H:%M:%SZ}",
        "orders_file": out.name,
        "orders_sha256": digest,
        **drawn.counts,
    }
    frame_file = tracked(paths) / "frame_v1.json"
    frame_file.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    c = drawn.counts
    print(
        f"ordered {c['ordered']:,} of {c['frame']:,} works; sample {c['sample']:,}, pilot "
        f"{c['pilot']}; {out} and {frame_file}"
    )
    print(
        f"  {'group':<18}{'period':<11}{'frame':>7}{'no text':>9}{'license':>9}{'gone':>6}"
        f"{'ordered':>9}{'sample':>8}{'pilot':>7}"
    )
    for r in c["cells"]:
        print(
            f"  {r['group']:<18}{r['period']:<11}{r['frame']:>7,}{r['no_text']:>9,}"
            f"{r['license_not_open_now']:>9,}{r['not_returned']:>6,}{r['ordered']:>9,}"
            f"{r['sample']:>8,}{r['pilot']:>7,}"
        )
    return 0


def cmd_setup(args: argparse.Namespace, paths: Paths) -> int:
    root = Path(args.folder)
    content.make_store(root)
    link = store_link(paths)
    link.parent.mkdir(parents=True, exist_ok=True)
    if not link.is_symlink():
        link.symlink_to(root, target_is_directory=True)
    store(paths)
    print(f"the study's folder is ready, and {link} leads to it")
    return 0


def _study_client(paths: Paths, run: str, cap: float) -> content.ContentClient:
    usage = content.StudyUsage(local(paths) / "usage_log.csv", paths.usage_log)
    return content.ContentClient(
        load_api_key(), usage, run_id=f"{utc_now():%Y%m%dT%H%M%SZ}-{run}", cap_usd=cap
    )


def _titles_and_abstracts(works: Path) -> tuple[dict[str, str], dict[str, str]]:
    """What a text is checked against, from the public version (kept in memory only)."""
    titles = {w.id: w.title for w in reporting.frame(works)}
    return titles, reporting.read_abstracts(works.with_name("abstracts.parquet"), titles)


def cmd_download(args: argparse.Namespace, paths: Paths) -> int:
    """Download the pilot's or the study's texts, slowly (see ``commatlas.content``)."""
    from commatlas.language import MethodB

    texts = store(paths)
    if not 0 < args.max_files <= content.MAX_FILES:
        raise reporting.ReportingError(f"a day has 1 to {content.MAX_FILES} files")
    lock = content.Lock(local(paths) / "download.lock")
    log = local(paths) / "download.log"
    if args.detach:
        holder = lock.holder()
        if holder:
            print(f"a downloader is running already (process {holder}); nothing was started")
            return EXIT_INPUT
        pid = content.detach(
            content.own_command(
                paths.data.resolve(),
                Path(args.works).resolve(),
                args.max_ineligible,
                args.max_other_language,
            ),
            log,
        )
        print(f"started on its own (process {pid}); its log is {log}")
        return 0
    if not lock.take():
        print(f"error: a downloader is running already (process {lock.holder()})", file=sys.stderr)
        return EXIT_INPUT
    try:
        titles, abstracts = _titles_and_abstracts(Path(args.works))
        part = "pilot" if args.pilot else "study"
        runner = content.Runner(
            client=_study_client(paths, f"reporting-{part}", content.CAP_USD),
            store=texts,
            orders=reporting.read_orders(orders_path(paths)),
            titles=titles,
            abstracts=abstracts,
            method_b=MethodB(),
            part=part,
            max_files=args.max_files,
            echo=lambda line: print(line, flush=True),
            wait=not args.no_wait,
            stop_file=local(paths) / "STOP",
            max_ineligible=args.max_ineligible,
            max_other_language=args.max_other_language,
        )
        runner.say(f"start: {len(runner.queue())} works of the {part} part to go")
        ended = runner.run()
        return {"done": 0, "limit": EXIT_BUDGET}.get(ended, EXIT_STOP)
    except content.DriveGone as exc:
        print(f"stopped: {exc}", file=sys.stderr, flush=True)
        return EXIT_DRIVE
    except StopHarvest as exc:
        print(f"stopped: {exc}", file=sys.stderr, flush=True)
        return EXIT_BUDGET
    except OpenAlexError as exc:
        print(f"stopped: {exc}", file=sys.stderr, flush=True)
        return EXIT_ERROR
    finally:
        lock.free()


def cmd_recheck(args: argparse.Namespace, paths: Paths) -> int:
    """Judge every file on the drive again, without a request. Only before the study's own
    texts: later, a changed verdict would change the sample."""
    from commatlas.language import MethodB

    texts = store(paths)
    if any(r["part"] == "study" for r in texts.rows().values()) and not args.study_too:
        raise reporting.ReportingError(
            "study texts are on the drive: a changed verdict would change the sample "
            "(--study-too, and say so in the study's plan)"
        )
    lock = content.Lock(local(paths) / "download.lock")
    if not lock.take():
        raise reporting.ReportingError("the downloader is running: stop it first")
    try:
        changed = content.recheck(texts, *_titles_and_abstracts(Path(args.works)), MethodB())
    finally:
        lock.free()
    for change, ids in changed.items():
        print(f"  {change}: {', '.join(ids)}")
    print(f"judged again: {len(texts.rows())} files, {sum(map(len, changed.values()))} changed")
    return 0


def _other_language_by_journal(rows: Any, works: Path, paths: Paths) -> dict[str, int]:
    """How many of the study's texts in another language each journal has, by its name."""
    import csv
    from collections import Counter

    source = {w.id: w.source_id for w in reporting.frame(works)}
    with paths.journals.open(newline="", encoding="utf-8") as handle:
        names = {r["openalex_source_id"]: r["name"] for r in csv.DictReader(handle)}
    found = [
        source[r["id"]]
        for r in rows.values()
        if r["part"] == "study" and r["reason"] == reporting.NOT_ENGLISH
    ]
    return dict(Counter(names.get(s, s) for s in found).most_common())


def cmd_status(args: argparse.Namespace, paths: Paths) -> int:
    """How far the downloads are: counts only, no request."""
    now = utc_now()
    texts = store(paths)
    done = content.progress(reporting.read_orders(orders_path(paths)), texts.rows(), now)
    holder = content.Lock(local(paths) / "download.lock").holder()
    usage = content.StudyUsage(local(paths) / "usage_log.csv", paths.usage_log)
    today = f"{now:%Y-%m-%d}"
    done["running"] = bool(holder)
    done["files_today_utc"] = usage.files_on(today)
    if args.works:
        done["other_language_by_journal"] = _other_language_by_journal(
            texts.rows(), Path(args.works), paths
        )
    if args.json:
        print(json.dumps(done, indent=2))
        return 0
    print(
        f"{done['study_eligible']:,} of 1,000 study texts ({done['study_left']:,} to go) and "
        f"{done['pilot_files']} pilot files; {done['gz_megabytes']} MB on the drive"
    )
    print(f"  today (UTC): {done['files_today_utc']} files of at most {content.MAX_FILES}")
    print(f"  replaced: {done['replaced_by_reason'] or 'none'}")
    share = done["unusable"]
    print(
        f"  the study's texts: {share['other_language']} of {share['tried']} in another language "
        f"({share['other_language_share']:.1%}, limit 25%); {share['ineligible']} of the English "
        f"ones not eligible ({share['ineligible_share']:.1%}, limit 15%)"
    )
    for name in ("other_language_by_cell", "other_language_by_journal"):
        if done.get(name):
            print(f"  {name.replace('_', ' ')}: {done[name]}")
    print(f"  the last day is expected on {done['expected_last_day_utc']} (UTC)")
    print(f"  the downloader is {f'running (process {holder})' if holder else 'NOT running'}")
    log = local(paths) / "download.log"
    if log.is_file():
        lines = log.read_text(encoding="utf-8").splitlines()
        print(f"  its last line: {lines[-1] if lines else ''}")
    return 0


def cmd_key_scan(args: argparse.Namespace, paths: Paths) -> int:
    """Search files for the OpenAlex key and for signed addresses; print counts, never a match."""
    found = content.scan_for_key([Path(p) for p in args.paths], load_api_key())
    print(
        f"scanned {found['files']:,} files ({found['bytes'] / 1e6:.1f} MB): the key in "
        f"{found['key']}, a key or signature parameter with a value in {found['parameter']}"
    )
    return 0 if not found["key"] and not found["parameter"] else 1


# -- the pilot: pages, sheets, the model's reading, the differences --------------------------------


def pilot_dir(paths: Paths) -> Path:
    """The pilot's pages, sheets and checks: beside the texts, on the data drive."""
    return store(paths).root / "pilot"


def _pilot_ids(paths: Paths) -> list[str]:
    ids = content.pilot_ids(reporting.read_orders(orders_path(paths)), store(paths).rows())
    if len(ids) != sum(reporting.PILOT.values()):
        raise reporting.ReportingError(f"{len(ids)} pilot works have an eligible text, not 20")
    return kit.sheet_order(ids, "pilot")


def _study_codebook() -> tuple[Any, str]:
    from commatlas.codebook import label, load

    codebook = load(kit.CODEBOOK)
    return codebook, label(codebook)


def _coders(paths: Paths) -> list[str]:
    path = pilot_dir(paths) / "coders.json"
    if not path.is_file():
        raise reporting.ReportingError("no sheet was made yet: run `commatlas reporting kit`")
    return list(json.loads(path.read_text(encoding="utf-8")))


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1) + "\n", encoding="utf-8")


def cmd_kit(args: argparse.Namespace, paths: Paths) -> int:
    """The pilot's reading pages, the coder guide and one sheet per coder."""
    texts, folder, ids = store(paths), pilot_dir(paths), _pilot_ids(paths)
    codebook, label = _study_codebook()
    terms = kit.Terms(kit.read_terms(tracked(paths) / "terms_v1.csv"))
    titles = {w.id: w.title for w in reporting.frame(Path(args.works))}
    coders = sorted(set(args.coder))
    for coder in coders:
        sheet = folder / "sheets" / f"{coder}.xlsx"
        kit.write_sheet(sheet, ids, codebook, coder=coder, label=label, pages="../pages")
        print(f"  {coder}: {sheet}")
    pages = folder / "pages"
    pages.mkdir(parents=True, exist_ok=True)
    for n, w in enumerate(ids, start=1):
        page = kit.reading_page(w, n, titles.get(w, ""), tei.parse(texts.read(w)), terms)
        (pages / f"{w}.html").write_text(page, encoding="utf-8")
    (pages / "index.html").write_text(kit.index_page(ids), encoding="utf-8")
    (folder / "guide.html").write_text(kit.guide_page(codebook, label), encoding="utf-8")
    _write_json(folder / "coders.json", coders)
    print(f"  {len(ids)} pages: {pages / 'index.html'}")
    print(f"  the coder guide: {folder / 'guide.html'} ({label})")
    return 0


def cmd_check_sheet(args: argparse.Namespace, paths: Paths) -> int:
    """Check a coder's sheet. Prints ids, variables and counts; never a note."""
    from commatlas.coding import read_sheet

    folder = pilot_dir(paths)
    sheet = folder / "sheets" / f"{args.coder}.xlsx"
    if not sheet.is_file():
        raise reporting.ReportingError(f"there is no sheet of {args.coder}")
    codebook, label = _study_codebook()
    done = kit.check_sheet(read_sheet(sheet), _pilot_ids(paths), codebook)
    if done.coder and done.coder != args.coder:
        done.problems.append(f"the sheet is {done.coder}'s, not {args.coder}'s")
    if done.label != label:
        done.problems.append("the sheet was made for another version of the codebook")
    for problem in done.problems:
        print(f"  {problem}")
    complete = not done.problems
    record = {
        "coder": args.coder,
        "complete": complete,
        "checked_utc": f"{utc_now():%Y-%m-%dT%H:%M:%SZ}",
        "sheet_sha256": _sha(sheet),
        "codebook": done.label,
        "works": len(done.codes),
        "cannot_code": done.cannot_code,
        "cells_filled_by_the_rules": done.filled,
        "works_with_a_note": done.notes,
        "minutes": done.minutes,
        "median_minutes": done.median_minutes(),
    }
    checks = folder / "checks"
    _write_json(checks / f"{args.coder}.check.json", record)
    if complete:
        _write_json(checks / f"{args.coder}.codes.json", done.codes)
    print(
        f"{args.coder}: {len(done.codes)} works coded, {len(done.cannot_code)} not codable, "
        f"{done.filled} cells filled by the rules, median {record['median_minutes']} minutes; "
        + ("complete" if complete else f"{len(done.problems)} problems")
    )
    return 0 if complete else EXIT_ERROR


def runs_dir(paths: Paths) -> Path:
    return local(paths) / "runs"


def cmd_read(args: argparse.Namespace, paths: Paths) -> int:
    """The model reads the pilot's works, after every coder's sheet has passed its check."""
    from commatlas import reporting_model as model
    from commatlas import tagging

    texts, folder, ids = store(paths), pilot_dir(paths), _pilot_ids(paths)
    codebook, label = _study_codebook()
    settings = model.frozen_settings(Path(args.freeze), args.run_id, args.setup)
    prices = tagging.load_prices(Path(args.prices))
    titles = {w.id: w.title for w in reporting.frame(Path(args.works))}
    units = [(w, tei.full_text(titles.get(w, ""), tei.parse(texts.read(w)))) for w in ids]
    prompt = tagging.unit_prompt(codebook, tagging.variable_names(codebook, settings))
    lengths = sorted(len(t) for _, t in units)
    print(
        f"run {args.run_id}: {len(units)} works, {lengths[len(lengths) // 2]:,} characters in the "
        f"middle one and {lengths[-1]:,} in the longest; {label}; unit prompt {prompt.hash}; "
        f"{settings.model}, effort {settings.effort}, answers up to {settings.max_tokens:,} tokens"
    )
    waiting = model.waiting_for(_coders(paths), folder / "checks", folder / "sheets")
    if args.dry_run:
        print(f"dry run: nothing is sent; waiting for: {', '.join(waiting) or 'nobody'}")
        return 0
    if not waiting and not load_named_secret(settings.api_key_env or ""):
        raise reporting.ReportingError(f"{settings.api_key_env} is not in the secrets file")
    try:
        done = model.read_works(
            codebook,
            units,
            runs_dir(paths),
            settings,
            prices,
            kind="reporting pilot",
            waiting=waiting,
            run_limit=model.RUN_LIMITS[args.setup],
            echo=lambda line: print(line, flush=True),
        )
    except tagging.TaggingError as exc:
        raise reporting.ReportingError(str(exc)) from exc
    counts = model.run_counts(done.run_dir)
    tokens = [w["prompt_tokens"] for w in counts["works"].values()]
    print(
        f"{done.outcome.pairs_done} of {done.outcome.pairs_total} codes, missing "
        f"{counts['missing'] or 0}; cut off at the answer limit: "
        f"{len(counts['cut_off_at_the_limit'])}; prompt tokens {sum(tokens):,}, the longest "
        f"{max(tokens, default=0):,}; cost ${counts['cost_usd']:.4f}"
    )
    if done.outcome.stopped:
        print(f"stopped ({done.outcome.stopped}: {done.outcome.detail}); run it again to resume")
        return EXIT_BUDGET
    return 0


def _sides(paths: Paths, run_id: str) -> dict[str, Any]:
    """Every checked coder's codes, and the model's."""
    from commatlas import reporting_model as model

    checks = pilot_dir(paths) / "checks"
    waiting = model.waiting_for(_coders(paths), checks, pilot_dir(paths) / "sheets")
    if waiting:
        raise reporting.ReportingError(f"no checked sheet from {', '.join(waiting)}")
    sides: dict[str, Any] = {
        c: json.loads((checks / f"{c}.codes.json").read_text(encoding="utf-8"))
        for c in _coders(paths)
    }
    sides[kit.MODEL] = model.run_codes(runs_dir(paths) / run_id)
    if not sides[kit.MODEL]:
        raise reporting.ReportingError(f"run {run_id} has no codes yet")
    return sides


def _print_table(rows: list[dict[str, Any]], one: str, two: str) -> None:
    print(f"  {'variable':<22}{'works':>6}{'both n/a':>10}{'differ':>8}   {one} | {two}")
    for r in rows:
        shown = [", ".join(f"{c} {n}" for c, n in r[k].items()) for k in ("one", "two")]
        print(
            f"  {r['variable']:<22}{r['works']:>6}{r['both_not_applicable']:>10}{r['differ']:>8}   "
            f"{shown[0]} | {shown[1]}" + (f", no code {r['two_no_code']}" * bool(r["two_no_code"]))
        )


def cmd_compare(args: argparse.Namespace, paths: Paths) -> int:
    """The people's codes beside the model's, in counts, and the sheet of differences; with
    ``--decided``, the decided codes beside a later reading."""
    codebook, _ = _study_codebook()
    names = [v.name for v in codebook.variables]
    folder, sides = pilot_dir(paths), _sides(paths, args.run_id)
    if args.decided:
        path = folder / "checks" / "decided.codes.json"
        if not path.is_file():
            raise reporting.ReportingError("no decided codes yet: run `commatlas reporting decide`")
        decided = json.loads(path.read_text(encoding="utf-8"))
        rows = kit.table(decided, sides[kit.MODEL], codebook)
        _print_table(rows, "decided", "model")
        _write_json(folder / "checks" / f"{args.run_id}.against_decided.json", rows)
        far = [r["variable"] for r in rows if r["differ"] > reporting.MAX_PILOT_DIFFERENCES]
        if far:
            print(f"stop for a decision: more than 5 of the works differ in {', '.join(far)}")
            return EXIT_STOP
        return 0
    for coder in [s for s in sides if s != kit.MODEL]:
        rows = kit.table(sides[coder], sides[kit.MODEL], codebook)
        _print_table(rows, coder, "model")
        _write_json(folder / "checks" / f"{args.run_id}.against_{coder}.json", rows)
    found = kit.differences(sides, names)
    out = folder / "sheets" / "differences.xlsx"
    kit.write_differences(out, found, codebook, list(sides), pages="../pages")
    works = len({d.id for d in found})
    print(f"{len(found)} cells to decide, in {works} works: {out}")
    return 0


def cmd_decide(args: argparse.Namespace, paths: Paths) -> int:
    """Check the decided differences and write the final codes of the pilot."""
    from commatlas.coding import read_sheet

    codebook, _ = _study_codebook()
    names = [v.name for v in codebook.variables]
    folder, sides = pilot_dir(paths), _sides(paths, args.run_id)
    sheet = folder / "sheets" / "differences.xlsx"
    if not sheet.is_file():
        raise reporting.ReportingError("there is no sheet of differences yet")
    found = kit.differences(sides, names)
    decided, kinds, problems = kit.check_decisions(read_sheet(sheet), found, codebook)
    final, still_open = kit.settle(sides, names, decided)
    if not problems:
        problems = [f"{w} {v}: a decision made it apply; it needs a code" for w, v in still_open]
        for w, row in final.items():
            problems += [f"{w}: {v} {why}" for v, why in kit.rule_problems(row)]
    for problem in problems:
        print(f"  {problem}")
    by_kind = {k: sum(n for (_, kind), n in kinds.items() if kind == k) for k in kit.DECISIONS}
    print(f"{len(decided)} of {len(found)} decided: {by_kind}; {len(problems)} problems")
    if problems:
        return EXIT_ERROR
    _write_json(folder / "checks" / "decided.codes.json", final)
    counts = [{"variable": v, "decision": k, "cells": n} for (v, k), n in sorted(kinds.items())]
    _write_json(folder / "checks" / "decisions.json", counts)
    return 0


def _setup_runs(args: argparse.Namespace, paths: Paths) -> dict[str, dict[str, Any]]:
    """The codes of the three readings, each checked against its set-up and the codebook."""
    from commatlas import reporting_model as model

    _, label = _study_codebook()
    runs = {}
    for setup in model.SETUPS:
        run_dir = runs_dir(paths) / f"setup-{setup}"
        settings = model.frozen_settings(Path(args.freeze), run_dir.name, setup)
        if not model.made_with(run_dir, settings):
            raise reporting.ReportingError(
                f"there is no reading {run_dir.name} with set-up {setup}"
            )
        held = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        if held["codebook"] != label:
            raise reporting.ReportingError(f"{run_dir.name} was not made with {label}")
        runs[setup] = model.run_codes(run_dir)
    return runs


def cmd_choose(args: argparse.Namespace, paths: Paths) -> int:
    """The choice among the set-ups: the sheet of new differences, which names no set-up; its
    check; and, only after it, the table and what the rule says."""
    from commatlas import reporting_choice as choice
    from commatlas import reporting_model as model
    from commatlas.coding import read_sheet

    codebook, _ = _study_codebook()
    names = [v.name for v in codebook.variables]
    checks = pilot_dir(paths) / "checks"
    sheet = pilot_dir(paths) / "sheets" / "new_differences.xlsx"
    first = pilot_dir(paths) / "sheets" / "differences.xlsx"
    before, final_path = checks / "decided.codes.json", checks / "setups.decided.codes.json"
    if not before.is_file() or not first.is_file():
        raise reporting.ReportingError("the first differences are not decided yet")
    runs = _setup_runs(args, paths)
    decided = json.loads(before.read_text(encoding="utf-8"))
    seen: dict[tuple[str, str], set[str]] = {}
    for r in read_sheet(first):
        sides = [r.get(s) or "" for s in (*_coders(paths), kit.MODEL)]
        seen[(r["id"], r["variable"])] = set(sides)
    asked = choice.new_differences(decided, runs.values(), codebook, seen)
    if args.step == "sheet":
        choice.write_sheet(sheet, asked, codebook, pages="../pages")
        print(f"{len(asked)} cells to decide, in {len({a.id for a in asked})} works: {sheet}")
        return 0
    if args.step == "decide":
        if not sheet.is_file():
            raise reporting.ReportingError("there is no sheet of new differences yet")
        rows = read_sheet(sheet)
        known = {(a.id, a.variable) for a in asked}
        added = [
            choice.Asked(r["id"], r["variable"], "", ())
            for r in rows
            if (r["id"], r["variable"]) not in known and r["id"] in decided
        ]
        decisions, kinds, problems = choice.check_sheet(rows, [*asked, *added], codebook)
        final, still_open = choice.settle(decided, names, decisions)
        new = [c for c in still_open if c not in {(a.id, a.variable) for a in added}]
        if not problems and new:
            more = [*asked, *added, *(choice.Asked(w, v, "", ()) for w, v in new)]
            kept = {(r["id"], r["variable"]): r for r in rows}
            choice.write_sheet(sheet, more, codebook, pages="../pages", kept=kept)
            problems = [
                f"{w} {v}: a decision made it apply; its row is on the sheet" for w, v in new
            ]
        if not problems:
            for w, row in final.items():
                problems += [f"{w}: {v} {why}" for v, why in kit.rule_problems(row)]
        for problem in problems:
            print(f"  {problem}")
        by_kind = {k: sum(n for (_, kind), n in kinds.items() if kind == k) for k in kit.DECISIONS}
        print(f"{len(decisions)} decided: {by_kind}; {len(problems)} problems")
        if problems:
            return EXIT_ERROR
        _write_json(final_path, final)
        counts = [{"variable": v, "decision": k, "cells": n} for (v, k), n in sorted(kinds.items())]
        _write_json(checks / "setups.decisions.json", counts)
        return 0
    if not final_path.is_file():
        raise reporting.ReportingError(
            "the new differences are not decided yet: no set-up is shown"
        )
    final = json.loads(final_path.read_text(encoding="utf-8"))
    tables = {s: kit.table(final, codes, codebook) for s, codes in runs.items()}
    scores = {s: choice.score(final, codes) for s, codes in runs.items()}
    print(f"  {'differ / count':<24}" + "".join(f"{s:>10}" for s in runs))
    for i, name in enumerate(names):
        cells = [
            f"{t[i]['differ']} / {t[i]['works'] - t[i]['both_not_applicable']}"
            for t in tables.values()
        ]
        print(f"  {name:<24}" + "".join(f"{c:>10}" for c in cells))
    print(f"  {'works that differ':<24}" + "".join(f"{s.works:>10}" for s in scores.values()))
    print(f"  {'cells that differ':<24}" + "".join(f"{s.cells:>10}" for s in scores.values()))
    dirs = {s: runs_dir(paths) / f"setup-{s}" for s in runs}
    size = sum(sum(n) for n in reporting.SAMPLE.values())
    prices = {s: model.cost_per_work(d) * size for s, d in dirs.items()}
    print(f"  {f'USD for {size:,} works':<24}" + "".join(f"{p:>10.2f}" for p in prices.values()))
    better, dearer = choice.choose(scores["a"], scores["b"], scores["c"])
    print(f"the better of a and b is {better}; c " + ("may replace it" if dearer else "does not"))
    for s, rows in tables.items():
        _write_json(checks / f"setup-{s}.against_decided.json", rows)
        far = [r["variable"] for r in rows if r["differ"] > reporting.MAX_PILOT_DIFFERENCES]
        if far:
            print(f"{s}: more than 5 of the works differ in {', '.join(far)}")
    summary = {
        s: {
            "works": scores[s].works,
            "cells": scores[s].cells,
            "usd_for_the_sample": round(prices[s], 2),
        }
        for s in runs
    }
    record = {"setups": summary, "better_of_a_and_b": better, "c_may_replace_it": dearer}
    _write_json(checks / "setups.choice.json", record)
    return 0


def cmd_freeze(args: argparse.Namespace, paths: Paths) -> int:
    """Write the study's frozen set-up, once, after the last reading of the pilot. A set-up that
    the rule for choosing does not give is refused, unless ``--departure`` says where the plan
    names it."""
    import subprocess

    from commatlas import reporting_model as model

    codebook, label = _study_codebook()
    choice = _choice_record(paths)
    if choice is not None:
        allowed = {choice["better_of_a_and_b"], *("c" if choice["c_may_replace_it"] else "")}
        if args.setup not in allowed and not args.departure:
            raise reporting.ReportingError(
                f"the rule for choosing does not give set-up {args.setup}: --departure names the "
                "place in the plan that says why it is taken"
            )
    if args.comparison == args.setup:
        raise reporting.ReportingError("the comparison is the study's set-up itself")
    study = _setup_record(args, paths, codebook, label, args.run_id, args.setup)
    comparison = None
    if args.comparison:
        run_id = f"setup-{args.comparison}"
        comparison = _setup_record(args, paths, codebook, label, run_id, args.comparison)
    today = f"{utc_now():%Y-%m-%d}"
    out = tracked(paths) / f"freeze_{today}.json"
    if list(tracked(paths).glob("freeze_*.json")):
        raise reporting.ReportingError("the set-up is frozen already")
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    record = model.freeze_record(
        codebook,
        study,
        comparison,
        today=today,
        commit=commit,
        prices=Path(args.prices),
        choice=choice,
        departure=args.departure,
        sample_limit_usd=args.sample_limit,
    )
    _write_json(out, record)
    print(f"wrote {out}")
    return 0


def _setup_record(
    args: argparse.Namespace, paths: Paths, codebook: Any, label: str, run_id: str, setup: str
) -> dict[str, Any]:
    """One set-up for the frozen record, from its reading of the pilot, which must be complete,
    made with this codebook and these settings, and compared with the decided codes."""
    from commatlas import reporting_model as model

    run_dir = runs_dir(paths) / run_id
    manifest_path = run_dir / "manifest.json"
    if not manifest_path.is_file():
        raise reporting.ReportingError(f"there is no run {run_id}")
    if json.loads(manifest_path.read_text(encoding="utf-8"))["codebook"] != label:
        raise reporting.ReportingError(f"run {run_id} was not made with {label}")
    compared = pilot_dir(paths) / "checks" / f"{run_id}.against_decided.json"
    if not compared.is_file():
        raise reporting.ReportingError("compare the run with the decided codes first (--decided)")
    settings = model.frozen_settings(Path(args.freeze), run_id, setup)
    if not model.made_with(run_dir, settings):
        raise reporting.ReportingError(f"run {run_id} was not made with set-up {setup}")
    rows = json.loads(compared.read_text(encoding="utf-8"))
    size = sum(sum(n) for n in reporting.SAMPLE.values())
    return model.setup_record(
        codebook,
        settings,
        setup=setup,
        prices=json.loads(Path(args.prices).read_text(encoding="utf-8"))["table"]["prices"],
        usd_for_the_sample=model.cost_per_work(run_dir) * size,
        pilot={
            "run_id": run_id,
            "works": len(model.run_counts(run_dir)["works"]),
            "cells_that_differ_from_the_decided_codes": {r["variable"]: r["differ"] for r in rows},
            "note": "development figures: they decide nothing else and are no result",
        },
    )


def _choice_record(paths: Paths) -> dict[str, Any] | None:
    """The three set-ups in counts, and what the rule gives, when they were compared."""
    path = pilot_dir(paths) / "checks" / "setups.choice.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def guarded(func: Any) -> Any:
    """A command whose refusals are one line and exit code 2, like the other commands'."""

    def run(args: argparse.Namespace, paths: Paths) -> int:
        try:
            return func(args, paths)
        except reporting.ReportingError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_INPUT
        except content.DriveGone as exc:
            print(f"stopped: {exc}", file=sys.stderr)
            return EXIT_DRIVE

    return run


def add_parser(sub: Any) -> None:
    """Add ``reporting`` and its subcommands to the ``commatlas`` parser."""
    top = sub.add_parser("reporting", help="the reporting study: sample, texts, coding")
    rsub = top.add_subparsers(dest="reporting_command", required=True)

    def works_arg(p: argparse.ArgumentParser) -> None:
        p.add_argument("--works", required=True, help="the works table of version 1.2.0 (Parquet)")

    p = rsub.add_parser("frame", help="count the frame and its 15 cells (no request)")
    works_arg(p)
    p.set_defaults(func=guarded(cmd_frame))
    p = rsub.add_parser("list", help="which works have a text at OpenAlex (1 credit per 100)")
    works_arg(p)
    p.add_argument("--dry-run", action="store_true", help="print the calls and cost; call nothing")
    p.set_defaults(func=guarded(cmd_list))
    p = rsub.add_parser("draw", help="fix every cell's order, the sample and the pilot (once)")
    works_arg(p)
    p.add_argument("--check", action="store_true", help="draw again and compare; write nothing")
    p.set_defaults(func=guarded(cmd_draw))
    p = rsub.add_parser("setup", help="the study's folder on the data drive, and the link to it")
    p.add_argument("--folder", required=True, help="the folder to make (its parent must exist)")
    p.set_defaults(func=guarded(cmd_setup))
    p = rsub.add_parser("download", help="the texts, at most 90 files and $0.90 a day; resumes")
    works_arg(p)
    p.add_argument("--pilot", action="store_true", help="the pilot's works, not the study's")
    p.add_argument("--detach", action="store_true", help="start it on its own and return")
    p.add_argument("--no-wait", action="store_true", help="stop at the day's limit (exit 3)")
    p.add_argument("--max-files", type=int, default=content.MAX_FILES, help="files a UTC day")
    p.add_argument(
        "--max-ineligible",
        type=float,
        default=reporting.MAX_INELIGIBLE_SHARE,
        metavar="SHARE",
        help="stop when more of the study's English texts are not eligible (default 0.15); a "
        "higher share only after a decision",
    )
    p.add_argument(
        "--max-other-language",
        type=float,
        default=reporting.MAX_OTHER_LANGUAGE_SHARE,
        metavar="SHARE",
        help="stop when more of the study's texts are in another language (default 0.25)",
    )
    p.set_defaults(func=guarded(cmd_download))
    p = rsub.add_parser("recheck", help="judge the files on the drive again (no request)")
    works_arg(p)
    p.add_argument("--study-too", action="store_true", help="also when study texts are there")
    p.set_defaults(func=guarded(cmd_recheck))
    p = rsub.add_parser("status", help="how far the downloads are (counts, no request)")
    p.add_argument("--json", action="store_true", help="print the counts as JSON")
    p.add_argument("--works", help="the works table: also count other languages by journal")
    p.set_defaults(func=guarded(cmd_status))
    freeze = "data/gold/freeze_2026-11-25.json"
    table = "data/evidence/anthropic_prices_2026-12-25.json"

    def setup_arg(p: argparse.ArgumentParser) -> None:
        help_ = "the set-up: a (as CommAtlas's tags), b (effort high) or c (Sonnet)"
        p.add_argument("--setup", choices=("a", "b", "c"), default="a", help=help_)

    def run_arg(p: argparse.ArgumentParser, *, model: bool = False) -> None:
        p.add_argument("--run-id", required=True, help="the model's reading")
        if model:
            p.add_argument("--freeze", default=freeze, help=f"the set-up (default {freeze})")
            p.add_argument("--prices", default=table, help=f"the price table (default {table})")

    p = rsub.add_parser("kit", help="the pilot's reading pages, the guide and the coders' sheets")
    works_arg(p)
    p.add_argument("--coder", action="append", required=True, choices=kit.CODERS)
    p.set_defaults(func=guarded(cmd_kit))
    p = rsub.add_parser("check-sheet", help="check a coder's sheet (ids and counts only)")
    p.add_argument("coder", choices=kit.CODERS)
    p.set_defaults(func=guarded(cmd_check_sheet))
    p = rsub.add_parser("read", help="the model reads the pilot, after the sheets are checked")
    works_arg(p)
    run_arg(p, model=True)
    setup_arg(p)
    p.add_argument("--dry-run", action="store_true", help="print the sizes; send nothing")
    p.set_defaults(func=guarded(cmd_read))
    p = rsub.add_parser("compare", help="people's codes and the model's; the differences sheet")
    run_arg(p)
    p.add_argument("--decided", action="store_true", help="compare the decided codes instead")
    p.set_defaults(func=guarded(cmd_compare))
    p = rsub.add_parser("decide", help="check the decided differences; write the final codes")
    run_arg(p)
    p.set_defaults(func=guarded(cmd_decide))
    p = rsub.add_parser("choose", help="the choice among the set-ups: sheet, decide, table")
    p.add_argument("step", choices=("sheet", "decide", "table"))
    p.add_argument("--freeze", default=freeze, help=f"the set-up (default {freeze})")
    p.set_defaults(func=guarded(cmd_choose))
    p = rsub.add_parser("freeze", help="write the study's frozen set-up (once)")
    run_arg(p, model=True)
    setup_arg(p)
    p.add_argument("--comparison", choices=("a", "b", "c"), help="a set-up that stands beside it")
    p.add_argument(
        "--departure", help="where the plan names a departure from the rule for choosing"
    )
    p.add_argument("--sample-limit", type=float, metavar="USD", help="the most the sample may cost")
    p.set_defaults(func=guarded(cmd_freeze))
    p = rsub.add_parser("key-scan", help="look for the API key in files; prints counts only")
    p.add_argument("paths", nargs="+", help="files or folders")
    p.set_defaults(func=guarded(cmd_key_scan))
