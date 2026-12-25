"""The ``commatlas reporting`` commands: the reporting study (``docs/reporting-study.md``).

In the order of the study: ``frame`` counts the population, ``list`` asks OpenAlex which works
have a text, ``draw`` fixes the orders. Nothing here prints a title or a text: ids, counts,
codes and paths only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from commatlas import content, reporting
from commatlas.client import OpenAlexError, StopHarvest
from commatlas.config import Paths, load_api_key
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
                paths.data.resolve(), Path(args.works).resolve(), args.max_ineligible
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
    if args.json:
        print(json.dumps(done, indent=2))
        return 0
    print(
        f"{done['study_eligible']:,} of 1,000 study texts ({done['study_left']:,} to go) and "
        f"{done['pilot_files']} pilot files; {done['gz_megabytes']} MB on the drive"
    )
    print(f"  today (UTC): {done['files_today_utc']} files of at most {content.MAX_FILES}")
    print(f"  replaced: {done['replaced_by_reason'] or 'none'}")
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
        help="stop when more of the study's texts are not eligible (default 0.15); a higher "
        "share only after a decision",
    )
    p.set_defaults(func=guarded(cmd_download))
    p = rsub.add_parser("recheck", help="judge the files on the drive again (no request)")
    works_arg(p)
    p.add_argument("--study-too", action="store_true", help="also when study texts are there")
    p.set_defaults(func=guarded(cmd_recheck))
    p = rsub.add_parser("status", help="how far the downloads are (counts, no request)")
    p.add_argument("--json", action="store_true", help="print the counts as JSON")
    p.set_defaults(func=guarded(cmd_status))
    p = rsub.add_parser("key-scan", help="look for the API key in files; prints counts only")
    p.add_argument("paths", nargs="+", help="files or folders")
    p.set_defaults(func=guarded(cmd_key_scan))
