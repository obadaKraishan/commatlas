"""The study's full texts: a slow, cost-capped download from OpenAlex's content address.

``https://content.openalex.org/works/ID.grobid-xml`` serves a work's parsed text at $0.01 a file.
Every account has $1 of free usage a day, so the study's files come over about twelve days:

- **One file at a time,** and at most ``MAX_FILES`` files and ``CAP_USD`` in a UTC day *and* in
  OpenAlex's own budget window, which begins at a time of day fixed for each account. What
  anything else spent with the key counts too: the downloader's own log, the public usage log
  and the server's figure, whichever is higher.
- **Slowly:** ``PACE_SECONDS`` between two files. A refusal while the server still counts enough
  budget is about the pace: the client waits and asks again.
- **Quiet days** (``QUIET_DAYS``): no file on the 11th and the 12th of a month (UTC). The
  dataset's monthly update runs on the 12th with the same key and stops at $0.80 a day.
- **The key** goes in the ``Authorization`` header, never in an address. A redirect is followed
  by hand, without the key. Logs and messages show an address without its work id and without
  any query, and a failed request is named by its kind only.
- **Files** are stored gzipped on the data drive, with their size, SHA-256, date and verdict in
  an index. A file on the drive is never asked for again, and a new start goes on where the
  last one ended. The runner stops at once when the drive goes away.
- **The texts are read and never shipped.** Their folder is not in the repository, and no other
  command reads it.

Each file is checked when it arrives (``reporting.eligibility``). A work that is not eligible is
replaced by the next in its cell's order.
"""

from __future__ import annotations

import csv
import fcntl
import gzip
import hashlib
import os
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests

from commatlas import reporting, tei
from commatlas.client import (
    RETRY_STATUSES,
    BudgetExhausted,
    BudgetStop,
    HTTPStatusError,
    OpenAlexClient,
    OpenAlexError,
    PlanRequired,
    RetriesExhausted,
    StopHarvest,
    _retry_after_seconds,
    classify_429,
)
from commatlas.config import user_agent
from commatlas.usage import UsageLog, UsageRecord, build_record, credits_to_usd

CONTENT_BASE = "https://content.openalex.org"
#: One file's price, in credits ($0.01).
FILE_CREDITS = 100
MAX_FILES = 90
CAP_USD = 0.90
QUIET_DAYS = (11, 12)
#: Seconds between two files. OpenAlex also limits the pace ("up to $0.10 every 5 minutes", its
#: help page says of new accounts; ten files in four seconds were refused on 2026-12-25).
PACE_SECONDS = 35.0
#: How long to wait when a file is refused for the pace and the answer names no time.
PACE_WAIT_SECONDS = 300.0
#: What every log and message shows instead of a file's address.
MASKED = f"{CONTENT_BASE}/works/W-masked.grobid-xml"
MARKER = ".commatlas-reporting"
SUFFIX = ".grobid-xml.gz"
INDEX_COLUMNS = (
    "id",
    "group",
    "period",
    "rank",
    "part",
    "xml_bytes",
    "gz_bytes",
    "xml_sha256",
    "downloaded_utc",
    "credits",
    "eligible",
    "reason",
    "words",
    "english",
    "blocks",
    "matched_by",
)
NO_FILE = "no_file"


class PriceStop(StopHarvest):
    """A file cost more than the price the study was planned on."""


class DriveGone(RuntimeError):
    """The data drive, or the study's folder on it, is not there."""


