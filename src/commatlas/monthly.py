"""The monthly update: the last 24 months pulled again, compared with the previous version,
the changed and new works tagged under the re-tagging rule, and the next version built.

**The store** (``Store``) lives on the data drive (``data/monthly``, a symlink like
``data/raw``):
- ``state.json``: every version, its internal works table and exclusions, and whether it was
  delivered. The base of a run is the last delivered version.
- ``base/1.0.0/``: a copy of version 1.0.0's internal works table and exclusions;
- ``codes/``: the codes store (``codestore``);
- ``runs/<run date>/``: one run's files and its record, ``run.json``;
- ``release/<version>/``: the pack, with ``<version>-inputs.json`` and the gold table beside it.

**One run** (``commatlas monthly run``) goes through these stages, each recorded in
``run.json`` once done, so the same command resumes where it stopped:
1. ``estimate``: the window's works, pages and cost from group-bys, refused above a ceiling;
2. ``harvest``: every included journal, the window's publication dates, through the
   cost-capped client; a journal already complete is skipped, so a budget stop resumes the
   next UTC day;
3. ``check``: every journal's harvest complete, works equal to ``meta.count``, unique ids;
4. ``normalize``: one row per work, then, as for version 1.0.0, the JMLE rule and the
   exclusions, and the language check on the abstracts;
5. ``returned``: the base's works dated in the window that the harvest did not return, each
   read by a free single-record lookup (at most 500): merged, deleted, moved, or found and
   read again; past the limit, not checked. They stay, flagged, and are never deleted;
6. ``merge``: the next internal works table;
7. ``diff``: each change, by kind, as a row of the changes table;
8. ``select``: the works of the tagging population whose input key (the normalized text key,
   ``codestore.input_key``) has no codes; a merged, moved or deleted record is outside it;
9. ``tag``: the selection in slices, each a ``commatlas tag`` run under the frozen set-up,
   with the stop rule of the population run before each slice and a cap on the run; with
   ``plan_only``, the plan and its projection only, before any call;
10. ``build``: the version's codes (each with the version that first released it; a work
    that lost only its abstract or its English keeps its codes), the changes rows of retagged
    and untagged works, the pack, and the release check.

**The base is the public version.** ``compare_public`` (``commatlas monthly public``) compares
the last delivered version with the one the dataset's ``main`` holds; the monthly job starts no
run unless they are the same.

**A draft closed without a merge** is taken back with ``withdraw`` (``commatlas monthly
withdraw``): the version is no longer the base, and the next run compares with the one before
it. The state is written once and no file is moved; the codes that were paid for stay in the
codes store, so no work is tagged twice for the same text.

Nothing is printed or written to a tracked file but counts, names and paths; the files with
ids stay in the store.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from commatlas import codestore, drift, fields, normalize, pack
from commatlas.codestore import CodeStore, input_key, plain_key
from commatlas.journals import Journal

FIRST_VERSION = "1.0.0"
WINDOW_MONTHS = 24
LOOKUP_LIMIT = 500
#: The cap on one run's tagging, warm-ups included, in USD (the maintainer, 2026-11-26).
TAG_CAP = 5.0
#: A window whose estimate costs more than this is refused (USD).
MAX_ESTIMATE = 0.30
STAGES = (
    "estimate",
    "harvest",
    "check",
    "normalize",
    "returned",
    "merge",
    "diff",
    "select",
    "tag",
    "build",
)
#: The fields that decide the tagging population; a change in one is a ``field`` row.
FIELDS_CHECKED = ("type", "language", "tag_language", "journal_key", "excluded")
RUN_ID = "monthly-{day}-claude-haiku-5-5-s{number:02d}"
LOOKUP_SELECT = None  # the whole record: a found work's row is read again from it
#: The internal works table from the monthly updates on.
SCHEMA = pa.schema(
    [*normalize.SCHEMA, ("record_status", pa.string()), ("merged_into", pa.string())]
)
#: Exit codes of ``commatlas monthly run``.
DONE, STOPPED_BUDGET, STOPPED = 0, 3, 6
#: Exit codes of ``commatlas monthly public``: the dataset's main holds the store's base, an
#: older version, a newer one, or could not be read.
PUBLIC_SAME, PUBLIC_OLDER, PUBLIC_NEWER, PUBLIC_UNREAD = 0, 3, 4, 5


class MonthlyStop(RuntimeError):
    """A stage cannot go on; ``code`` is the exit code, and the message says what to do."""

    def __init__(self, message: str, code: int = STOPPED):
        super().__init__(message)
        self.code = code


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def months_back(day: date, months: int) -> date:
    """The same day ``months`` months earlier (the month's last day when it has fewer)."""
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    month += 1
    for d in (day.day, 30, 29, 28):
        try:
            return date(year, month, min(d, day.day))
        except ValueError:
            continue
    raise ValueError(day)


def window(run_date: date, months: int = WINDOW_MONTHS) -> tuple[str, str]:
    """The publication dates a run pulls again: ``months`` months back to the run date."""
    return months_back(run_date, months).isoformat(), run_date.isoformat()


def next_version(base: str, first_monthly: bool) -> str:
    """The next version: a minor one when the base has no changes table (the first monthly
    version adds the table, a new file), a patch one otherwise."""
    major, minor, patch = (int(x) for x in base.split("."))
    return f"{major}.{minor + 1}.0" if first_monthly else f"{major}.{minor}.{patch + 1}"


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)


# -- the store ------------------------------------------------------------------------------------


@dataclass
class Store:
    root: Path

    @property
    def state_path(self) -> Path:
        return self.root / "state.json"

    def base_dir(self, version: str) -> Path:
        return self.root / "base" / version

    @property
    def codes_dir(self) -> Path:
        return self.root / "codes"

    def run_dir(self, run_date: date) -> Path:
        return self.root / "runs" / run_date.isoformat()

    @property
    def releases(self) -> Path:
        return self.root / "release"

    def state(self) -> dict[str, Any]:
        if not self.state_path.exists():
            raise MonthlyStop(f"no state in {self.root}: run `commatlas monthly init` first", 2)
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def save(self, state: Mapping[str, Any]) -> None:
        write_json(self.state_path, state)

    def base(self) -> dict[str, Any]:
        delivered = [v for v in self.state()["versions"] if v.get("delivered")]
        if not delivered:
            raise MonthlyStop("no delivered version to compare with", 2)
        return delivered[-1]

    def path(self, text: str) -> Path:
        p = Path(text)
        return p if p.is_absolute() else self.root / p

    def released(self) -> list[str]:
        """The versions the state holds as delivered, oldest first."""
        return [v["version"] for v in self.state()["versions"] if v.get("delivered")]

    def withdrawn(self) -> list[dict[str, Any]]:
        """The versions taken back (``withdraw``), oldest first: the pull request each went out
        as, and its pack's folder, under its new name once it was moved aside."""
        out = []
        for v in self.state()["versions"]:
            if not v.get("withdrawn"):
                continue
            where = v.get("pack") or f"release/{v['version']}"
            folder = self.releases / v["moved_aside"] if v.get("moved_aside") else self.path(where)
            out.append({"version": v["version"], "pr": v["withdrawn"]["pr"], "pack": folder})
        return out


def init(
    store: Store,
    codes: CodeStore,
    *,
    works: Path,
    exclusions: Path,
    tags: Path,
    version: str = FIRST_VERSION,
) -> dict[str, Any]:
    """The store's start: a copy of the first version's internal works table and exclusions
    (the originals are never changed), the codes store seeded with its codes, and the state.
    Refused when the store has a state already."""
    from commatlas.codestore import seed

    if store.state_path.exists():
        raise MonthlyStop(f"{store.state_path} exists already", 2)
    base = store.base_dir(version)
    base.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(works, base / "works.parquet")
    shutil.copyfile(exclusions, base / "exclusions.csv")
    seeded = seed(codes, tags, base / "works.parquet")
    state = {
        "what": "the monthly update's state: every version, its tables, whether it was delivered",
        "key_rule": codestore.KEY_RULE,
        "versions": [
            {
                "version": version,
                "works": str((base / "works.parquet").relative_to(store.root)),
                "exclusions": str((base / "exclusions.csv").relative_to(store.root)),
                "codes": str((codes.folder / codestore.SEED).relative_to(store.root)),
                "changes": False,
                "delivered": True,
                "added_utc": _now(),
            }
        ],
    }
    store.save(state)
    return {"version": version, **seeded, "works_sha256": pack.sha256_file(base / "works.parquet")}


# -- one run --------------------------------------------------------------------------------------


