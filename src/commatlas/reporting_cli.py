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

from commatlas import reporting
from commatlas.config import Paths
from commatlas.usage import utc_now

EXIT_INPUT, EXIT_STOP = 2, 5


def tracked(paths: Paths) -> Path:
    """The study's tracked files: ids, counts, the seed and the word list."""
    return paths.data / "reporting"


def local(paths: Paths) -> Path:
    """The study's local files (gitignored): the downloader's logs, the list pass, the runs."""
    return paths.interim / "reporting"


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