def bare(url: str) -> str:
    """An address without its query: no key and no signature can be in it."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.hostname or "", parts.path, "", ""))


# -- what was spent ------------------------------------------------------------------------------


class StudyUsage:
    """The downloader's own usage log (local, gitignored). The public log's rows of the day
    count toward the limit too, and are read again when that file changes."""

    def __init__(self, own: Path, public: Path) -> None:
        self.own = UsageLog(own)
        self.public = Path(public)
        self._seen: tuple[int, int] | None = None
        self._log = UsageLog(self.public)

    @property
    def path(self) -> Path:
        return self.own.path

    def append(self, record: UsageRecord) -> None:
        self.own.append(record)

    def rows(self) -> list[dict[str, str]]:
        return self.own.rows()

    def credits_on(self, day: str) -> int:
        if self.public.is_file():
            stat = self.public.stat()
            if (stat.st_mtime_ns, stat.st_size) != self._seen:
                self._seen = (stat.st_mtime_ns, stat.st_size)
                self._log = UsageLog(self.public)
        return self.own.credits_on(day) + self._log.credits_on(day)

    def files_on(self, day: str) -> int:
        return sum(
            1 for r in self.rows() if r["date_utc"] == day and int(r["credits_used"] or 0) > 0
        )


def _left(record: UsageRecord) -> int:
    """The credits the server says are left in its budget window; 0 when it does not say."""
    try:
        return int(float(record.remaining))
    except ValueError:
        return 0


class ContentClient(OpenAlexClient):
    """CommAtlas's client for the content address: the same budget stop, log and retries."""

    def __init__(self, api_key: str, usage_log: StudyUsage, **kwargs: Any) -> None:
        kwargs.setdefault("cap_usd", CAP_USD)
        super().__init__(api_key, usage_log, **kwargs)  # type: ignore[arg-type]
        self.session.headers["Accept"] = "application/xml"
        self.session.trust_env = False
        #: Used after a redirect: it never holds the key.
        self.plain = requests.Session()
        self.plain.trust_env = False
        self.plain.headers.update({"User-Agent": user_agent(), "Accept": "application/xml"})
        self._window: tuple[datetime, int] | None = None  # (its end, credits used in it)

    # The server's budget window need not be the UTC day, so its figure holds until it ends.
    def _note_server_usage(self, record: UsageRecord) -> None:
        try:
            used = int(float(record.daily_limit)) - int(float(record.remaining))
            left = float(record.reset_s)
        except ValueError:
            return
        self._window = (self._clock() + timedelta(seconds=left), max(0, used))

    @property
    def window_end(self) -> datetime | None:
        return self._window[0] if self._window else None

    def credits_today(self) -> int:
        now = self._clock()
        logged = self.usage.credits_on(now.strftime("%Y-%m-%d"))
        server = self._window[1] if self._window and now < self._window[0] else 0
        return max(logged, server)

    def _send(self, method: str, work_id: str) -> requests.Response:
        """One request, its redirects followed by hand: the key goes to the content address
        only."""
        url = f"{CONTENT_BASE}/works/{work_id}.grobid-xml"
        response = self.session.request(method, url, timeout=self.timeout, allow_redirects=False)
        for _ in range(3):
            target = response.headers.get("Location")
            if response.status_code not in (301, 302, 303, 307, 308) or not target:
                break
            url = urljoin(url, target)
            if urlsplit(url).scheme != "https":
                raise OpenAlexError(f"{MASKED}: redirected to an address that is not https")
            first = response
            response = self.plain.request(method, url, timeout=self.timeout, allow_redirects=False)
            for name, value in first.headers.items():
                if name.lower().startswith("x-ratelimit"):
                    response.headers.setdefault(name, value)
        return response

    def ask(self, method: str, work_id: str, *, purpose: str, credits: int) -> tuple[bytes, Any]:
        """GET or HEAD a work's text: (the XML, its usage row). A failure names its kind only:
        the libraries' own messages hold the full address."""
        problem = ""
        for attempt in range(1, self.max_retries + 2):
            self.check_budget(credits)
            started = self._monotonic()
            status: int | None = None
            headers: Mapping[str, str] = {}
            body, payload = b"", None
            try:
                response = self._send(method, work_id)
                body = response.content
                status, headers = response.status_code, response.headers
            except requests.RequestException as exc:
                problem = type(exc).__name__
            if status is not None and status != 200:
                try:
                    payload = response.json()
                except ValueError:
                    payload = None
            record = build_record(
                url=MASKED,
                status=status,
                headers=headers,
                payload=payload if isinstance(payload, Mapping) else None,
                run_id=self.run_id,
                purpose=purpose,
                attempt=attempt,
                elapsed_s=self._monotonic() - started,
                now=self._clock(),
            )
            if status == 200 and method == "GET" and record.cost_source != "header":
                # Never let a file go uncounted: without a cost in the answer, its list price.
                record = replace(
                    record,
                    credits_used=FILE_CREDITS,
                    cost_usd=f"{credits_to_usd(FILE_CREDITS):.4f}",
                    cost_source="assumed",
                )
            self.usage.append(record)
            self._note_server_usage(record)
            if status == 200:
                return body, record
            if status is None:
                wait = self._backoff(attempt)
            elif status == 429:
                kind = classify_429(payload, headers, self.retry_after_max)
                if kind == "plan":
                    raise PlanRequired(f"{MASKED}: a paid plan is needed")
                retry_after = _retry_after_seconds(headers)
                if kind == "budget" and _left(record) >= max(credits, 1):
                    wait = min(retry_after or PACE_WAIT_SECONDS, 3 * PACE_WAIT_SECONDS)
                elif kind == "budget":
                    raise BudgetExhausted(f"{MASKED}: OpenAlex says the budget is used up")
                else:
                    wait = retry_after if retry_after is not None else self._backoff(attempt)
                problem = "HTTP 429"
            elif status in RETRY_STATUSES:
                wait, problem = self._backoff(attempt), f"HTTP {status}"
            else:
                raise HTTPStatusError(status, f"{MASKED}: HTTP {status}")
            if attempt > self.max_retries:
                break
            self._sleep(wait)
        raise RetriesExhausted(f"{MASKED}: {problem} after {self.max_retries} retries")

    def balance(self, work_id: str) -> None:
        """The budget as the server sees it, from a free ``HEAD`` request (kept by the client;
        an answer that there is no such file carries it too)."""
        try:
            self.ask("HEAD", work_id, purpose="reporting balance", credits=0)
        except HTTPStatusError as exc:
            if exc.status != 404:
                raise