@dataclass
class Run:
    """One monthly run: its folder, its record and its settings."""

    store: Store
    paths: Any
    run_date: date
    record: dict[str, Any] = field(default_factory=dict)
    log: Callable[[str], None] = print

    @property
    def folder(self) -> Path:
        return self.store.run_dir(self.run_date)

    @property
    def record_path(self) -> Path:
        return self.folder / "run.json"

    def file(self, name: str) -> Path:
        return self.folder / name

    def load_or_start(self, version: str | None = None, tag_cap: float = TAG_CAP) -> None:
        if self.record_path.exists():
            self.record = json.loads(self.record_path.read_text(encoding="utf-8"))
            if version and version != self.record["version"]:
                raise MonthlyStop(
                    f"this run builds {self.record['version']}, not {version}: give the same "
                    "version, or another run date",
                    2,
                )
            return
        base = self.store.base()
        rule = self.store.state().get("key_rule", codestore.PLAIN_RULE)
        if rule != codestore.KEY_RULE:
            raise MonthlyStop(
                f"the codes store is keyed by the {rule} key, not the {codestore.KEY_RULE} one: "
                "run `commatlas monthly rekey` first",
                2,
            )
        start, end = window(self.run_date)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.record = {
            "what": "one monthly run: its window, its base, its stages (counts only)",
            "run_date": self.run_date.isoformat(),
            "window": {"from": start, "to": end},
            "base_version": base["version"],
            "version": version or next_version(base["version"], not base.get("changes")),
            "tag_cap": tag_cap,
            "key_rule": rule,
            "started_utc": _now(),
            "stages": {},
        }
        self.save()

    def save(self) -> None:
        write_json(self.record_path, self.record)

    def done(self, stage: str) -> bool:
        return stage in self.record["stages"]

    def mark(self, stage: str, counts: Mapping[str, Any]) -> None:
        self.record["stages"][stage] = {"done_utc": _now(), **counts}
        self.save()

    @property
    def dates(self) -> dict[str, str]:
        return {"from_date": self.record["window"]["from"], "to_date": self.record["window"]["to"]}


# -- rows -----------------------------------------------------------------------------------------


def as_schema(table: pa.Table) -> pa.Table:
    """A works table in the monthly schema: a first version's table gets every record current."""
    if "record_status" not in table.schema.names:
        table = table.append_column("record_status", pa.array(["current"] * table.num_rows))
    if "merged_into" not in table.schema.names:
        table = table.append_column("merged_into", pa.nulls(table.num_rows, pa.string()))
    return table.select(SCHEMA.names).cast(SCHEMA)


def in_language_scope(r: Mapping[str, Any]) -> bool:
    """The works the language check reads, as for version 1.0.0."""
    return (
        r["type"] in ("article", "review")
        and r["journal_tag_scope"] == "yes"
        and bool(r["has_abstract"])
        and not r["excluded"]
    )


def finish_rows(
    rows: list[dict[str, Any]],
    exclusions: Sequence[Any],
    journals: Mapping[str, Journal],
    method_b: Any,
    known: Iterable[str],
) -> Counter[str]:
    """Flag the excluded rows and set ``tag_language`` by the language check, in place, as
    version 1.0.0 did; every row is current. Returns the counts."""
    from commatlas import language
    from commatlas.exclusions import ExclusionIndex

    index = ExclusionIndex(exclusions)
    known = frozenset(known)
    counts: Counter[str] = Counter()
    for r in rows:
        j = journals.get(r["journal_key"])
        rules = index.rules_for(r["id"], r["source_id"], j.openalex_source_id if j else None)
        r["excluded"], r["exclusion_rule"] = bool(rules), ";".join(rules) or None
        counts["excluded"] += bool(rules)
        r["tag_language"], r["language_source"] = r["language"], "declared"
        r["record_status"], r["merged_into"] = "current", None
        if in_language_scope(r):
            result = language.check(r["abstract"], method_b)
            counts[f"language_{result.status}"] += 1
            tag = language.tag_language(r["language"], result.status, result.detected, known=known)
            if tag != (r["language"] or None):
                r["tag_language"], r["language_source"] = tag, "detected"
                counts["language_changed"] += 1
    return counts


def change_row(version: str, previous: str, wid: str, kind: str, **values: Any) -> dict:
    row: dict[str, Any] = {name: None for name in fields.names("changes")}
    row.update(id=wid, version=version, previous_version=previous, kind=kind, **values)
    return row


def text_change(
    version: str, previous: str, wid: str, name: str, old: str | None, new: str | None
) -> dict | None:
    """The changes row of a title or an abstract, or None when it did not change."""
    k = drift.kind(old, new)
    if k is None:
        return None
    detail = k
    if k == drift.ADDED_REMOVED:
        detail = "added" if old is None else "removed"
    added = removed = None
    if k == drift.DIFFERENT:
        a = Counter((drift.normalized(old) or "").split())
        b = Counter((drift.normalized(new) or "").split())
        added, removed = sum((b - a).values()), sum((a - b).values())
    return change_row(
        version,
        previous,
        wid,
        name,
        detail=detail,
        old_value=pack.sha256_text(old) if old is not None else None,
        new_value=pack.sha256_text(new) if new is not None else None,
        words_added=added,
        words_removed=removed,
    )


def diff_rows(
    version: str,
    previous: str,
    old: Mapping[str, Mapping[str, Any]],
    new: Mapping[str, Mapping[str, Any]],
    statuses: Mapping[str, tuple[str, str | None]],
) -> list[dict]:
    """Every changes row between the base's rows (``old``) and the next ones (``new``), for
    the works the run touched; ``statuses`` holds the not-returned works' (status,
    merged_into), with ``found`` for one read again. Works excluded on both sides, and new
    works that are excluded, have no rows (the exclusions table lists them).

    A work changed only by its title or abstract, a field of ``FIELDS_CHECKED`` or its status.
    OpenAlex's ``updated_date`` alone is not a change: it moved for 198 of the 200 works of the
    drift measurement in 15 days, so it writes no row (``updated_date_counts`` counts it)."""
    out: list[dict] = []
    for wid in sorted(set(old) | set(new)):
        a, b = old.get(wid), new.get(wid)
        if b is not None and b["excluded"] and (a is None or a["excluded"]):
            continue
        if a is None:
            out.append(change_row(version, previous, wid, "new"))
            continue
        if wid in statuses:
            status, into = statuses[wid]
            out.append(
                change_row(version, previous, wid, "not_returned", detail=status, merged_into=into)
            )
        if b is None or b is a:
            continue
        for name in FIELDS_CHECKED:
            if a[name] != b[name]:
                out.append(
                    change_row(
                        version,
                        previous,
                        wid,
                        "field",
                        detail=name,
                        old_value=None if a[name] is None else str(a[name]),
                        new_value=None if b[name] is None else str(b[name]),
                    )
                )
        for name in ("title", "abstract"):
            row = text_change(version, previous, wid, name, a[name], b[name])
            if row is not None:
                out.append(row)
    return out


def updated_date_counts(
    old: Mapping[str, Mapping[str, Any]],
    new: Mapping[str, Mapping[str, Any]],
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, int]:
    """The works of both sides whose ``updated_date`` moved, and those of them with no changes
    row: one line of the diff report, never a row of the changes table."""
    changed = {
        wid
        for wid, a in old.items()
        if (b := new.get(wid)) is not None
        and not (a["excluded"] and b["excluded"])
        and a["updated_date"] != b["updated_date"]
    }
    with_rows = {r["id"] for r in rows}
    return {"updated_date": len(changed), "updated_date_only": len(changed - with_rows)}


