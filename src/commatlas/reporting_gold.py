"""The reporting study's gold set (``docs/reporting-study.md``, section 6): which 150 works are
coded by hand, their pages and sheets, the count after each sitting, and the lock.

- **The draw** (``draw``) takes the eligible works of the sample whose texts are there. In each
  group, half come from works where a term of the word rule stands in the text, half from the
  others; the order is the SHA-256 of ``SEED:gold:ID``. The first 50 in the order of
  ``SEED:second:ID`` are for the second coding. The record (``data/reporting/gold_v1.json``) says
  how many rows of the index the draw saw, so ``--check`` can draw again when more texts are there.
- **The kit** writes the pages, the guide and a blank sheet beside the texts, on the data drive. It
  refuses until the draw is public, and never touches a sheet that is there.
- **After a sitting,** ``sitting`` says how many works are done and what is missing, by id and
  variable: never a code or a note. It only reads the sheet, and keeps a dated copy.
- **The lock** makes a read-only copy of a complete sheet and records its SHA-256. The codes that
  the study uses are read from that copy.

Nothing here prints a title, a text, a code or a note.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from commatlas import coding, content, reporting, tei
from commatlas import reporting_coding as kit
from commatlas.config import Paths
from commatlas.reporting import COMPUTATIONAL, CONTENT_ANALYSIS, OTHER, SEED, ReportingError
from commatlas.reporting_cli import (
    EXIT_ERROR,
    EXIT_STOP,
    _sha,
    _study_codebook,
    local,
    orders_path,
    store,
    tracked,
)
from commatlas.usage import utc_now

#: The gold works by group, from the pilot's median of 3 minutes a work (section 6).
SIZE = {CONTENT_ANALYSIS: 75, COMPUTATIONAL: 38, OTHER: 37}
#: How many of them are coded a second time.
SECOND = 50
TERM, NO_TERM = "term", "no_term"
HALVES = (TERM, NO_TERM)
#: With fewer usable texts than this the draw waits for a decision.
MIN_TEXTS = 300
#: With more gold works than this that a coder cannot code, the study stops for a decision.
MAX_CANNOT_CODE = 8
#: The least time before the downloader's next file, for a draw while it runs.
QUIET = timedelta(minutes=5)

#: The sheets of the gold set: the first coder's, a second person's, or the first coder's second
#: coding of the same 50 works.
FIRST, SECOND_PERSON, AGAIN = "coder_1", "coder_2", "coder_1_again"
SHEETS = (FIRST, SECOND_PERSON, AGAIN)
CODER = {FIRST: "coder_1", SECOND_PERSON: "coder_2", AGAIN: "coder_1"}


def gold_path(paths: Paths) -> Path:
    return tracked(paths) / "gold_v1.json"


def locks_path(paths: Paths) -> Path:
    return tracked(paths) / "gold_locks_v1.json"


def gold_dir(paths: Paths) -> Path:
    """The gold set's pages and sheets: beside the texts, on the data drive."""
    return store(paths).root / "gold"


def copies_dir(paths: Paths) -> Path:
    """The dated copies of the sheets: on the computer's own disk (gitignored)."""
    return local(paths) / "gold-copies"


def pushed(path: Path) -> bool:
    """Whether a tracked file, as it is now, is in a commit that a remote branch holds (as git
    knows it here; no request)."""

    def git(*args: str) -> str:
        done = subprocess.run(
            ["git", "-C", str(path.parent), *args], capture_output=True, text=True, check=False
        )
        return done.stdout.strip() if done.returncode == 0 else ""

    commit = git("log", "-1", "--format=%H", "--", path.name)
    if not commit or git("status", "--porcelain", "--", path.name):
        return False
    return bool(git("branch", "--remotes", "--contains", commit))


# -- the draw -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Usable:
    """An eligible work of the sample whose text is there; ``term``: the word rule finds one."""

    id: str
    group: str
    period: str
    term: bool

    @property
    def half(self) -> str:
        return TERM if self.term else NO_TERM