# -- the store -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Store:
    """The study's folder on the data drive. A marker file says that it is really there: when
    the drive is gone, its path may still exist as an empty folder."""

    root: Path

    def check(self) -> None:
        try:
            there = (self.root / MARKER).is_file()
        except OSError:
            there = False
        if not there:
            raise DriveGone("the study's folder is not there: is the data drive mounted?")

    @property
    def index(self) -> Path:
        return self.root / "index.csv"

    def path(self, work_id: str) -> Path:
        return self.root / "texts" / f"{work_id}{SUFFIX}"

    def has(self, work_id: str) -> bool:
        return self.path(work_id).is_file()

    def save(self, work_id: str, xml: bytes) -> int:
        """Write a text and read it back; its gzipped size."""
        self.check()
        path = self.path(work_id)
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(gzip.compress(xml, mtime=0))
        if gzip.decompress(tmp.read_bytes()) != xml:
            raise OSError("the file read back is not the file written")
        tmp.replace(path)
        return path.stat().st_size

    def read(self, work_id: str) -> bytes:
        self.check()
        return gzip.decompress(self.path(work_id).read_bytes())

    def rows(self) -> dict[str, dict[str, str]]:
        self.check()
        if not self.index.is_file():
            return {}
        with self.index.open(newline="", encoding="utf-8") as handle:
            return {r["id"]: r for r in csv.DictReader(handle)}

    def add(self, row: Mapping[str, Any]) -> None:
        self.check()
        new = not self.index.exists()
        with self.index.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=INDEX_COLUMNS, lineterminator="\n")
            if new:
                writer.writeheader()
            writer.writerow(row)


def recheck(
    store: Store, titles: Mapping[str, str], abstracts: Mapping[str, str], method_b: Any
) -> dict[str, list[str]]:
    """Every file on the drive judged again by the rules as they stand (no request); the index is
    written again, its download fields kept. Returns the works whose verdict or reason changed,
    by "old -> new"."""
    rows = store.rows()
    changed: dict[str, list[str]] = defaultdict(list)
    for wid, row in rows.items():
        if not store.has(wid):
            continue
        new = verdict_fields(titles.get(wid, ""), abstracts.get(wid, ""), store.read(wid), method_b)
        old = (row["eligible"], row["reason"])
        row.update({k: str(v) for k, v in new.items()})
        if (row["eligible"], row["reason"]) != old:
            changed[f"{old[1] or 'eligible'} -> {row['reason'] or 'eligible'}"].append(wid)
    store.check()
    tmp = store.index.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=INDEX_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows.values())
    tmp.replace(store.index)
    return dict(changed)