def diff_counts(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The counts of the changes rows: works by kind, details, and for different words the
    size of the change."""
    by_kind = {k: len({r["id"] for r in rows if r["kind"] == k}) for k, _ in fields.CHANGE_KINDS}
    detail = Counter(f"{r['kind']}:{r['detail']}" for r in rows if r["detail"])
    sizes: Counter[str] = Counter()
    for r in rows:
        if r["detail"] == drift.DIFFERENT:
            n = (r["words_added"] or 0) + (r["words_removed"] or 0)
            band = (
                "1_to_2"
                if n <= 2
                else "3_to_10"
                if n <= 10
                else "11_to_50"
                if n <= 50
                else "over_50"
            )
            sizes[f"{r['kind']}:{band}"] += 1
    return {
        "rows": len(rows),
        "works_by_kind": by_kind,
        "by_detail": dict(sorted(detail.items())),
        "different_words_by_size": dict(sorted(sizes.items())),
    }


def untagged_reasons(row: Mapping[str, Any]) -> list[str]:
    """Why a work is outside the tagging population: ``excluded``, or the pack's reasons."""
    return ["excluded"] if row["excluded"] else pack.untagged_reasons(row)


def selection_kinds(
    selected: Iterable[str],
    keys: Mapping[str, str],
    base_keys: Mapping[str, str],
    base_population: set[str],
) -> dict[str, str]:
    """Why each selected work needs codes: ``new`` (not in the base), ``changed`` (its text
    changed), ``entered`` (it joined the population) or ``waiting`` (pending since an earlier
    run). ``base_keys`` holds the base's works (an empty key outside its population)."""
    out: dict[str, str] = {}
    for wid in selected:
        if wid not in base_keys:
            out[wid] = "new"
        elif wid not in base_population:
            out[wid] = "entered"
        elif base_keys[wid] != keys[wid]:
            out[wid] = "changed"
        else:
            out[wid] = "waiting"
    return out


def old_code_values(stored: Mapping[str, Any]) -> dict[str, Any]:
    """The old_* columns of a changes row from a stored row of codes."""
    codes = pack.release_codes(stored)
    return {
        "old_tag_run_id": stored["run_id"],
        "old_tagged_utc": stored["answered_utc"],
        **{f"old_{k}": v for k, v in codes.items()},
    }


def slice_size(cap: float, per_work: float, warm_ups: float, top: int = 10_000) -> int:
    """The largest slice whose cost limit (reserve per work, plus its warm-ups) is at most
    half the cap, at most ``top``: the cap guard then lets at least two slices start."""
    room = cap / 2 - warm_ups
    if room <= per_work:
        raise MonthlyStop(f"a cap of ${cap:.2f} leaves no room for one slice", 2)
    return max(1, min(top, math.floor(room / per_work)))


def read_rows(path: Path, ids: Iterable[str] | None = None, columns: Sequence[str] | None = None):
    """Rows of a works table as dicts by id, all of them or only ``ids``."""
    t = pq.read_table(path, columns=list(columns) if columns else None)
    if ids is not None:
        t = t.filter(pc.is_in(t["id"], value_set=pa.array(sorted(set(ids)), type=pa.string())))
    return {r["id"]: r for r in t.to_pylist()}


# -- the stages -----------------------------------------------------------------------------------


def included(journals: Sequence[Journal]) -> list[Journal]:
    return [j for j in journals if j.include == "yes"]


def stage_estimate(run: Run, client: Any, journals: Sequence[Journal], ceiling: float) -> dict:
    from commatlas.estimate import estimate_backfill, seconds_per_page_from_log
    from commatlas.usage import UsageLog

    rows = UsageLog(run.paths.usage_log).rows()
    try:
        spp = seconds_per_page_from_log(rows, purpose_prefix="harvest")
    except ValueError:  # no harvest in the log yet: the time is only a guess
        spp = 1.0
    est = estimate_backfill(
        client,
        included(journals),
        from_date=run.dates["from_date"],
        to_date=run.dates["to_date"],
        seconds_per_page=spp,
    )
    counts = {
        "journals": len(est.journals),
        "works": est.works,
        "pages": est.pages,
        "credits": est.credits,
        "cost_usd": round(est.cost_usd, 4),
        "ceiling_usd": ceiling,
    }
    if est.cost_usd > ceiling:
        raise MonthlyStop(
            f"the window's estimate is ${est.cost_usd:.4f}, above the ${ceiling:.2f} ceiling: "
            "nothing was harvested",
            2,
        )
    return counts


def stage_harvest(run: Run, client: Any, journals: Sequence[Journal]) -> dict:
    from commatlas.client import StopHarvest
    from commatlas.harvest import (
        harvest_journal,
        is_complete,
        journal_dir,
        journal_query,
        latest_manifest,
    )

    counts: Counter[str] = Counter()
    targets = included(journals)
    for n, j in enumerate(targets, 1):
        out_dir = journal_dir(run.paths.raw, j.key)
        before = latest_manifest(out_dir, journal_query(j, **run.dates).url)
        if before is not None and is_complete(before, out_dir):
            counts["complete_before"] += 1
            continue
        try:
            result = harvest_journal(
                client, j, raw_dir=run.paths.raw, run_id=client.run_id, **run.dates
            )
        except StopHarvest as exc:
            raise MonthlyStop(f"{exc}; run the same command after midnight UTC", 3) from exc
        counts["harvested"] += 1
        counts["works"] += result.works
        counts["credits"] += result.credits
        if not result.complete:
            raise MonthlyStop(
                f"journal {n} of {len(targets)} stopped ({result.stop_kind}): "
                f"{result.stop_reason}; run the same command to resume",
                3 if result.stop_kind == "budget" else STOPPED,
            )
        if n % 50 == 0:
            run.log(f"  harvest: {n} of {len(targets)} journals")
    return {"journals": len(targets), **counts}


def stage_check(run: Run, journals: Sequence[Journal]) -> dict:
    from commatlas.harvest import check_manifest, journal_dir, journal_query, latest_manifest

    failed, works = 0, 0
    started, finished = [], []
    for j in included(journals):
        out_dir = journal_dir(run.paths.raw, j.key)
        m = latest_manifest(out_dir, journal_query(j, **run.dates).url)
        problems = check_manifest(m, out_dir, deep=True)
        failed += bool(problems)
        works += int((m or {}).get("works") or 0)
        started += [m["started_utc"]] if m and m.get("started_utc") else []
        finished += [m["finished_utc"]] if m and m.get("finished_utc") else []
        if problems:
            run.log(f"  FAIL {j.name}: {'; '.join(problems)}")
    if failed:
        raise MonthlyStop(f"{failed} journals failed the harvest check")
    # When the window was pulled, by its manifests: a run's date is not the harvest's UTC day
    # (a run dated by hand, or one that resumes after a daily stop)
    return {
        "journals": len(included(journals)),
        "works": works,
        "first_utc": min(started, default=None),
        "last_utc": max(finished, default=None),
    }


def harvest_when(run: Run) -> str:
    """When the window was pulled again, by its manifests' UTC days ("on 2026-11-27 (UTC)")."""
    check = run.record["stages"].get("check", {})
    first, last = (check.get("first_utc") or "")[:10], (check.get("last_utc") or "")[:10]
    if first and last:
        return f"on {first} (UTC)" if first == last else f"from {first} to {last} (UTC)"
    return f"in the run of {run.record['run_date']}"


def harvest_sentence(run: Run) -> str:
    """The pack's harvest dates: 1.0.0's, then the window's re-pull."""
    window = run.record["window"]
    return (
        f"{pack.HARVEST}; the works dated {window['from']} to {window['to']} again "
        f"{harvest_when(run)}"
    )


def stage_normalize(
    run: Run, journals: Sequence[Journal], method_b: Any, known: Iterable[str]
) -> dict:
    from commatlas.exclusions import load_exclusions, write_exclusions
    from commatlas.quality import jmle_exclusions

    base = run.store.base()
    base_exclusions = load_exclusions(run.store.path(base["exclusions"]))
    tmp = run.file("window_normalized.parquet")
    summary = normalize.normalize(
        journals, run.paths.raw, tmp, dates=run.dates, exclusions=base_exclusions
    )
    rows = pq.read_table(tmp).to_pylist()
    listed = {e.work_id for e in base_exclusions if e.work_id}
    new = [e for e in jmle_exclusions(rows) if e.work_id not in listed]
    exclusions = [*base_exclusions, *new]
    write_exclusions(run.file("exclusions.csv"), exclusions)
    by_key = {j.key: j for j in journals}
    counts = finish_rows(rows, exclusions, by_key, method_b, known)
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), run.file("window.parquet"))
    tmp.unlink()
    return {
        "works": len(rows),
        "repeated_ids_dropped": summary.duplicates,
        "new_exclusions": len(new),
        **dict(sorted(counts.items())),
    }


def lookup_work(client: Any, wid: str) -> dict[str, Any] | None:
    """One free single-record lookup of the whole record, the id masked in the log; None for
    a 404."""
    from commatlas.client import HTTPStatusError

    base = "https://api.openalex.org"
    try:
        payload, _ = client.get_json(
            f"{base}/works/{wid}",
            purpose="monthly: a work not returned",
            expected_credits=0,
            log_url=f"{base}/works/W-masked",
        )
    except HTTPStatusError as exc:
        if exc.status == 404:
            return None
        raise
    return payload


def same_journal(work: Mapping[str, Any], journal: Journal) -> bool:
    source = (work.get("primary_location") or {}).get("source") or {}
    if journal.by_source:
        return normalize.short_id(source.get("id")) == journal.openalex_source_id
    return bool(set(source.get("issn") or []) & set(journal.harvest_issns))


def stage_returned(
    run: Run,
    client: Any,
    journals: Sequence[Journal],
    method_b: Any,
    known: Iterable[str],
    limit: int = LOOKUP_LIMIT,
) -> dict:
    from commatlas.exclusions import load_exclusions

    base = run.store.base()
    start, end = run.record["window"]["from"], run.record["window"]["to"]
    keys = {j.key for j in included(journals)}
    by_key = {j.key: j for j in journals}
    pulled = set(pq.read_table(run.file("window.parquet"), columns=["id"])["id"].to_pylist())
    t = pq.read_table(
        run.store.path(base["works"]), columns=["id", "publication_date", "excluded", "journal_key"]
    )
    missing = sorted(
        r["id"]
        for r in t.to_pylist()
        if r["publication_date"] is not None
        and start <= r["publication_date"].isoformat() <= end
        and not r["excluded"]
        and r["journal_key"] in keys
        and r["id"] not in pulled
    )
    base_rows = read_rows(run.store.path(base["works"]), ids=missing, columns=["id", "journal_key"])
    exclusions = load_exclusions(run.file("exclusions.csv"))
    statuses: list[dict[str, Any]] = []
    found: list[dict[str, Any]] = []
    for n, wid in enumerate(missing):
        if n >= limit:
            statuses.append({"id": wid, "status": "not_checked", "merged_into": None})
            continue
        work = lookup_work(client, wid)
        if work is None:
            statuses.append({"id": wid, "status": "deleted", "merged_into": None})
            continue
        got = normalize.short_id(work.get("id"))
        if got != wid:
            statuses.append({"id": wid, "status": "merged", "merged_into": got})
            continue
        journal = by_key[base_rows[wid]["journal_key"]]
        day = str(work.get("publication_date") or "")
        if not same_journal(work, journal) or day < "2000-01-01":
            statuses.append({"id": wid, "status": "moved", "merged_into": None})
            continue
        row = normalize.work_row(work, journal, client.run_id)
        found.append(row)
        statuses.append({"id": wid, "status": "found", "merged_into": None})
    finish_rows(found, exclusions, by_key, method_b, known)
    pq.write_table(pa.Table.from_pylist(found, schema=SCHEMA), run.file("found.parquet"))
    status_schema = pa.schema(
        [("id", pa.string()), ("status", pa.string()), ("merged_into", pa.string())]
    )
    pq.write_table(
        pa.Table.from_pylist(statuses, schema=status_schema), run.file("returned.parquet")
    )
    by = Counter(s["status"] for s in statuses)
    return {
        "not_returned": len(missing),
        "lookups": min(len(missing), limit),
        **dict(sorted(by.items())),
    }


def returned_statuses(run: Run) -> dict[str, tuple[str, str | None]]:
    t = pq.read_table(run.file("returned.parquet")).to_pylist()
    return {r["id"]: (r["status"], r["merged_into"]) for r in t}


