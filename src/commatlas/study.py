"""``python -m commatlas.study``: the reporting study (``docs/reporting-study.md``) from its gold
set on.

The study's first part (the frame, the texts, the pilot) is ``commatlas reporting``. Its later
steps are here, each in a module of its own, so that the downloader that is still getting the texts
never meets a changed module:

- ``gold``: the gold set, its pages and sheets, the count after each sitting, the lock;
- ``second``: a second person's folder and training, and the check of the source;
- ``sample``: the models' reading of the sample;
- ``figures``: the scoring against the gold codes, and the figures.

Nothing here prints a title or a text.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from collections.abc import Sequence
from pathlib import Path

from commatlas.config import Paths
from commatlas.reporting_cli import guarded

STEPS = {
    "gold": "commatlas.reporting_gold",
    "second": "commatlas.reporting_second",
    "sample": "commatlas.reporting_sample",
    "figures": "commatlas.reporting_figures",
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m commatlas.study", description=__doc__)
    parser.formatter_class = argparse.RawDescriptionHelpFormatter
    parser.add_argument("--data-dir", type=Path, help="the data folder (default: data)")
    parser.add_argument("step", choices=tuple(STEPS))
    parser.add_argument("rest", nargs=argparse.REMAINDER, help="the step's command")
    args = parser.parse_args(argv)
    step = argparse.ArgumentParser(prog=f"python -m commatlas.study {args.step}")
    commands = step.add_subparsers(dest="command", required=True)
    importlib.import_module(STEPS[args.step]).add_commands(commands)
    chosen = step.parse_args(args.rest)
    paths = Paths(args.data_dir) if args.data_dir else Paths.default()
    return int(guarded(chosen.func)(chosen, paths))


if __name__ == "__main__":
    sys.exit(main())