def verdict_fields(title: str, abstract: str, xml: bytes, method_b: Any) -> dict[str, Any]:
    """The verdict on a text, as index fields."""
    try:
        document = tei.parse(xml)
    except tei.TeiError:
        return {
            "eligible": 0,
            "reason": reporting.UNREADABLE,
            "words": 0,
            "english": "",
            "blocks": "",
            "matched_by": "",
        }
    v = reporting.eligibility(title, abstract, document, method_b)
    return {
        "eligible": int(v.eligible),
        "reason": v.reason,
        "words": v.words,
        "english": v.english,
        "blocks": v.blocks,
        "matched_by": v.matched_by,
    }


def make_store(root: Path) -> Store:
    """Create the study's folder inside an existing one on the drive, with its marker."""
    if not root.parent.is_dir():
        raise DriveGone(f"{root.parent.name} is not there: is the data drive mounted?")
    root.mkdir(exist_ok=True)
    (root / MARKER).write_text("The reporting study's texts: read, never shipped.\n")
    (root / "texts").mkdir(exist_ok=True)
    return Store(root)


# -- which file is next --------------------------------------------------------------------------


def wanted(orders: Sequence[Mapping[str, Any]], index: Mapping[str, Mapping[str, str]]) -> list:
    """The study's works as things stand, in download order: in each cell, the first works of
    its order that are not known to be ineligible, up to the cell's sample."""
    by_cell: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for r in orders:
        # The pilot's works never enter the study, a work that replaced one of them included.
        if r["use"] != reporting.IN_PILOT and index.get(r["id"], {}).get("part") != "pilot":
            by_cell[(r["group"], r["period"])].append(r)
    chosen = []
    for cell, rows in by_cell.items():
        n = reporting.cell_sample(*cell)
        rows = sorted(rows, key=lambda r: r["rank"])
        live = [r for r in rows if index.get(r["id"], {}).get("eligible") != "0"]
        chosen += live[:n]
    return reporting.download_order(chosen)


def wanted_pilot(
    orders: Sequence[Mapping[str, Any]], index: Mapping[str, Mapping[str, str]]
) -> list[dict[str, Any]]:
    """The pilot's works as things stand: an ineligible one is replaced from the end of its
    cell's order."""
    out, tried = [], {r["id"] for r in orders if r["use"] == reporting.IN_PILOT}
    tried |= {i for i, r in index.items() if r["part"] == "study"}
    for row in reporting.pilot_order(orders):
        current: dict[str, Any] | None = row
        while current is not None and index.get(current["id"], {}).get("eligible") == "0":
            current = reporting.next_pilot(orders, (row["group"], row["period"]), tried)
            if current is not None:
                tried.add(current["id"])
        if current is not None:
            out.append(current)
    return out


# -- the runner ----------------------------------------------------------------------------------


def is_quiet(now: datetime) -> bool:
    return now.day in QUIET_DAYS


def next_day(now: datetime) -> datetime:
    """Five minutes into the next UTC day that is not quiet."""
    day = now.replace(hour=0, minute=5, second=0, microsecond=0) + timedelta(days=1)
    while is_quiet(day):
        day += timedelta(days=1)
    return day