def stage_merge(run: Run) -> dict:
    base = run.store.base()
    old = as_schema(pq.read_table(run.store.path(base["works"])))
    window_t = pq.read_table(run.file("window.parquet")).cast(SCHEMA)
    found_t = pq.read_table(run.file("found.parquet")).cast(SCHEMA)
    statuses = {k: v for k, v in returned_statuses(run).items() if v[0] != "found"}
    replaced = set(window_t["id"].to_pylist()) | set(found_t["id"].to_pylist())
    keep = old.filter(
        pc.invert(pc.is_in(old["id"], value_set=pa.array(sorted(replaced), type=pa.string())))
    )
    ids = keep["id"].to_pylist()
    status = keep["record_status"].to_pylist()
    into = keep["merged_into"].to_pylist()
    for i, wid in enumerate(ids):
        if wid in statuses:
            status[i], into[i] = statuses[wid]
    keep = keep.set_column(
        SCHEMA.names.index("record_status"), "record_status", pa.array(status, pa.string())
    )
    keep = keep.set_column(
        SCHEMA.names.index("merged_into"), "merged_into", pa.array(into, pa.string())
    )
    out = pa.concat_tables([keep, window_t, found_t])
    if len(set(out["id"].to_pylist())) != out.num_rows:
        raise MonthlyStop("the next works table would hold an id twice")
    pq.write_table(out, run.file("works.parquet"), compression="zstd")
    return {
        "works": out.num_rows,
        "kept_from_base": keep.num_rows,
        "from_the_window": window_t.num_rows,
        "found_by_lookup": found_t.num_rows,
        "by_record_status": dict(Counter(out["record_status"].to_pylist())),
    }


DIFF_COLUMNS = ["id", "updated_date", "title", "abstract", *FIELDS_CHECKED]


def touched(run: Run) -> set[str]:
    window_ids = pq.read_table(run.file("window.parquet"), columns=["id"])["id"].to_pylist()
    return set(window_ids) | set(returned_statuses(run))


def stage_diff(run: Run) -> dict:
    base = run.store.base()
    ids = touched(run)
    old = read_rows(run.store.path(base["works"]), ids=ids, columns=DIFF_COLUMNS)
    new = read_rows(run.file("works.parquet"), ids=ids, columns=DIFF_COLUMNS)
    rows = diff_rows(
        run.record["version"], run.record["base_version"], old, new, returned_statuses(run)
    )
    pq.write_table(
        pa.Table.from_pylist(rows, schema=fields.schema("changes")), run.file("diff.parquet")
    )
    return {**diff_counts(rows), **updated_date_counts(old, new, rows)}


POPULATION_COLUMNS = [
    "id",
    "title",
    "abstract",
    "type",
    "journal_tag_scope",
    "tag_language",
    "has_abstract",
    "excluded",
    "record_status",
]


def population_columns(path: Path) -> list[str]:
    """The population columns a works table has (a first version's has no record_status)."""
    names = set(pq.read_schema(path).names)
    return [c for c in POPULATION_COLUMNS if c in names]


def population_rows(path: Path, ids: Iterable[str] | None = None) -> Iterable[dict[str, Any]]:
    wanted = None if ids is None else set(ids)
    f = pq.ParquetFile(path)
    for batch in f.iter_batches(columns=population_columns(path), batch_size=50_000):
        for r in batch.to_pylist():
            if wanted is None or r["id"] in wanted:
                yield r


def population_keys(path: Path, ids: Iterable[str] | None = None) -> dict[str, str]:
    """work id -> input key (the normalized text key), for the works of the tagging population
    in a works table."""
    return {
        r["id"]: input_key(r["title"], r["abstract"])
        for r in population_rows(path, ids)
        if not untagged_reasons(r)
    }


def stage_select(run: Run, codes: CodeStore) -> dict:
    pairs = {
        r["id"]: (input_key(r["title"], r["abstract"]), plain_key(r["title"], r["abstract"]))
        for r in population_rows(run.file("works.parquet"))
        if not untagged_reasons(r)
    }
    keys = {w: k for w, (k, _) in pairs.items()}
    held = codes.keys()
    selected = sorted(w for w, k in keys.items() if (w, k) not in held)
    base = run.store.base()
    base_keys = population_keys(run.store.path(base["works"]), ids=selected)
    base_ids = set(pq.read_table(run.store.path(base["works"]), columns=["id"])["id"].to_pylist())
    known_ids = {w: (base_keys.get(w) or "") for w in selected if w in base_ids}
    kinds = selection_kinds(selected, keys, known_ids, set(base_keys))
    kind_schema = pa.schema([("id", pa.string()), ("kind", pa.string())])
    pq.write_table(
        pa.Table.from_pylist([{"id": w, "kind": k} for w, k in kinds.items()], schema=kind_schema),
        run.file("selection.parquet"),
    )
    key_schema = pa.schema(
        [("id", pa.string()), ("input_key", pa.string()), ("plain_key", pa.string())]
    )
    pq.write_table(
        pa.Table.from_pylist(
            [{"id": w, "input_key": k, "plain_key": p} for w, (k, p) in sorted(pairs.items())],
            schema=key_schema,
        ),
        run.file("keys.parquet"),
    )
    run.file("selection.txt").write_text(
        "# the works to tag: ids only\n" + "".join(f"{w}\n" for w in selected), encoding="utf-8"
    )
    return {
        "population": len(keys),
        "with_codes": len(keys) - len(selected),
        "selected": len(selected),
        "selected_by_kind": dict(sorted(Counter(kinds.values()).items())),
    }


def read_keys(run: Run, column: str = "input_key") -> dict[str, str]:
    """work id -> its key (``input_key``) or its plain key (``plain_key``), for the run's
    tagging population."""
    t = pq.read_table(run.file("keys.parquet"), columns=["id", column])
    return dict(zip(t["id"].to_pylist(), t[column].to_pylist(), strict=True))