def _place(name: str, work_id: str) -> str:
    return hashlib.sha256(f"{SEED}:{name}:{work_id}".encode()).hexdigest()


def list_hash(ids: Iterable[str]) -> str:
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()


def halves(works: Iterable[Usable]) -> dict[str, dict[str, int]]:
    """By group, how many usable works have a term of the word rule and how many have none."""
    counts = Counter((w.group, w.half) for w in works)
    return {g: {h: counts[(g, h)] for h in HALVES} for g in reporting.GROUPS}


def draw(works: Sequence[Usable], sizes: Mapping[str, int] = SIZE) -> list[dict[str, Any]]:
    """The gold set: for each group its two halves, each in its order; a half that is too small is
    filled by the other. ``second`` is a work's place among those coded twice."""
    out: list[dict[str, Any]] = []
    for group, n in sizes.items():
        pool = {
            h: sorted(
                (w for w in works if w.group == group and w.half == h),
                key=lambda w: _place("gold", w.id),
            )
            for h in HALVES
        }
        there = sum(map(len, pool.values()))
        if there < n:
            raise ReportingError(f"{group}: {there} usable works, and the gold set needs {n}")
        want = {TERM: n - n // 2, NO_TERM: n // 2}
        short = {h: max(0, want[h] - len(pool[h])) for h in HALVES}
        take = {TERM: want[TERM] + short[NO_TERM], NO_TERM: want[NO_TERM] + short[TERM]}
        for h in HALVES:
            out += [
                {"id": w.id, "group": group, "period": w.period, "half": h, "place": place}
                for place, w in enumerate(pool[h][: take[h]], start=1)
            ]
    second = sorted((r["id"] for r in out), key=lambda i: _place("second", i))[:SECOND]
    places = {w: n for n, w in enumerate(second, start=1)}
    return [{**r, "second": places.get(r["id"])} for r in out]


def no_file_is_coming(log: Path, running: bool, now: datetime) -> bool:
    """Whether the downloader is not running, or says in its last line that it waits for a while."""
    if not running:
        return True
    lines = log.read_text(encoding="utf-8").splitlines() if log.is_file() else []
    m = re.search(r"Z waiting until (\d{4}-\d\d-\d\d \d\d:\d\d) UTC", lines[-1] if lines else "")
    if m is None:
        return False
    until = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    return until - now > QUIET


def usable_works(paths: Paths, works_table: Path, index_rows: int | None = None) -> list[Usable]:
    """The usable works, from the first ``index_rows`` rows of the index (all by default; rows are
    only ever added). The word rule is applied to the text as the model gets it."""
    texts = store(paths)
    rows = list(texts.rows().values())[:index_rows]
    pilot = {r["id"] for r in rows if r["part"] == "pilot"}
    pilot |= {r["id"] for r in reporting.pilot_order(reporting.read_orders(orders_path(paths)))}
    titles = {w.id: w.title for w in reporting.frame(works_table)}
    terms = kit.Terms(kit.read_terms(tracked(paths) / "terms_v1.csv"))
    out = []
    for r in rows:
        if r["part"] != "study" or r["eligible"] != "1":
            continue
        if r["id"] in pilot:
            raise ReportingError(f"{r['id']} is a work of the pilot")
        text = tei.full_text(titles[r["id"]], tei.parse(texts.read(r["id"])))
        out.append(Usable(r["id"], r["group"], r["period"], terms.gold_rule(text)))
    return out


def gold_works(paths: Paths) -> list[dict[str, Any]]:
    path = gold_path(paths)
    if not path.is_file():
        raise ReportingError("the gold set is not drawn yet")
    return list(json.loads(path.read_text(encoding="utf-8"))["works"])


def record_text(head: Mapping[str, Any], works: Sequence[Mapping[str, Any]]) -> str:
    """The tracked file: the counts and hashes, then one line a work."""
    top = json.dumps(head, indent=1)[:-2]
    lines = ",\n".join("  " + json.dumps(w) for w in works)
    return f'{top},\n "works": [\n{lines}\n ]\n}}\n'


def _table(rows: Iterable[Mapping[str, Any]], *names: str) -> dict[str, Any]:
    """Counts by the first name, then by the second."""
    counts = Counter(tuple(r[n] for n in names) for r in rows)
    order = {"group": reporting.GROUPS, "period": reporting.PERIODS, "half": HALVES}
    return {a: {b: counts[(a, b)] for b in order[names[1]]} for a in order[names[0]]}


def _print_halves(table: Mapping[str, Mapping[str, int]], texts: int, now: datetime) -> None:
    print(f"{texts} usable texts of the sample at {now:%Y-%m-%d %H:%M:%S} UTC")
    print(f"  {'group':<18}{'with a term':>12}{'without':>9}{'all':>6}")
    for group, row in table.items():
        print(f"  {group:<18}{row[TERM]:>12}{row[NO_TERM]:>9}{sum(row.values()):>6}")


def cmd_halves(args: argparse.Namespace, paths: Paths) -> int:
    """How many usable texts have a term of the word rule, by group. It draws nothing."""
    works = usable_works(paths, Path(args.works))
    _print_halves(halves(works), len(works), utc_now())
    return 0


def cmd_draw(args: argparse.Namespace, paths: Paths) -> int:
    """Draw the gold set, once; ``--check`` draws it again from the texts of that day."""
    out = gold_path(paths)
    if args.check:
        held = json.loads(out.read_text(encoding="utf-8"))
        works = usable_works(paths, Path(args.works), held["index_rows"])
        same = (
            draw(works) == held["works"]
            and halves(works) == held["usable_texts_by_half"]
            and list_hash(w.id for w in works) == held["usable_ids_sha256"]
            and list_hash(w.id for w in works if w.term) == held["ids_with_a_term_sha256"]
        )
        print(f"the gold set drawn again: {'the same works' if same else 'DIFFERENT'}")
        return 0 if same else EXIT_ERROR
    if out.exists():
        raise ReportingError(f"{out} exists; the gold set is drawn once (--check compares)")
    frame = json.loads((tracked(paths) / "frame_v1.json").read_text(encoding="utf-8"))
    if _sha(orders_path(paths)) != frame["orders_sha256"]:
        raise ReportingError("the orders file is not the one that was drawn")
    if _sha(Path(args.works)) != frame["works_table_sha256"]:
        raise ReportingError(f"the works table is not that of version {frame['version']}")
    index = store(paths).index
    before = _sha(index)
    now = utc_now()
    running = content.Lock(local(paths) / "download.lock").holder() is not None
    if not no_file_is_coming(local(paths) / "download.log", running, now):
        raise ReportingError("a file may be coming in: draw while the downloader waits")
    index_rows = len(store(paths).rows())
    works = usable_works(paths, Path(args.works), index_rows)
    if len(works) < MIN_TEXTS:
        print(f"STOP: {len(works)} usable texts, fewer than {MIN_TEXTS}", file=sys.stderr)
        return EXIT_STOP
    table = halves(works)
    _print_halves(table, len(works), now)
    drawn = draw(works)
    if _sha(index) != before:
        raise ReportingError("a file came in during the draw: nothing was written")
    head = {
        "what": "The gold set of the reporting study, drawn before anyone read a text of the "
        "sample (docs/reporting-study.md, section 6). Ids, groups and counts only.",
        "seed": SEED,
        "word_rule": "a term with gold_rule = 1 in terms_v1.csv stands in the text as the model "
        "gets it",
        "order_rule": "in each group and half, by the SHA-256 (hexadecimal) of 'SEED:gold:ID'; "
        f"the second coding: the first {SECOND} by that of 'SEED:second:ID'",
        "drawn_utc": f"{now:%Y-%m-%dT%H:%M:%SZ}",
        "index_rows": index_rows,
        "usable_texts": len(works),
        "usable_texts_by_half": table,
        "usable_ids_sha256": list_hash(w.id for w in works),
        "ids_with_a_term_sha256": list_hash(w.id for w in works if w.term),
        "orders_sha256": frame["orders_sha256"],
        "terms_sha256": _sha(tracked(paths) / "terms_v1.csv"),
        "gold_works": len(drawn),
        "gold_by_half": _table(drawn, "group", "half"),
        "gold_by_period": _table(drawn, "group", "period"),
        "second_by_half": _table([r for r in drawn if r["second"]], "group", "half"),
    }
    out.write_text(record_text(head, drawn), encoding="utf-8")
    for name in ("gold_by_half", "gold_by_period", "second_by_half"):
        print(f"  {name}: {json.dumps(head[name])}")
    print(f"{len(drawn)} gold works: {out}")
    return 0


# -- the pages and the sheet ----------------------------------------------------------------------


def write_kit(
    paths: Paths, works_table: Path, folder: Path, ids: Sequence[str], *, coder: str, name: str
) -> Path:
    """The pages of these works, in the sheet's order, the guide, and last the blank sheet."""
    sheet = folder / "sheets" / f"{name}.xlsx"
    if sheet.exists():
        raise ReportingError(f"{sheet.name} is there already: it is never written over")
    texts, (codebook, label) = store(paths), _study_codebook()
    terms = kit.Terms(kit.read_terms(tracked(paths) / "terms_v1.csv"))
    titles = {w.id: w.title for w in reporting.frame(works_table)}
    pages = folder / "pages"
    pages.mkdir(parents=True, exist_ok=True)
    for n, w in enumerate(ids, start=1):
        page = kit.reading_page(w, n, titles[w], tei.parse(texts.read(w)), terms)
        (pages / f"{w}.html").write_text(page, encoding="utf-8")
    (pages / "index.html").write_text(kit.index_page(ids), encoding="utf-8")
    (folder / "guide.html").write_text(kit.guide_page(codebook, label), encoding="utf-8")
    kit.write_sheet(sheet, ids, codebook, coder=coder, label=label, pages="../pages")
    print(f"  {len(ids)} pages: {pages / 'index.html'}")
    print(f"  the guide: {folder / 'guide.html'} ({label})")
    print(f"  the sheet: {sheet}")
    return sheet


def sheet_ids(paths: Paths, name: str) -> list[str]:
    """The works of a sheet, in its order, which shows nothing of the groups."""
    works = gold_works(paths)
    return kit.sheet_order((r["id"] for r in works if name == FIRST or r["second"]), "gold")


def cmd_kit(args: argparse.Namespace, paths: Paths) -> int:
    """The first coder's 150 pages, the guide and the blank sheet."""
    if not gold_path(paths).is_file() or not pushed(gold_path(paths)):
        raise ReportingError("the gold set is not public yet: commit and push it before the pages")
    ids = sheet_ids(paths, FIRST)
    write_kit(paths, Path(args.works), gold_dir(paths), ids, coder=CODER[FIRST], name=FIRST)
    return 0


# -- after a sitting ------------------------------------------------------------------------------


def excel_has_it_open(sheet: Path) -> bool:
    """Excel keeps a small ``~$`` file beside a workbook for as long as it is open."""
    return sheet.with_name(f"~${sheet.name}").exists()


@dataclass
class Sitting:
    """How far a sheet is, by id and variable: no code and no note in it."""

    done: int = 0
    cannot_code: int = 0
    not_started: int = 0
    #: What each started work still needs: the names of cells.
    missing: dict[str, list[str]] = field(default_factory=dict)
    #: Cells that hold something that cannot stand there: the names of cells.
    wrong: dict[str, list[str]] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def sitting(rows: Sequence[Mapping[str, str]], ids: Sequence[str], codebook: Any) -> Sitting:
    """What is done and what is missing on a sheet that is still being filled in. A work is done
    when the sheet's own check (``reporting_coding.check_sheet``) finds nothing in its row."""
    out = Sitting()
    names = [v.name for v in codebook.variables]
    codes = {v.name: set(v.codes) for v in codebook.variables}
    columns = kit.sheet_columns(names)
    if not rows or any(c not in rows[0] for c in columns):
        out.problems.append("a column of the sheet is missing or was renamed")
        return out
    seen = Counter(r["id"] for r in rows)
    if extra := sum(1 for w in seen if w not in set(ids)):
        out.problems.append(f"{extra} rows have an id that is not in this set")
    out.problems += [f"{w}: its row is there {n} times" for w, n in seen.items() if n > 1]
    out.problems += [f"{w}: its row is gone" for w in ids if w not in seen]
    by_id = {r["id"]: r for r in rows}
    for w in ids:
        r = by_id.get(w)
        if r is None:
            continue
        given = {n: r[n] for n in names if r[n]}
        mark, minutes, note = r[kit.CANNOT_CODE], r[kit.MINUTES], r[kit.NOTES]
        if not (given or mark or minutes or note):
            out.not_started += 1
            continue
        missing, wrong = [], [n for n, c in given.items() if c not in codes[n]]
        if mark:
            if mark not in kit.CANNOT_CODE_VALUES or given:
                wrong.append(kit.CANNOT_CODE)
            if mark == "other" and not note:
                missing.append(kit.NOTES)
        else:
            full, _ = kit.fill(given, names)
            missing += [n for n in names if not full[n]]
            wrong += [n for n, _ in kit.rule_problems(full) if n not in wrong]
            if not minutes:
                missing.append(kit.MINUTES)
            else:
                try:
                    float(minutes)
                except ValueError:
                    wrong.append(kit.MINUTES)
        if missing:
            out.missing[w] = missing
        if wrong:
            out.wrong[w] = wrong
        if not missing and not wrong:
            out.done += 1
            out.cannot_code += bool(mark)
    return out


def keep_copy(sheet: Path, folder: Path, now: datetime) -> tuple[Path, bool]:
    """A dated copy of a sheet as it stands, checked against it; and whether it is new. A sheet
    that has not changed since its last copy gets no second one."""
    digest = _sha(sheet)
    folder.mkdir(parents=True, exist_ok=True)
    for old in sorted(folder.glob(f"{sheet.stem}_2*.xlsx"), reverse=True)[:1]:
        if _sha(old) == digest:
            return old, False
    copy = folder / f"{sheet.stem}_{now.astimezone():%Y-%m-%d_%H%M%S}.xlsx"
    shutil.copyfile(sheet, copy)
    if _sha(copy) != digest:
        copy.unlink()
        raise ReportingError("the sheet changed while it was copied: run this again")
    return copy, True


def sheet_path(paths: Paths, name: str) -> Path:
    path = gold_dir(paths) / "sheets" / f"{name}.xlsx"
    if not path.is_file():
        raise ReportingError(f"there is no sheet {name}.xlsx in {path.parent}")
    return path


def read_rows(sheet: Path) -> list[dict[str, str]]:
    try:
        return coding.read_sheet(sheet)
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise ReportingError(
            f"{sheet.name} cannot be read just now ({type(exc).__name__}): save it, close Excel "
            "and run this again"
        ) from exc


def cmd_sitting(args: argparse.Namespace, paths: Paths) -> int:
    """After a sitting: how many works are done, what is missing in the others, and a copy."""
    sheet, ids = sheet_path(paths, args.sheet), sheet_ids(paths, args.sheet)
    codebook, _ = _study_codebook()
    now = sitting(read_rows(sheet), ids, codebook)
    left = len(ids) - now.done
    print(f"{args.sheet}: {now.done} of {len(ids)} works are done, {left} to go")
    if now.cannot_code:
        print(f"  {now.cannot_code} of the done ones are marked cannot_code")
    print(f"  not started: {now.not_started}")
    for problem in now.problems:
        print(f"  {problem}")
    for w in ids:
        if w in now.missing:
            print(f"  {w} still needs: {', '.join(now.missing[w])}")
        if w in now.wrong:
            print(f"  {w} does not fit: {', '.join(now.wrong[w])}")
    copy, new = keep_copy(sheet, copies_dir(paths), utc_now())
    print(f"  {'a copy' if new else 'nothing changed since the copy'}: {copy}")
    if excel_has_it_open(sheet):
        print(
            "  EXCEL STILL HAS THE SHEET OPEN: what you have not saved is not counted and not in "
            "the copy. Save it, close it, and run this line again."
        )
    if not left and not now.problems:
        print("  every work is done: the sheet can be locked")
    return 0


# -- the lock -------------------------------------------------------------------------------------


def codes_hash(check: kit.SheetCheck) -> str:
    """What a lock fixes: the codes and the works that cannot be coded, not the notes."""
    held = {"codes": check.codes, "cannot_code": check.cannot_code}
    return hashlib.sha256(json.dumps(held, sort_keys=True).encode()).hexdigest()


def full_check(sheet: Path, ids: Sequence[str], name: str) -> kit.SheetCheck:
    """The check that a complete sheet must pass."""
    codebook, label = _study_codebook()
    done = kit.check_sheet(read_rows(sheet), ids, codebook)
    if done.coder != CODER[name]:
        done.problems.append("the sheet is another coder's")
    if done.label != label:
        done.problems.append("the sheet was made for another version of the codebook")
    return done


def read_locks(paths: Paths) -> dict[str, dict[str, Any]]:
    path = locks_path(paths)
    return json.loads(path.read_text(encoding="utf-8"))["sheets"] if path.is_file() else {}


def locked_path(paths: Paths, name: str) -> Path:
    return gold_dir(paths) / "locked" / f"{name}.xlsx"


def cmd_lock(args: argparse.Namespace, paths: Paths) -> int:
    """Lock a complete sheet: a read-only copy, and its SHA-256 in a tracked file."""
    name = args.sheet
    locks = read_locks(paths)
    if name in locks or locked_path(paths, name).exists():
        raise ReportingError(f"{name} is locked already: no code changes after that")
    sheet, ids = sheet_path(paths, name), sheet_ids(paths, name)
    if excel_has_it_open(sheet):
        raise ReportingError("Excel still has the sheet open: save and close it first")
    done = full_check(sheet, ids, name)
    if done.problems:
        raise ReportingError(
            f"{name} is not complete: {len(done.problems)} problems. `sitting` lists them"
        )
    if len(done.cannot_code) > MAX_CANNOT_CODE:
        print(
            f"STOP: {len(done.cannot_code)} works cannot be coded, more than {MAX_CANNOT_CODE}: "
            "the maintainer decides",
            file=sys.stderr,
        )
        return EXIT_STOP
    digest, copy = _sha(sheet), locked_path(paths, name)
    own = copies_dir(paths) / f"{name}_locked.xlsx"
    for target in (copy, own):
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(sheet, target)
        target.chmod(0o444)
        if _sha(target) != digest:
            raise ReportingError("the locked copy is not the sheet")
    locks[name] = {
        "locked_utc": f"{utc_now():%Y-%m-%dT%H:%M:%SZ}",
        "sheet_sha256": digest,
        "codes_sha256": codes_hash(done),
        "codebook": done.label,
        "works": len(ids),
        "coded": len(done.codes),
        "cannot_code": dict(sorted(Counter(done.cannot_code.values()).items())),
    }
    record = {
        "what": "The locked sheets of the reporting study's gold set (docs/reporting-study.md, "
        "section 10, item 25): the SHA-256 of each read-only copy. No code changes after it.",
        "sheets": locks,
    }
    locks_path(paths).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    print(f"{name} is locked: {len(done.codes)} works coded, {len(done.cannot_code)} not codable")
    print(f"  the read-only copies: {copy} and {own}")
    print(f"  commit and push {locks_path(paths)}: the lock counts from then on")
    return 0


def locked_sheet(paths: Paths, name: str) -> kit.SheetCheck:
    """A locked sheet's codes, read from its read-only copy. It refuses when the lock is not
    public, the copy is not the one locked, or the coder's own sheet holds other codes now."""
    lock = read_locks(paths).get(name)
    if lock is None:
        raise ReportingError(f"{name} is not locked")
    if not pushed(locks_path(paths)):
        raise ReportingError(f"the lock of {name} is not public yet: commit and push it")
    copy = locked_path(paths, name)
    if not copy.is_file() or _sha(copy) != lock["sheet_sha256"]:
        raise ReportingError(f"the locked copy of {name} is gone or was changed")
    ids = sheet_ids(paths, name)
    held = full_check(copy, ids, name)
    if held.problems or codes_hash(held) != lock["codes_sha256"]:
        raise ReportingError(f"the locked copy of {name} does not give the codes that were locked")
    own = gold_dir(paths) / "sheets" / f"{name}.xlsx"
    if own.is_file() and codes_hash(full_check(own, ids, name)) != lock["codes_sha256"]:
        raise ReportingError(f"{name}.xlsx was changed after its lock")
    return held


def second_sheet(paths: Paths) -> str:
    """Which second coding is locked: a second person's, or the first coder's own."""
    locks = read_locks(paths)
    for name in (SECOND_PERSON, AGAIN):
        if name in locks:
            return name
    raise ReportingError("no second coding of the 50 works is locked")


def open_sheets(paths: Paths) -> list[str]:
    """The sheets that are being filled in: they hold something, and are not locked."""
    codebook, _ = _study_codebook()
    locks, out = read_locks(paths), []
    for name in SHEETS:
        path = gold_dir(paths) / "sheets" / f"{name}.xlsx"
        if name not in locks and path.is_file() and kit.coded_cells(path, codebook):
            out.append(name)
    return out


def both_locked(paths: Paths) -> tuple[kit.SheetCheck, kit.SheetCheck, str]:
    """The two locked sheets and the name of the second one, or a refusal: before this, no model
    reads a work of the sample."""
    first = locked_sheet(paths, FIRST)
    name = second_sheet(paths)
    second = locked_sheet(paths, name)
    if waiting := open_sheets(paths):
        raise ReportingError(f"a gold sheet is still open: {', '.join(waiting)}")
    cannot = set(first.cannot_code) | set(second.cannot_code)
    if len(cannot) > MAX_CANNOT_CODE:
        raise ReportingError(
            f"{len(cannot)} gold works cannot be coded, more than {MAX_CANNOT_CODE}: the "
            "maintainer decides"
        )
    return first, second, name


def add_commands(sub: Any) -> None:
    def works_arg(p: argparse.ArgumentParser) -> None:
        p.add_argument("--works", required=True, help="the works table of version 1.2.0 (Parquet)")

    p = sub.add_parser("halves", help="usable texts with and without a term, by group (counts)")
    works_arg(p)
    p.set_defaults(func=cmd_halves)
    p = sub.add_parser("draw", help="draw the gold set (once)")
    works_arg(p)
    p.add_argument("--check", action="store_true", help="draw again and compare; write nothing")
    p.set_defaults(func=cmd_draw)
    p = sub.add_parser("kit", help="the 150 pages, the guide and the first coder's blank sheet")
    works_arg(p)
    p.set_defaults(func=cmd_kit)
    p = sub.add_parser("sitting", help="after a sitting: what is done and missing, and a copy")
    p.add_argument("--sheet", choices=SHEETS, default=FIRST)
    p.set_defaults(func=cmd_sitting)
    p = sub.add_parser("lock", help="lock a complete sheet: a read-only copy and its SHA-256")
    p.add_argument("sheet", choices=SHEETS)
    p.set_defaults(func=cmd_lock)