@dataclass
class Runner:
    """Downloads one part of the study (``pilot`` or ``study``), file by file."""

    client: ContentClient
    store: Store
    orders: Sequence[Mapping[str, Any]]
    titles: Mapping[str, str]
    abstracts: Mapping[str, str]
    method_b: Any
    part: str = "study"
    max_files: int = MAX_FILES
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    sleep: Callable[[float], None] = time.sleep
    echo: Callable[[str], None] = print
    #: Whether to wait for the next day at a limit, or to stop there.
    wait: bool = True
    pace: float = PACE_SECONDS
    stop_file: Path | None = None
    #: The shares of study texts that cannot be used that end the run, for a decision: of the
    #: texts in another language, and of the others.
    max_ineligible: float = reporting.MAX_INELIGIBLE_SHARE
    max_other_language: float = reporting.MAX_OTHER_LANGUAGE_SHARE

    def queue(self) -> list[dict[str, Any]]:
        index = self.store.rows()
        pick = wanted_pilot if self.part == "pilot" else wanted
        return [r for r in pick(self.orders, index) if r["id"] not in index]

    def examine(self, row: Mapping[str, Any], xml: bytes, gz: int, record: Any) -> dict[str, Any]:
        """A text's index row: sizes, hash and the verdict. No text and no title in it."""
        base = {
            **{k: row[k] for k in ("id", "group", "period", "rank")},
            "part": self.part,
            "xml_bytes": len(xml),
            "gz_bytes": gz,
            "xml_sha256": hashlib.sha256(xml).hexdigest() if xml else "",
            "downloaded_utc": record.ts_utc[:19] + "Z" if record else "",
            "credits": record.credits_used if record else "",
        }
        if not xml:
            return {**base, "eligible": 0, "reason": NO_FILE, "words": 0}
        title, abstract = (t.get(row["id"], "") for t in (self.titles, self.abstracts))
        return {**base, **verdict_fields(title, abstract, xml, self.method_b)}

    def one(self, row: Mapping[str, Any]) -> dict[str, Any]:
        """Get one work's text, or take it from the drive if it is there, and index it."""
        self.store.check()
        wid = row["id"]
        if self.store.has(wid):
            xml = self.store.read(wid)
            entry = self.examine(row, xml, self.store.path(wid).stat().st_size, None)
            self.store.add(entry)
            return entry
        record: Any = None
        try:
            xml, record = self.client.ask(
                "GET", wid, purpose=f"reporting {self.part} text", credits=FILE_CREDITS
            )
        except HTTPStatusError as exc:
            if exc.status != 404:
                raise
            xml = b""
        gz = self.store.save(wid, xml) if xml else 0
        entry = self.examine(row, xml, gz, record)
        self.store.add(entry)
        if record is not None and record.credits_used > FILE_CREDITS:
            raise PriceStop(
                f"a file cost ${credits_to_usd(record.credits_used):.4f}, more than "
                f"${credits_to_usd(FILE_CREDITS):.2f}"
            )
        return entry

    def too_many_ineligible(self) -> str:
        """Why the run must stop for a decision, or nothing: too few study texts can be used."""
        found = unusable(self.store.rows().values())
        if found["tried"] < reporting.MIN_TRIED:
            return ""
        out = []
        if found["other_language_share"] > self.max_other_language:
            out.append(f"{found['other_language']} of {found['tried']} study texts are not English")
        if found["ineligible_share"] > self.max_ineligible:
            rest = found["tried"] - found["other_language"]
            out.append(f"{found['ineligible']} of {rest} English study texts are not eligible")
        return " and ".join(out) + ": the maintainer decides" if out else ""

    def room(self, probe: str) -> datetime | None:
        """None when one more file may be asked for now; else when to look again."""
        now = self.clock()
        if is_quiet(now):
            return next_day(now)
        today = now.strftime("%Y-%m-%d")
        if self.client.usage.files_on(today) >= self.max_files:
            return next_day(now)
        if self.client.usage.credits_on(today) + FILE_CREDITS > self.client.cap_credits:
            return next_day(now)
        end = self.client.window_end
        if end is None or now >= end:
            self.client.balance(probe)  # free: a new start, or a new budget window
            end = self.client.window_end
        if self.client.credits_today() + FILE_CREDITS > self.client.cap_credits:
            again = (end or now) + timedelta(minutes=2)
            return again if not is_quiet(again) else next_day(again)
        return None

    def pause(self, until: datetime) -> bool:
        """Wait in steps of a minute, the drive checked at each; False when asked to stop."""
        while self.clock() < until:
            self.store.check()
            if self.stop_file is not None and self.stop_file.exists():
                return False
            left = (until - self.clock()).total_seconds()
            self.sleep(max(1.0, min(60.0, left)))
        return True

    def run(self) -> str:
        """Until the part is complete: ``done``, ``limit`` (not waiting) or ``stopped``."""
        troubles = 0
        while True:
            self.store.check()
            if self.stop_file is not None and self.stop_file.exists():
                self.say("stopped: the stop file is there")
                return "stopped"
            if self.part == "study" and (why := self.too_many_ineligible()):
                self.say(f"stopped: {why}")
                return "stopped"
            queue = self.queue()
            if not queue:
                self.say(f"done: every work of the {self.part} part has its text")
                return "done"
            on_drive = next((r for r in queue if self.store.has(r["id"])), None)
            until: datetime | None = None
            try:
                if on_drive is None:
                    until = self.room(queue[0]["id"])
                if until is None:
                    entry = self.one(on_drive or queue[0])
                    troubles = 0
                    self.say(self.line(entry, len(queue) - 1))
                    if on_drive is None and self.queue():
                        self.sleep(self.pace)
                    continue
                why = "the day's limit, a quiet day or the budget window"
            except (BudgetStop, BudgetExhausted):
                end = self.client.window_end
                now = self.clock()
                until = end + timedelta(minutes=2) if end and end > now else next_day(now)
                why = "the budget is used up"
            except RetriesExhausted as exc:
                troubles += 1
                if troubles > 24:
                    raise
                until, why = self.clock() + timedelta(hours=1), str(exc)
            if not self.wait:
                self.say(f"at a limit ({why}); {len(queue)} works left")
                return "limit"
            self.say(f"waiting until {until:%Y-%m-%d %H:%M} UTC: {why}; {len(queue)} works left")
            if not self.pause(until):
                self.say("stopped: the stop file is there")
                return "stopped"

    def line(self, entry: Mapping[str, Any], left: int) -> str:
        said = "eligible" if str(entry["eligible"]) == "1" else f"not eligible: {entry['reason']}"
        return (
            f"{entry['id']} {entry['group']} {entry['period']} rank {entry['rank']}: "
            f"{int(entry['gz_bytes']):,} bytes, {int(entry['words']):,} words, {said}; {left} left"
        )

    def say(self, line: str) -> None:
        self.echo(f"{self.clock():%Y-%m-%d %H:%M:%SZ} {line}")