def read_ids(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [s.strip() for s in lines if s.strip() and not s.startswith("#")]


def earlier_mean_cost(run: Run) -> dict[str, Any]:
    """The mean cost a work (warm-ups included) of the store's earlier runs that tagged works:
    the basis of the projection before any call. None when no run has tagged yet."""
    spent = works = 0.0
    used = []
    for path in sorted(run.store.root.glob("runs/*/run.json")):
        if path.parent.name >= run.record["run_date"]:
            continue
        tag = json.loads(path.read_text(encoding="utf-8")).get("stages", {}).get("tag") or {}
        if tag.get("works"):
            spent += float(tag["spent"])
            works += int(tag["works"])
            used.append(path.parent.name)
    return {"runs": used, "mean_cost_per_work": spent / works if works else None}


def tag_plan(run: Run, tagger: Any, cap: float, selection: Sequence[str]) -> dict[str, Any]:
    """The run's slices, planned before any call (``plan.json``, written once), with the
    projection: the selection at the earlier runs' mean cost a work, and the worst case, every
    slice's cost limit."""
    plan_path = run.file("plan.json")
    if plan_path.exists():
        return json.loads(plan_path.read_text(encoding="utf-8"))
    per_work, warm_ups = tagger.reserve(selection)
    size = slice_size(cap, per_work, warm_ups)
    chunks = [selection[i : i + size] for i in range(0, len(selection), size)]
    slices = []
    for k, ids in enumerate(chunks, 1):
        rid = RUN_ID.format(day=run.run_date.strftime("%Y%m%d"), number=k)
        ids_file = run.file(f"tags/{rid}.ids.txt")
        ids_file.parent.mkdir(parents=True, exist_ok=True)
        ids_file.write_text("".join(f"{w}\n" for w in ids), encoding="utf-8")
        slices.append({**tagger.plan(k, rid, ids), "run_id": rid, "ids_file": str(ids_file)})
    basis = earlier_mean_cost(run)
    mean = basis["mean_cost_per_work"]
    plan = {
        "what": "the run's slices, planned before any call: counts and limits only",
        "population_works": len(selection),
        "slice_size": size,
        "reserve_per_work": per_work,
        "warm_ups_per_slice": warm_ups,
        "cap": cap,
        "projection": {
            "basis_runs": basis["runs"],
            "mean_cost_per_work": mean,
            "projected": None if mean is None else round(mean * len(selection), 4),
            "worst_case": round(sum(s["cost_limit"] for s in slices), 4),
        },
        "slices": slices,
    }
    write_json(plan_path, plan)
    return plan


def stage_tag(run: Run, codes: CodeStore, tagger: Any, cap: float) -> dict:
    """The selection in slices under the frozen set-up, with the population run's stop rule
    before each slice: the projection and the cap guard against ``cap``. A slice that does not
    finish stops the command (the same command resumes it); the works no slice reached wait."""
    from commatlas import population

    selection = read_ids(run.file("selection.txt"))
    if not selection or cap <= 0:
        return {
            "works": 0,
            "slices": 0,
            "spent": 0.0,
            "stopped": None if not selection else "no cap",
            "pending": len(selection),
        }
    keys = read_keys(run)
    plain = read_keys(run, "plain_key")
    plan = tag_plan(run, tagger, cap, selection)
    stored = set(run.record.get("stored") or [])
    reported = list(run.record.get("reported") or [])
    stopped = None
    for row in plan["slices"]:
        k = row["slice"]
        while True:
            records = {
                s["slice"]: r
                for s in plan["slices"]
                if (r := tagger.record(s["run_id"])) is not None
            }
            decision = population.progress(plan, records, next_slice=k, reported=reported, cap=cap)
            code = decision["code"]
            if code == population.REPORT_CACHE:
                reported.append(max(k2 for k2, r in records.items() if r.get("complete")))
                run.log(f"  note: {decision['decision']}")
                continue
            break
        if code == population.RESUME:
            k = min(k2 for k2, r in records.items() if not r.get("complete"))
            row = next(s for s in plan["slices"] if s["slice"] == k)
        elif code != population.GO_ON:
            stopped = decision["decision"]
            break
        if k not in records or not records[k].get("complete"):
            run.log(f"  slice {k}: {row['works']} works, cost limit ${row['cost_limit']:.2f}")
            tagger.run(row)
            record = tagger.record(row["run_id"])
            if not record or not record.get("complete"):
                run.record["reported"] = reported
                run.save()
                raise MonthlyStop(f"slice {k} did not finish: run the same command to resume it")
        if row["run_id"] not in stored:
            rows = [r for r in tagger.rows(k, row["run_id"]) if not r["missing_variables"]]
            codes.add(row["run_id"], rows, keys, plain)
            stored.add(row["run_id"])
            run.record["stored"] = sorted(stored)
            run.save()
    records = {
        s["slice"]: r for s in plan["slices"] if (r := tagger.record(s["run_id"])) is not None
    }
    done = [r for r in records.values() if r.get("complete")]
    spent = sum(r["cost"] for r in records.values())
    tagged = sum(r["works"] for r in done)
    run.record["reported"] = reported
    progress = {"slices": records, "spent": spent, "stopped": stopped}
    write_json(run.file("progress.json"), progress)
    return {
        "works": tagged,
        "slices": len(done),
        "spent": round(spent, 4),
        "stopped": stopped,
        "pending": len(selection) - tagged,
        "missing_codes": sum(r.get("missing_codes", 0) for r in done),
        "first_utc": min((r["started_utc"] for r in done if r.get("started_utc")), default=None),
        "last_utc": max((r["ended_utc"] for r in done if r.get("ended_utc")), default=None),
        "cache_low": reported,
    }


def tag_rows_schema(names: Sequence[str]) -> pa.Schema:
    from commatlas import population

    return population.table_schema(names)


def codes_schema(names: Sequence[str]) -> pa.Schema:
    """A version's codes table: the population table's columns, the version that first
    released each work's codes, and for codes kept outside the tagging population, why."""
    return pa.schema(
        [
            *tag_rows_schema(names),
            ("codes_from_version", pa.string()),
            ("codes_kept_reasons", pa.list_(pa.string())),
        ]
    )


def base_codes(store: Store, base: Mapping[str, Any], names: Sequence[str]) -> dict[str, dict]:
    """work id -> the base version's codes row: its codes table (``codes`` in the state; the
    first version's is the store's seed part), with ``codes_from_version`` (the base version
    when the table has none) and ``codes_kept_reasons``."""
    path = store.path(base.get("codes") or f"codes/{codestore.SEED}")
    t = pq.read_table(path)
    out = {}
    for r in t.to_pylist():
        r.setdefault("codes_from_version", None)
        r["codes_from_version"] = r["codes_from_version"] or base["version"]
        r["codes_kept_reasons"] = list(r.get("codes_kept_reasons") or [])
        out[r["id"]] = r
    return out


def same_codes(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """Two rows of codes are the same answer: the same work, run and time."""
    return (a["id"], a["run_id"], a["answered_utc"]) == (b["id"], b["run_id"], b["answered_utc"])


def version_codes(
    run: Run,
    stored: Mapping[str, Mapping[str, Any]],
    base: Mapping[str, Mapping[str, Any]],
    names: Sequence[str],
) -> tuple[list[dict], list[dict], dict[str, Any]]:
    """The version's codes rows, the changes rows of the works tagged in the base that were
    tagged again or lost their codes, and the counts of the codes kept.

    - A work of the tagging population with codes for its current key (``stored``): those
      codes; ``codes_from_version`` is the base's when they are the base's own answer, else
      this version. A base work whose codes changed is ``retagged``, its old codes beside.
    - A work tagged in the base that is now outside the population only for the reasons of
      ``fields.KEPT_REASONS`` keeps the base's codes and ``codes_from_version``, with
      ``codes_kept_reasons`` (the maintainer, 2026-12-01). Any other base work without codes
      now is ``untagged`` (its reasons, or ``tags_pending``), its old codes beside."""
    version, previous = run.record["version"], run.record["base_version"]
    columns = tag_rows_schema(names).names
    rows: list[dict] = []
    extra: list[dict] = []
    retagged = []
    for wid in sorted(stored):
        r, b = stored[wid], base.get(wid)
        if b is not None and same_codes(r, b):
            since = b["codes_from_version"]
        else:
            since = version
            if b is not None:
                retagged.append(wid)
        rows.append({**{c: r.get(c) for c in columns}, "codes_from_version": since,
                     "codes_kept_reasons": []})  # fmt: skip
    gone = sorted(set(base) - set(stored))
    now = read_rows(
        run.file("works.parquet"), ids=gone, columns=population_columns(run.file("works.parquet"))
    )
    kept_by: Counter[str] = Counter()
    for wid in gone:
        b, r = base[wid], now.get(wid)
        reasons = untagged_reasons(r) if r is not None else []
        if reasons and set(reasons) <= set(fields.KEPT_REASONS):
            rows.append({**{c: b.get(c) for c in columns},
                         "codes_from_version": b["codes_from_version"],
                         "codes_kept_reasons": reasons})  # fmt: skip
            kept_by["; ".join(reasons)] += 1
            continue
        detail = "; ".join(reasons or ["tags_pending"])
        extra.append(
            change_row(version, previous, wid, "untagged", detail=detail, **old_code_values(b))
        )
    if retagged:
        state = {v["version"]: v for v in run.store.state()["versions"]}
        old_keys = codestore.text_keys(run.store.path(state[previous]["works"]), retagged)
        new_keys = read_keys(run)
        for wid in retagged:
            extra.append(
                change_row(
                    version,
                    previous,
                    wid,
                    "retagged",
                    old_value=old_keys[wid][0],
                    new_value=new_keys[wid],
                    **old_code_values(base[wid]),
                )
            )
    rows.sort(key=lambda r: r["id"])
    kept = {"works": sum(kept_by.values()), "by_reasons": dict(sorted(kept_by.items()))}
    return rows, extra, kept


def codes_by_run(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """The version's codes by the run that made them: version 1.0.0's population run, or a
    monthly run by its date (counts only)."""
    out: Counter[str] = Counter()
    for r in rows:
        m = re.match(r"^monthly-(\d{4})(\d{2})(\d{2})-", r["run_id"] or "")
        out[f"{m[1]}-{m[2]}-{m[3]}" if m else "population"] += 1
    return dict(sorted(out.items()))


def tagging_runs(run: Run) -> list[dict[str, Any]]:
    """Every monthly run of the store, up to this one, that sent works to the model: its date,
    works, slices, cost and times (from its record). Counts only."""
    out = []
    for path in sorted(run.store.root.glob("runs/*/run.json")):
        if path.parent.name > run.record["run_date"]:
            continue
        record = run.record if path == run.record_path else json.loads(path.read_text("utf-8"))
        tag = record.get("stages", {}).get("tag") or {}
        if tag.get("works"):
            out.append(
                {
                    "run_date": path.parent.name,
                    "works": tag["works"],
                    "slices": tag.get("slices"),
                    "cost": tag.get("spent"),
                    "first_utc": tag.get("first_utc"),
                    "last_utc": tag.get("last_utc"),
                }
            )
    return out


def stage_build(
    run: Run,
    codes: CodeStore,
    *,
    root: Path,
    with_gold: bool = True,
) -> dict:
    """The version's codes, the changes rows of retagged and untagged works, the pack in the
    store's release folder with its inputs file beside it, and the release check."""
    from commatlas import pack_check, population

    version, previous = run.record["version"], run.record["base_version"]
    out = run.store.releases / version
    if out.exists():
        raise MonthlyStop(f"{out} exists already: move it aside (it is kept), then run again", 2)
    keys = read_keys(run)
    stored = codes.lookup(keys)
    pending = sorted(set(keys) - set(stored))
    names = codes.names
    base = run.store.base()
    rows, extra, kept = version_codes(run, stored, base_codes(run.store, base, names), names)
    pq.write_table(
        pa.Table.from_pylist(rows, schema=codes_schema(names)), run.file("codes.parquet")
    )
    summary = population.table_summary(rows, names)
    write_json(run.file("codes_summary.json"), {"table": "codes.parquet", **summary})
    run.file("pending.txt").write_text(
        "# works of the tagging population whose tags are pending: ids only\n"
        + "".join(f"{w}\n" for w in pending),
        encoding="utf-8",
    )
    diff = pq.read_table(run.file("diff.parquet")).to_pylist()
    changes = pa.Table.from_pylist(diff + extra, schema=fields.schema("changes"))
    pq.write_table(changes, run.file("changes.parquet"))
    chosen = pq.read_table(run.file("selection.parquet")).to_pylist()
    tagged_by_kind = Counter(r["kind"] for r in chosen if r["id"] in stored)
    run.record["update"] = update_record(run, diff + extra, len(pending), tagged_by_kind)
    run.record["update"]["codes_kept"] = kept
    run.record["update"]["codes_by_run"] = codes_by_run(rows)
    run.record["update"]["runs"] = tagging_runs(run)
    run.save()
    write_json(run.file("update.json"), run.record["update"])
    harvest = harvest_sentence(run)
    inputs = pack.Inputs(
        **{
            **pack.Inputs.default(run.paths, root).__dict__,
            "works": run.file("works.parquet"),
            "tags": run.file("codes.parquet"),
            "exclusions": run.file("exclusions.csv"),
            "summary": run.file("codes_summary.json"),
            "changes": run.file("changes.parquet"),
            "pending": run.file("pending.txt"),
            "previous_version": previous,
            "harvest": harvest,
            "update": run.file("update.json"),
        }
    )
    manifest = pack.build(
        run.paths, version=version, with_gold=with_gold, root=root, inputs=inputs, out=out,
        log=run.log,
    )  # fmt: skip
    write_json(run.store.releases / f"{version}-inputs.json", inputs.to_json())
    failures, measured = pack_check.check(out, inputs)
    for f in pack_check.short(failures):
        run.log(f"  FAIL: {f}")
    if failures:
        raise MonthlyStop(f"the release check of {version} failed ({len(failures)} failures)")
    state = run.store.state()
    state["versions"].append(
        {
            "version": version,
            "works": str(run.file("works.parquet").relative_to(run.store.root)),
            "exclusions": str(run.file("exclusions.csv").relative_to(run.store.root)),
            "codes": str(run.file("codes.parquet").relative_to(run.store.root)),
            "changes": True,
            "delivered": False,
            "run": run.record["run_date"],
            "pack": str(out.relative_to(run.store.root)),
            "added_utc": _now(),
        }
    )
    run.store.save(state)
    return {
        "version": version,
        "pack": str(out),
        "files": len(manifest["files"]),
        "bytes": sum(f["bytes"] for f in manifest["files"]),
        "works": manifest["facts"]["works"]["works"],
        "tagged": manifest["facts"]["works"]["tagged"],
        "pending": len(pending),
        "changes_rows": changes.num_rows,
        "release_check": "passes",
        "measured": {k: v for k, v in measured.items() if k != "topics_present"},
    }


def next_run(store: Store) -> dict[str, str]:
    """What the next run builds (no write): the last delivered version and the next one."""
    base = store.base()
    return {"base": base["version"], "next": next_version(base["version"], not base.get("changes"))}


# -- the base is the public version ----------------------------------------------------------------


def compare_public(store: Store, manifest: bytes) -> tuple[int, str]:
    """The last delivered version against the one ``manifest`` names, the ``manifest.json`` that
    the dataset's main holds: an exit code (``PUBLIC_*``) and a sentence that says it, with
    version and pull-request numbers only. Only the version decides: a card can be changed on
    main, and then the manifest differs from the pack's in the store, which the sentence says."""
    base = store.base()
    held = base["version"]
    try:
        public = str(json.loads(manifest)["version"])
    except (ValueError, KeyError, TypeError):
        public = ""
    if not re.fullmatch(r"\d+\.\d+\.\d+", public):
        return PUBLIC_UNREAD, UNREAD_SENTENCE
    if pack.version_tuple(public) < pack.version_tuple(held):
        if base.get("pr") is None:
            return PUBLIC_OLDER, (
                f"Version {held} was delivered by hand and is not public (the dataset's main "
                f"holds {public}): publish it first."
            )
        return PUBLIC_OLDER, (
            f"Version {held} went out as pull request #{base['pr']} and is not public (the "
            f"dataset's main holds {public}): merge it, or, if it was closed without a merge, take "
            "it back (commatlas monthly withdraw)."
        )
    if pack.version_tuple(public) > pack.version_tuple(held):
        return PUBLIC_NEWER, (
            f"The dataset's main holds {public}, newer than {held}, the last version the store "
            f"holds as delivered: if {public} was taken back although it had been merged, put it "
            "back first."
        )
    own = store.path(base["pack"]) / "manifest.json" if base.get("pack") else None
    if own is None or not own.is_file():
        note = "the store holds no pack of it, so its manifest was not compared"
    elif hashlib.sha256(manifest).hexdigest() == pack.sha256_file(own):
        note = "its manifest equals the pack's"
    else:
        note = (
            "its manifest differs from the pack's in the store, as after a change of the card on "
            "main; only the version decides"
        )
    return PUBLIC_SAME, f"the public version is the store's base ({held}); {note}"


UNREAD_SENTENCE = (
    "The public version could not be read from the dataset's main (its manifest.json, signed "
    "out), so it was not compared with the store's last delivered version."
)


# -- a version whose draft was closed without a merge ---------------------------------------------


def unfinished_on(store: Store, version: str) -> list[str]:
    """The dates of the unfinished runs (no build yet) that compare with ``version``."""
    out = []
    for path in sorted(store.root.glob("runs/*/run.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        if "build" not in record.get("stages", {}) and record.get("base_version") == version:
            out.append(path.parent.name)
    return out


def missing_files(store: Store, entry: Mapping[str, Any]) -> list[str]:
    """The files the state names for a version that are not there: its works, exclusions and
    codes, and the manifest of its pack when the store holds one."""
    named = [entry["works"], entry["exclusions"], entry.get("codes") or f"codes/{codestore.SEED}"]
    if entry.get("pack"):
        named.append(f"{entry['pack']}/manifest.json")
    return [name for name in named if not store.path(name).is_file()]


def withdraw_refusal(store: Store, version: str, pr: int, reason: str) -> str:
    """Why this withdrawal is refused, or "": only the last delivered version, with its own pull
    request's number, and only when the next run can compare with the version before it."""
    if not reason.strip():
        return "a withdrawal needs a reason."
    versions = store.state()["versions"]
    delivered = [v for v in versions if v.get("delivered")]
    last = delivered[-1] if delivered else {}
    if last.get("version") != version:
        entries = [v for v in versions if v["version"] == version]
        if entries and entries[-1].get("withdrawn"):
            w = entries[-1]["withdrawn"]
            return f"{version} (pull request #{w['pr']}) is taken back already ({w['utc']})."
        return f"{version} is not the last delivered version, which is {last.get('version')}."
    if last.get("pr") is None:
        return f"{version} was delivered by hand: the state holds no pull request's number for it."
    if last["pr"] != pr:
        return f"{version} went out as pull request #{last['pr']}, not #{pr}."
    runs = unfinished_on(store, version)
    if runs:
        return (
            f"the run of {', '.join(runs)} is unfinished and compares with {version}: finish it, "
            "or move its folder out of runs/, first."
        )
    if len(delivered) < 2:
        return f"no version was delivered before {version}, so there is none to compare with."
    missing = missing_files(store, delivered[-2])
    if missing:
        return (
            f"files of {delivered[-2]['version']}, which the next run would compare with, are "
            f"missing: {', '.join(missing)}."
        )
    return ""


def withdraw(store: Store, *, version: str, pr: int, reason: str) -> dict[str, Any]:
    """Take back the last delivered version, whose draft pull request was closed without a merge:
    the state no longer holds it as delivered, and says which pull request it was, why and when.
    Every other field of its entry stays. One write, no request, and no file is moved."""
    why = withdraw_refusal(store, version, pr, reason)
    if why:
        raise MonthlyStop(why, 2)
    state = store.state()
    entry = [v for v in state["versions"] if v.get("delivered")][-1]
    entry["delivered"] = False
    entry["withdrawn"] = {"pr": pr, "reason": " ".join(reason.split()), "utc": _now()}
    store.save(state)
    return {"version": version, "pr": pr, "run": entry.get("run"), **next_run(store)}


def carry(store: Store, paths: Any, *, version: str, root: Path, log: Callable = print) -> dict:
    """A version that carries the last delivered version's data unchanged: no pull and no
    tagging. Its pack is built by the committed code from that version's inputs file, so its
    tables equal that version's files byte for byte, with the tables the code adds (the SJR
    table from 1.2.0 on); then its inputs file, a counts-only report beside it and the release
    check. The state records it, not delivered, with the same works, exclusions and codes."""
    from commatlas import pack_check

    base = store.base()
    src = base["version"]
    if pack.version_tuple(version) <= pack.version_tuple(src):
        raise MonthlyStop(f"{version} is not after the last delivered version, {src}", 2)
    out = store.releases / version
    if out.exists():
        raise MonthlyStop(f"{out} exists already: move it aside (it is kept), then run again", 2)
    inputs_file = store.releases / f"{src}-inputs.json"
    old = store.releases / src / "manifest.json"
    if not inputs_file.exists() or not old.exists():
        raise MonthlyStop(f"version {src}'s pack or its inputs file is not in {store.releases}", 2)
    src_manifest = json.loads(old.read_text(encoding="utf-8"))
    data = json.loads(inputs_file.read_text(encoding="utf-8"))
    inputs = pack.Inputs.from_json({**data, "carries": src})
    manifest = pack.build(
        paths, version=version, with_gold="gold" in src_manifest["configs"], root=root,
        inputs=inputs, out=out, log=log,
    )  # fmt: skip
    write_json(store.releases / f"{version}-inputs.json", inputs.to_json())
    failures, _ = pack_check.check(out, inputs)
    for f in pack_check.short(failures):
        log(f"  FAIL: {f}")
    if failures:
        raise MonthlyStop(f"the release check of {version} failed ({len(failures)} failures)")
    text = carried_report(manifest, src)
    (store.releases / f"{version}-report.md").write_text(text, encoding="utf-8")
    state = store.state()
    state["versions"].append(
        {
            "version": version,
            "works": base["works"],
            "exclusions": base["exclusions"],
            **({"codes": base["codes"]} if base.get("codes") else {}),
            "changes": True,
            "delivered": False,
            "run": base.get("run"),
            "carries": src,
            "pack": str(out.relative_to(store.root)),
            "added_utc": _now(),
        }
    )
    store.save(state)
    return {
        "version": version,
        "carries": src,
        "pack": str(out),
        "files": len(manifest["files"]),
        "bytes": sum(f["bytes"] for f in manifest["files"]),
        "release_check": "passes",
        "report": str(store.releases / f"{version}-report.md"),
    }


def carried_report(manifest: Mapping[str, Any], src: str) -> str:
    """The pull request's description of a version that carries another's data (counts only;
    the first line names the version)."""
    version = manifest["version"]
    lines = [
        f"CommAtlas {version}: version {src}'s data, unchanged, with what this version adds.",
        "",
        f"- **The data:** every table of version {src}, byte for byte, its changes table "
        f"(compared with {manifest.get('previous_version')}) included; no pull from OpenAlex "
        "and no tagging.",
    ]
    s = manifest["facts"].get("sjr")
    if s:
        lines.append(
            f"- **The SJR table** (new): {s['rows']:,} rows, one per row of the journals table; "
            f"{s['in_category']:,} journals in the SJR {s['edition']} Communication category, "
            f"{s['with_quartile']:,} of them with a quartile there. CC BY-NC 4.0, by SCImago's "
            "permission: non-commercial use, citing SCImago. No rank and no SJR value."
        )
    lines += [
        "- **The card and LICENSES.md** describe it; `rebuild_sjr.py` also adds the SJR value "
        "from the user's own SCImago export.",
        f"- **The pack:** {len(manifest['files'])} files, "
        f"{sum(f['bytes'] for f in manifest['files']) / 1e6:,.1f} MB; the release check passes, "
        f"and the tables equal version {src}'s by SHA-256.",
        "",
        "Counts only: no title, abstract or work id here.",
    ]
    return "\n".join(lines) + "\n"


def update_record(
    run: Run, changes: Sequence[Mapping[str, Any]], pending: int, tagged: Mapping[str, int]
) -> dict:
    """The update's counts for the card and the diff report (no id)."""
    s = run.record["stages"]
    by_kind = Counter(r["kind"] for r in changes)
    works_by = {
        k: len({r["id"] for r in changes if r["kind"] == k}) for k, _ in fields.CHANGE_KINDS
    }
    statuses = Counter(r["detail"] for r in changes if r["kind"] == "not_returned")
    tag = s.get("tag", {})
    first_run = json.loads(
        (Path(run.paths.results) / "population_v1_summary.json").read_text(encoding="utf-8")
    )
    return {
        "previous_version": run.record["base_version"],
        "run_date": run.record["run_date"],
        "window": run.record["window"],
        "pulled": harvest_when(run),
        "harvest": {k: s["harvest"].get(k) for k in ("journals", "works", "credits")}
        if "harvest" in s
        else {},
        "diff": {
            "new": works_by["new"],
            "title": works_by["title"],
            "abstract": works_by["abstract"],
            "field": works_by["field"],
            "not_returned": {
                k: statuses.get(k, 0)
                for k in ("found", "merged", "deleted", "moved", "not_checked")
            },
        },
        "rows_by_kind": dict(sorted(by_kind.items())),
        "tagging": {
            "works": sum(tagged.values()),
            "new": tagged.get("new", 0),
            "changed": tagged.get("changed", 0),
            "entered": tagged.get("entered", 0) + tagged.get("waiting", 0),
            "slices": tag.get("slices", 0),
            "cost": tag.get("spent", 0.0),
            "first_utc": tag.get("first_utc"),
            "last_utc": tag.get("last_utc"),
        },
        "pending": pending,
        "retagged": works_by["retagged"],
        "untagged": works_by["untagged"],
        "first_run": {"works": first_run["works"]},
    }


# -- the frozen tagger ----------------------------------------------------------------------------


class FrozenTagger:
    """Each slice a ``commatlas tag`` run, in this process, under the frozen set-up: every fixed
    setting from the gold run's manifest, checked against it and the freeze file
    (``--same-as``, ``--freeze``), the key read by name from the secrets file into this process
    only (``--load-secret``). The units are the run's works table; the slice's ids a file."""

    def __init__(
        self,
        paths: Any,
        run: Run,
        *,
        gold_run: Path,
        freeze: Path,
        server_json: Path,
        plan_file: Path,
        factor: float = 1.35,
        poll_every: float = 30.0,
    ):
        from commatlas import population, tagging
        from commatlas.codebook import DEFAULT_CODEBOOK, load

        self.paths, self.run_ = paths, run
        self.gold_run, self.freeze, self.server_json = gold_run, freeze, server_json
        self.factor, self.poll_every = factor, poll_every
        self.manifest = json.loads((gold_run / tagging.MANIFEST).read_text(encoding="utf-8"))
        frozen = json.loads(freeze.read_text(encoding="utf-8"))
        self.prices_file = Path(frozen["prices"]["file"])
        self.prices = tagging.load_prices(self.prices_file)
        self.price = self.prices.price(self.manifest["model"])
        fit = json.loads(plan_file.read_text(encoding="utf-8"))["warm_up_fit"]
        self.fit = (fit["intercept_tokens"], fit["tokens_a_character"])
        self.codebook = load(DEFAULT_CODEBOOK)
        self.names = list(self.manifest["variables"])
        from commatlas.cli import _population_settings

        self.settings = _population_settings(self.manifest, "sizing", factor)
        self.backend = tagging.make_backend(self.settings)  # sizing only: nothing is sent
        self.units = run.file("works.parquet")
        self._population = population

    def tags_dir(self, run_id: str) -> Path:
        return self.run_.file(f"tags/{run_id}")

    def texts(self, ids: Sequence[str]) -> list[str]:
        from commatlas import tagging

        return [t for _, t in tagging.read_units(self.units, ids)]

    def reserve(self, ids: Sequence[str]) -> tuple[float, float]:
        """The reserve a work takes in a slice's cost limit, and a slice's warm-ups, at the
        largest warm-up the selection can need."""
        from commatlas import tagging

        texts = self.texts(ids)
        longest = max(len(t) for t in texts)
        warm = tagging.warm_up_text(
            math.ceil(self.factor * longest), max(len(t.encode()) for t in texts)
        )
        bound = math.ceil((self.fit[0] + self.fit[1] * len(warm)) * self._population.PROMPT_MARGIN)
        m = int(self.manifest["max_tokens"])
        cache = self.manifest["cache"]
        per = self._population.request_cost(bound, m, self.price, cache=cache)
        warm_ups = self._population.WARM_UPS * self._population.request_cost(
            bound, m, self.price, cache=cache, batch=False
        )
        return per, warm_ups

    def plan(self, number: int, run_id: str, ids: Sequence[str]) -> dict[str, Any]:
        from commatlas import tagging

        texts = self.texts(ids)
        sizes = tagging.request_sizes(self.codebook, texts, self.backend, self.names)
        gold = set(pack.read_gold_ids(pack.Inputs.default(self.paths).gold_ids))
        row = self._population.plan_slice(
            number,
            texts,
            len(gold & set(ids)),
            sizes,
            fit=self.fit,
            factor=self.factor,
            max_tokens=int(self.manifest["max_tokens"]),
            price=self.price,
            cache=self.manifest["cache"],
        )
        row["run_id"] = run_id
        return row

    def argv(self, row: Mapping[str, Any]) -> list[str]:
        m = self.manifest
        cmd = ["tag", "--run-id", row["run_id"], "--model", m["model"]]
        cmd += ["--model-license", m["model_license"], "--base-url", m["base_url"]]
        cmd += ["--api-key-env", m["api_key_env"], "--backend", m["backend"], "--batches"]
        cmd += ["--recipe", m["recipe"], "--cache", m["cache"]]
        cmd += ["--thinking", json.dumps(m["thinking"]), "--effort", m["effort"]]
        cmd += ["--max-tokens", str(m["max_tokens"])]
        if m["temperature"] is None:
            cmd.append("--no-temperature")
        cmd += ["--api-version", m["api_version"], "--attempts", str(m["attempts"])]
        cmd += ["--part-size", str(m["part_size"]), "--answer-reserve", str(m["answer_reserve"])]
        cmd += ["--prices", str(self.prices_file), "--poll-every", f"{self.poll_every:g}"]
        cmd += ["--server-json", str(self.server_json)]
        cmd += ["--units", str(self.units), "--ids", row["ids_file"]]
        cmd += ["--run-dir", str(self.tags_dir(row["run_id"]))]
        cmd += ["--same-as", str(self.gold_run), "--freeze", str(self.freeze)]
        cmd += ["--warm-up-factor", f"{self.factor:g}"]
        cmd += ["--cost-limit", f"{row['cost_limit']:.2f}", "--call-limit", str(row["call_limit"])]
        return [*cmd, "--load-secret"]

    def run(self, row: Mapping[str, Any]) -> int:
        from commatlas.cli import build_parser

        args = build_parser().parse_args(self.argv(row))
        return int(args.func(args, self.paths))

    def record(self, run_id: str) -> dict[str, Any] | None:
        folder = self.tags_dir(run_id)
        if not (folder / "manifest.json").exists():
            return None
        return self._population.slice_record(folder, self.prices)

    def rows(self, number: int, run_id: str) -> list[dict[str, Any]]:
        folder = self.tags_dir(run_id)
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        return self._population.table_rows(folder, number, self.names, manifest)


# -- the run --------------------------------------------------------------------------------------


def run_stages(
    run: Run,
    *,
    journals: Sequence[Journal],
    codes: CodeStore,
    client: Callable[[str], Any],
    method_b: Callable[[], Any],
    known: Iterable[str],
    tagger: Callable[[], Any] | None,
    root: Path,
    tag_cap: float,
    max_estimate: float = MAX_ESTIMATE,
    lookup_limit: int = LOOKUP_LIMIT,
    with_gold: bool = True,
    until: str | None = None,
    plan_only: bool = False,
) -> dict[str, Any]:
    """Every stage not yet done, in order, up to ``until``; each records its counts in
    ``run.json``. ``client(purpose)`` makes an OpenAlex client; ``tagger()`` the tagger (None:
    nothing is tagged, every selected work waits). With ``plan_only``, the tagging's plan and
    its projection are written (``plan.json``) and the run stops before any model call; the
    same command without it goes on from that plan. Each start records the commit it runs from,
    and refuses to run when the tracked code differs from it (``pack.source_commit``)."""
    try:
        commit = pack.source_commit()
    except pack.PackError as exc:
        raise MonthlyStop(str(exc), 2) from exc
    commits = run.record.setdefault("commits", [])
    if not commits or commits[-1] != commit:
        commits.append(commit)
        run.save()
    known = list(known)
    checker = None

    def lang() -> Any:
        nonlocal checker
        if checker is None:
            checker = method_b()
        return checker

    steps: dict[str, Callable[[], dict]] = {
        "estimate": lambda: stage_estimate(run, client("estimate"), journals, max_estimate),
        "harvest": lambda: stage_harvest(run, client("harvest"), journals),
        "check": lambda: stage_check(run, journals),
        "normalize": lambda: stage_normalize(run, journals, lang(), known),
        "returned": lambda: stage_returned(
            run, client("lookup"), journals, lang(), known, lookup_limit
        ),
        "merge": lambda: stage_merge(run),
        "diff": lambda: stage_diff(run),
        "select": lambda: stage_select(run, codes),
        "tag": lambda: (
            stage_tag(run, codes, tagger() if tagger else None, tag_cap)
            if tagger
            else stage_tag(run, codes, None, 0.0)
        ),
        "build": lambda: stage_build(run, codes, root=root, with_gold=with_gold),
    }
    for stage in STAGES:
        if run.done(stage):
            continue
        if stage == "tag" and plan_only:
            selection = read_ids(run.file("selection.txt"))
            if selection and tagger:
                plan = tag_plan(run, tagger(), tag_cap, selection)
                run.record["tag_plan"] = {
                    "works": plan["population_works"],
                    "slices": len(plan["slices"]),
                    "slice_size": plan["slice_size"],
                    "cap": plan["cap"],
                    **plan["projection"],
                }
                run.save()
                run.log(f"tag plan: {json.dumps(run.record['tag_plan'], default=str)}")
            break
        run.log(f"{stage} ...")
        counts = steps[stage]()
        run.mark(stage, counts)
        run.log(f"{stage}: {json.dumps(counts, default=str)}")
        if stage == until:
            break
    return run.record


def rekey(store: Store, codes: CodeStore, *, dry_run: bool = False) -> dict[str, Any]:
    """The codes store re-keyed by the normalized text key (``codestore.rekey``): each part read
    with the works table its codes were made from (the seed with the first version's, a
    monthly run's part with that run's), the old folder kept beside as ``codes-plain``. The
    state then records the rule, the time and the counts. Refused when the store is re-keyed."""
    state = store.state()
    if state.get("key_rule", codestore.PLAIN_RULE) == codestore.KEY_RULE:
        raise MonthlyStop(f"the codes store is keyed by the {codestore.KEY_RULE} key already", 2)
    first = store.path(state["versions"][0]["works"])

    def source(part: Path) -> Path:
        day = codestore.part_run_date(part)
        if part.name == codestore.SEED:
            return first
        if day is None:
            raise MonthlyStop(f"{part.name}: no works table is known for this part", 2)
        return store.run_dir(date.fromisoformat(day)) / "works.parquet"

    try:
        counts = codestore.rekey(
            codes, source, aside=store.root / f"{codes.folder.name}-plain", dry_run=dry_run
        )
    except codestore.StoreError as exc:
        raise MonthlyStop(str(exc), 2) from exc
    if not dry_run:
        state["key_rule"] = codestore.KEY_RULE
        state["rekeyed"] = {
            "utc": _now(),
            "from": codestore.PLAIN_RULE,
            "to": codestore.KEY_RULE,
            "kept_aside": f"{codes.folder.name}-plain",
            **{k: v for k, v in counts.items() if k != "by_part"},
        }
        store.save(state)
    return counts


def report(record: Mapping[str, Any]) -> str:
    """The diff report, for the pull request's description: counts only, no id, no text."""
    s = record["stages"]
    u = record.get("update") or {}
    lines = [
        f"CommAtlas {record['version']}: the monthly update of {record['run_date']}, compared "
        f"with version {record['base_version']}.",
        "",
        f"- **The window:** works published from {record['window']['from']} to "
        f"{record['window']['to']}, pulled again from OpenAlex.",
    ]
    if record.get("commits"):
        lines.append(
            "- **The code:** commit "
            + ", then ".join(c[:12] for c in record["commits"])
            + " (no change to the tracked code against it)."
        )
    if "estimate" in s:
        e = s["estimate"]
        lines.append(
            f"- **The estimate:** {e['works']:,} works, {e['pages']:,} pages, {e['credits']:,} "
            f"credits (${e['cost_usd']:.4f}), under the ${e['ceiling_usd']:.2f} ceiling."
        )
    if "harvest" in s:
        h = s["harvest"]
        lines.append(
            f"- **The harvest:** {h['journals']} journals ({h.get('harvested', 0)} harvested, "
            f"{h.get('complete_before', 0)} complete before), {h.get('works', 0):,} works, "
            f"{h.get('credits', 0):,} credits; the check passed for every journal."
        )
    if "normalize" in s:
        n = s["normalize"]
        lines.append(
            f"- **Normalized:** {n['works']:,} works; {n['new_exclusions']} new exclusions by "
            f"the JMLE rule; the language check changed {n.get('language_changed', 0)} works' "
            "language for the population."
        )
    if "returned" in s:
        r = s["returned"]
        parts = ", ".join(
            f"{r.get(k, 0)} {k}" for k in ("found", "merged", "deleted", "moved", "not_checked")
        )
        lines.append(
            f"- **Not returned:** {r['not_returned']} works of version {record['base_version']} "
            f"dated in the window; {r['lookups']} free lookups: {parts}. They stay, flagged."
        )
    if "diff" in s:
        d = s["diff"]
        k = d["works_by_kind"]
        lines.append(
            f"- **The diff:** {k['new']:,} new works; {k['title']:,} titles and "
            f"{k['abstract']:,} abstracts changed; {k['field']:,} with a changed population "
            f"field; {k['not_returned']:,} not returned."
        )
        lines.append(f"  - by detail: {d['by_detail']}")
        lines.append(f"  - different words, by words changed: {d['different_words_by_size']}")
        lines.append(
            f"  - `updated_date` moved for {d['updated_date']:,} works "
            f"({d['updated_date_only']:,} with no other change); not a change, so no row."
        )
    if "select" in s:
        c = s["select"]
        lines.append(
            f"- **The selection:** {c['population']:,} works in the tagging population, "
            f"{c['with_codes']:,} with codes for their text; {c['selected']:,} to tag "
            f"({c['selected_by_kind']})."
        )
    if record.get("tag_plan"):
        p = record["tag_plan"]
        projected = (
            f"${p['projected']:.2f} at the earlier runs' ${p['mean_cost_per_work']:.6f} a work"
            if p.get("projected") is not None
            else "no earlier run to project from"
        )
        lines.append(
            f"- **The plan, before any call:** {p['works']:,} works in {p['slices']} slices; "
            f"projected {projected}; worst case ${p['worst_case']:.2f} (every slice's cost "
            f"limit); the cap ${p['cap']:.2f}."
        )
    if "tag" in s:
        t = s["tag"]
        lines.append(
            f"- **The tagging:** {t['works']:,} works in {t['slices']} slices, ${t['spent']:.4f} "
            f"of the ${record['tag_cap']:.2f} cap; {t['pending']:,} wait"
            + (f" ({t['stopped']})" if t.get("stopped") else "")
            + "."
        )
    if "build" in s:
        b = s["build"]
        lines.append(
            f"- **The pack:** {b['files']} files, {b['bytes'] / 1e6:,.1f} MB; {b['works']:,} "
            f"works, {b['tagged']:,} tagged, {b['pending']:,} pending; {b['changes_rows']:,} "
            f"changes rows; the release check passes."
        )
    if u:
        lines.append(
            f"- **Retagged:** {u['retagged']:,} works (old codes in the changes table); "
            f"**untagged:** {u['untagged']:,}."
        )
        if "codes_kept" in u:
            k = u["codes_kept"]
            lines.append(
                f"- **Codes kept:** {k['works']:,} works left the tagging population only "
                f"because their abstract is gone or no longer English, and keep their codes "
                f"({k['by_reasons']})."
            )
        if u.get("codes_by_run"):
            lines.append(f"- **The codes, by the run that made them:** {u['codes_by_run']}.")
    lines += [
        "",
        "Counts only: no title, abstract or work id here. The checks before this pull request: "
        "the harvest check, the release check, the Hub's validator, the history check.",
    ]
    return "\n".join(lines) + "\n"