# -- one runner at a time, on its own --------------------------------------------------------------


class Lock:
    """One downloader at a time. The system frees the lock when the process ends, however it
    ends."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._handle: Any = None

    def take(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        handle.seek(0)
        handle.truncate()
        handle.write(f"{os.getpid()}\n")
        handle.flush()
        self._handle = handle
        return True

    def free(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None

    def holder(self) -> str | None:
        """The process id of the running downloader, or None."""
        if self.take():
            self.free()
            return None
        return self.path.read_text().strip() or "unknown"


def detach(command: Sequence[str], log: Path) -> int:
    """Start a command in a session of its own, kept awake, its output added to ``log``; its
    process id. It goes on when the window that started it is closed."""
    awake = ["/usr/bin/caffeinate", "-i"] if Path("/usr/bin/caffeinate").exists() else []
    log.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}
    with log.open("ab") as out:
        process = subprocess.Popen(
            [*awake, *command],
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            env=env,
        )
    return process.pid


def own_command(
    paths_data: Path,
    works: Path,
    max_ineligible: float = reporting.MAX_INELIGIBLE_SHARE,
    max_other_language: float = reporting.MAX_OTHER_LANGUAGE_SHARE,
) -> list[str]:
    """The downloader's own command line. It holds no key: the process reads it by name."""
    return [
        sys.executable,
        "-m",
        "commatlas.cli",
        "--data-dir",
        str(paths_data),
        "reporting",
        "download",
        "--works",
        str(works),
        "--max-ineligible",
        str(max_ineligible),
        "--max-other-language",
        str(max_other_language),
    ]


# -- how far it is ---------------------------------------------------------------------------------


def unusable(rows: Iterable[Mapping[str, str]]) -> dict[str, Any]:
    """The study texts that cannot be used, in two shares: those in another language, of all the
    texts tried, and the other ineligible ones, of the texts in English."""
    study = [r for r in rows if r["part"] == "study"]
    other_language = sum(r["reason"] == reporting.NOT_ENGLISH for r in study)
    ineligible = sum(r["eligible"] != "1" for r in study) - other_language
    english = len(study) - other_language
    return {
        "tried": len(study),
        "other_language": other_language,
        "other_language_share": round(other_language / len(study), 4) if study else 0.0,
        "ineligible": ineligible,
        "ineligible_share": round(ineligible / english, 4) if english else 0.0,
    }


def progress(
    orders: Sequence[Mapping[str, Any]], index: Mapping[str, Mapping[str, str]], now: datetime
) -> dict[str, Any]:
    """Counts: files, sizes, prices, replaced works by reason and cell, and the expected last day
    at ``MAX_FILES`` files a day (the share replaced so far goes on, quiet days left out)."""
    study = [r for r in index.values() if r["part"] == "study"]
    eligible = [r for r in study if r["eligible"] == "1"]
    replaced = [r for r in index.values() if r["eligible"] != "1"]
    need = sum(1 for r in wanted(orders, index) if r["id"] not in index)
    share = (len(study) - len(eligible)) / len(study) if study else 0.0
    files = round(need / (1 - share)) if share < 1 else need
    last = now
    left = files
    while left > 0:
        last = next_day(last)
        left -= MAX_FILES
    credits = Counter(r["credits"] for r in index.values() if r["credits"] not in ("", "0"))
    return {
        "files": len(index),
        "pilot_files": len(index) - len(study),
        "study_files": len(study),
        "study_eligible": len(eligible),
        "study_left": need,
        "gz_megabytes": round(sum(int(r["gz_bytes"] or 0) for r in index.values()) / 1e6, 2),
        "xml_megabytes": round(sum(int(r["xml_bytes"] or 0) for r in index.values()) / 1e6, 2),
        "credits_per_file": dict(sorted(credits.items())),
        "unusable": unusable(study),
        "other_language_by_cell": dict(
            Counter(
                f"{r['group']} {r['period']}" for r in study if r["reason"] == reporting.NOT_ENGLISH
            )
        ),
        "replaced_by_reason": dict(Counter(r["reason"] for r in replaced).most_common()),
        "replaced_by_part": dict(Counter(r["part"] for r in replaced)),
        "expected_last_day_utc": f"{last:%Y-%m-%d}",
    }


def pilot_ids(
    orders: Sequence[Mapping[str, Any]], index: Mapping[str, Mapping[str, str]]
) -> list[str]:
    """The pilot's works that have an eligible text. A spare (a text downloaded in the place of
    one that a later check let in) is not among them, and never enters the study either."""
    return [
        r["id"]
        for r in wanted_pilot(orders, index)
        if index.get(r["id"], {}).get("eligible") == "1"
    ]


_PARAMETER = re.compile(
    rb"(?i)[?&](?:api_key|key|token|sig|signature|x-amz-[a-z-]+)=(?!REDACTED)[A-Za-z0-9%_\-.]{8,}"
)


def scan_for_key(paths: Iterable[Path], key: str) -> dict[str, int]:
    """How many files under ``paths`` hold the key, or an address with a key or signature
    parameter. Counts only: neither a match nor its place is returned."""
    needle = key.encode()
    out = {"files": 0, "bytes": 0, "key": 0, "parameter": 0}
    for top in paths:
        files = [top] if top.is_file() else (p for p in top.rglob("*") if p.is_file())
        for path in files:
            data = path.read_bytes()
            if data[:2] == b"\x1f\x8b":
                data += gzip.decompress(data)
            out["files"] += 1
            out["bytes"] += len(data)
            out["key"] += needle in data
            out["parameter"] += bool(_PARAMETER.search(data))
    return out
