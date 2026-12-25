"""The reporting study: which works are read, in what order, and which texts count.

The study (``docs/reporting-study.md``) asks what communication articles report about coder
reliability, data, code and preregistration, from the full texts of open-license works. This
module holds what is fixed before any text is downloaded:

- **the frame** (``frame``): the works of a public version that are tagged, empirical, current,
  in English and under an open license on their primary location. It is the population of
  every estimate: open-license, English-language empirical works in CommAtlas, not the field;
- **the cells**: three groups (content analyses, computational works, other empirical works) by
  five periods, each with its sample size (``SAMPLE``);
- **the list pass** (``content_list``): which works have a parsed text (TEI XML) at OpenAlex,
  and their license, read again in the same calls (100 ids a call, 1 credit each);
- **the draw** (``draw``): in each cell, the works that have a text get a random order. A work's
  place is the SHA-256 of the seed and its id, so anyone can compute the order again. The
  cell's sample is its first eligible works; an ineligible one is replaced by the next in the
  order, and nothing moves to another cell. The pilot's works come from the ends of the orders;
- **the download list** (``download_order``): the cells put together by (rank - 0.5) / the cell's
  sample, so any first part of the list is itself a stratified sample with the same shares;
- **eligibility** (``eligibility``): the rules a downloaded text must pass.

Everything written to a tracked file is an id, a count, a group, a period or a rank: never a
title or a text.
"""

from __future__ import annotations

import csv
import difflib
import hashlib
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from commatlas import language
from commatlas.drift import normalized
from commatlas.fulltext import OPEN_LICENSES

#: The public version that the frame is counted in.
FRAME_VERSION = "1.2.0"
#: The seed of every order.
SEED = 20261225
CONTENT_ANALYSIS, COMPUTATIONAL, OTHER = "content_analysis", "computational", "other"
GROUPS = (CONTENT_ANALYSIS, COMPUTATIONAL, OTHER)
PERIODS = ("2000-2014", "2015-2019", "2020-2022", "2023-2024", "2025-2026")
#: The sample of each cell, by group, in the order of ``PERIODS``: 1,000 works.
SAMPLE: dict[str, tuple[int, ...]] = {
    CONTENT_ANALYSIS: (100, 100, 100, 100, 100),
    COMPUTATIONAL: (20, 40, 40, 50, 50),
    OTHER: (60, 60, 60, 60, 60),
}
#: The pilot's works by group. They come from these periods in turn, the newest first.
PILOT: dict[str, int] = {CONTENT_ANALYSIS: 10, COMPUTATIONAL: 5, OTHER: 5}
PILOT_PERIODS = ("2025-2026", "2023-2024", "2020-2022", "2015-2019")
#: The study stops for a decision when fewer of the frame's works have a text.
MIN_TEXT_SHARE = 0.80
#: The study stops for a decision when more of the texts are not eligible.
#: It is counted without the texts in another language, which have a limit of their own.
MAX_INELIGIBLE_SHARE = 0.15
MAX_OTHER_LANGUAGE_SHARE = 0.25
#: ... judged once this many of the study's texts were tried: a few early ones say little.
MIN_TRIED = 40
#: The pilot stops for a decision when a variable differs on more of its 20 works than this.
MAX_PILOT_DIFFERENCES = 5

FRAME_COLUMNS = (
    "id",
    "title",
    "publication_year",
    "source_id",
    "language",
    "primary_license",
    "record_status",
    "tagged",
    "empirical",
    "primary_method",
    "method_manual_content_analysis",
)
ORDER_COLUMNS = ("id", "group", "period", "rank", "position", "use")
#: ``use`` in the orders file: the cell's first works, the rest of its order, and the pilot's.
IN_SAMPLE, RESERVE, IN_PILOT = "sample", "reserve", "pilot"
IDS_PER_CALL = 100


class ReportingError(RuntimeError):
    """The study's inputs are not as fixed, or a step is asked for out of its order."""


@dataclass(frozen=True)
class Work:
    """A work of the frame. The title stays in memory: it is only compared with the text's."""

    id: str
    group: str
    period: str
    year: int
    source_id: str
    title: str

    @property
    def cell(self) -> tuple[str, str]:
        return self.group, self.period


def period_of(year: int) -> str | None:
    for name in PERIODS:
        lo, hi = name.split("-")
        if int(lo) <= year <= int(hi):
            return name
    return None


def group_of(manual_content_analysis: Any, primary_method: str | None) -> str:
    """A content analysis when its flag is set; else a computational work when that is its main
    method; else another empirical work."""
    if manual_content_analysis == 1:
        return CONTENT_ANALYSIS
    return COMPUTATIONAL if primary_method == "computational" else OTHER


def in_frame(row: Mapping[str, Any]) -> bool:
    return (
        row["tagged"] == 1
        and row["empirical"] == "empirical"
        and row["primary_license"] in OPEN_LICENSES
        and row["record_status"] == "current"
        and row["language"] == "en"
    )


def frame(works_table: Path) -> list[Work]:
    """The frame's works from a public version's works table, sorted by id (no request)."""
    out = []
    table = pq.read_table(works_table, columns=list(FRAME_COLUMNS))
    for batch in table.to_batches(max_chunksize=50_000):
        for r in batch.to_pylist():
            if not in_frame(r):
                continue
            period = period_of(r["publication_year"])
            if period is None:
                raise ReportingError(f"{r['id']} is outside the periods")
            group = group_of(r["method_manual_content_analysis"], r["primary_method"])
            out.append(
                Work(
                    r["id"],
                    group,
                    period,
                    r["publication_year"],
                    r["source_id"] or "",
                    r["title"] or "",
                )
            )
    out.sort(key=lambda w: (len(w.id), w.id))
    return out


def cells() -> list[tuple[str, str]]:
    return [(g, p) for g in GROUPS for p in PERIODS]


def cell_sample(group: str, period: str) -> int:
    return SAMPLE[group][PERIODS.index(period)]


def cell_table(works: Iterable[Work]) -> dict[str, dict[str, int]]:
    counts = Counter(w.cell for w in works)
    return {g: {p: counts[(g, p)] for p in PERIODS} for g in GROUPS}


# -- the list pass --------------------------------------------------------------------------------

LIST_COLUMNS = ("id", "has_xml", "license", "read_utc")
LIST_SELECT = "id,has_content,primary_location"


def list_url(ids: Sequence[str]) -> str:
    from commatlas.config import API_BASE

    joined = "|".join(ids)
    return f"{API_BASE}/works?filter=ids.openalex:{joined}&select={LIST_SELECT}&per_page=100"


def masked_list_url(n: int) -> str:
    """What the usage log shows: the call without its ids."""
    return list_url([f"{n}-ids-masked"])


def content_list(
    client: Any, ids: Sequence[str], out: Path, *, echo: Any = lambda line: None
) -> dict[str, dict[str, str]]:
    """For every id, whether OpenAlex has its parsed text, and its primary location's license.

    Each call's rows are added to ``out`` (a local file) before the next call, so a pass that
    stops goes on where it ended. An id that the answer does not hold is written with a blank
    ``has_xml``."""
    done = read_content_list(out)
    todo = [i for i in ids if i not in done]
    for start in range(0, len(todo), IDS_PER_CALL):
        part = todo[start : start + IDS_PER_CALL]
        payload, record = client.get_json(
            list_url(part), purpose="reporting list", log_url=masked_list_url(len(part))
        )
        found = {}
        for r in payload.get("results", []):
            wid = str(r.get("id", "")).rsplit("/", 1)[-1]
            has = (r.get("has_content") or {}).get("grobid_xml")
            found[wid] = {
                "id": wid,
                "has_xml": "1" if has is True else "0",
                "license": (r.get("primary_location") or {}).get("license") or "",
                "read_utc": record.ts_utc[:19] + "Z",
            }
        blank = {"has_xml": "", "license": "", "read_utc": record.ts_utc[:19] + "Z"}
        rows = [found.get(i, {"id": i, **blank}) for i in part]
        new = not out.exists()
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=LIST_COLUMNS, lineterminator="\n")
            if new:
                writer.writeheader()
            writer.writerows(rows)
        done.update({r["id"]: r for r in rows})
        if (start // IDS_PER_CALL + 1) % 50 == 0:
            echo(f"  {start + len(part):,} of {len(todo):,} works listed")
    return done


def read_content_list(path: Path) -> dict[str, dict[str, str]]:
    if not path.is_file():
        return {}
    with path.open(newline="", encoding="utf-8") as handle:
        return {r["id"]: r for r in csv.DictReader(handle)}


# -- the draw --------------------------------------------------------------------------------------


def place(work_id: str, seed: int = SEED) -> str:
    """A work's place in its cell's order: the SHA-256 of ``SEED:ID``, in hexadecimal."""
    return hashlib.sha256(f"{seed}:{work_id}".encode()).hexdigest()


def pilot_cells() -> Counter[tuple[str, str]]:
    """How many pilot works each cell gives: a group's works go to the periods in turn."""
    out: Counter[tuple[str, str]] = Counter()
    for group, n in PILOT.items():
        for k in range(n):
            out[(group, PILOT_PERIODS[k % len(PILOT_PERIODS)])] += 1
    return out


def position(rank: int, sample: int) -> float:
    return (rank - 0.5) / sample


@dataclass(frozen=True)
class Draw:
    rows: list[dict[str, Any]]
    counts: dict[str, Any]


def draw(works: Sequence[Work], listed: Mapping[str, Mapping[str, str]], seed: int = SEED) -> Draw:
    """Every cell's order, and the counts behind it. A work is ordered when OpenAlex has its
    text and its license, read again, is still open."""
    missing = [w.id for w in works if w.id not in listed]
    if missing:
        raise ReportingError(f"{len(missing)} works of the frame were not listed: finish the pass")
    by_cell: dict[tuple[str, str], list[Work]] = defaultdict(list)
    why: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    for w in works:
        row = listed[w.id]
        if row["has_xml"] == "":
            why[w.cell]["not_returned"] += 1
        elif row["has_xml"] != "1":
            why[w.cell]["no_text"] += 1
        elif row["license"] not in OPEN_LICENSES:
            why[w.cell]["license_not_open_now"] += 1
        else:
            by_cell[w.cell].append(w)
    pilots = pilot_cells()
    rows: list[dict[str, Any]] = []
    table: list[dict[str, Any]] = []
    for group, period in cells():
        cell = (group, period)
        ordered = sorted(by_cell[cell], key=lambda w: place(w.id, seed))
        n = cell_sample(group, period)
        last_free = len(ordered) - pilots[cell]
        for rank, w in enumerate(ordered, start=1):
            use = IN_PILOT if rank > last_free else IN_SAMPLE if rank <= n else RESERVE
            rows.append(
                {
                    "id": w.id,
                    "group": group,
                    "period": period,
                    "rank": rank,
                    "position": f"{position(rank, n):.6f}",
                    "use": use,
                }
            )
        in_cell = sum(1 for w in works if w.cell == cell)
        table.append(
            {
                "group": group,
                "period": period,
                "frame": in_cell,
                "no_text": why[cell]["no_text"],
                "license_not_open_now": why[cell]["license_not_open_now"],
                "not_returned": why[cell]["not_returned"],
                "ordered": len(ordered),
                "sample": n,
                "pilot": pilots[cell],
            }
        )
    with_text = sum(1 for w in works if listed[w.id]["has_xml"] == "1")
    counts = {
        "frame": len(works),
        "journals": len({w.source_id for w in works}),
        "with_text": with_text,
        "with_text_share": round(with_text / len(works), 4) if works else 0.0,
        "ordered": len(rows),
        "sample": sum(sum(v) for v in SAMPLE.values()),
        "pilot": sum(PILOT.values()),
        "cells": table,
    }
    return Draw(rows, counts)


def write_orders(path: Path, rows: Sequence[Mapping[str, Any]]) -> str:
    """Write the orders file and return its SHA-256."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=ORDER_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_orders(path: Path) -> list[dict[str, Any]]:
    with Path(path).open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows or tuple(rows[0]) != ORDER_COLUMNS:
        raise ReportingError(f"{path} is not the study's orders file")
    return [{**r, "rank": int(r["rank"]), "position": float(r["position"])} for r in rows]


def download_order(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The study's works (without the pilot's) in the order of the download list."""
    chosen = [dict(r) for r in rows if r["use"] != IN_PILOT]
    chosen.sort(key=lambda r: (r["position"], GROUPS.index(r["group"]), PERIODS.index(r["period"])))
    return chosen


def pilot_order(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The pilot's works, from the end of each cell's order."""
    chosen = [dict(r) for r in rows if r["use"] == IN_PILOT]
    chosen.sort(
        key=lambda r: (GROUPS.index(r["group"]), PERIODS.index(r["period"]), -int(r["rank"]))
    )
    return chosen


def next_pilot(
    rows: Sequence[Mapping[str, Any]], cell: tuple[str, str], tried: set[str]
) -> dict[str, Any] | None:
    """The work that takes the place of an ineligible pilot work: the one with the highest rank
    in its cell that was not tried yet, and is not in the cell's sample."""
    for r in sorted(rows, key=lambda r: -int(r["rank"])):
        if (r["group"], r["period"]) == cell and r["id"] not in tried and r["use"] != IN_SAMPLE:
            return dict(r)
    return None


# -- who is eligible -------------------------------------------------------------------------------

MIN_WORDS = 1500
MIN_TITLE_SIMILARITY = 0.85
#: A title found inside the other one counts from this many words (a subtitle left out).
MIN_TITLE_WORDS = 4
#: When the title does not decide (the parser often leaves it out), the text is the work's if this
#: share of the abstract's five-word sequences stands in it. On the first eleven texts a work's
#: own abstract had 0.47 to 1.00 and any other work's at most 0.01.
MIN_ABSTRACT_SHARE = 0.30
ABSTRACT_SEQUENCE = 5
MIN_ABSTRACT_SEQUENCES = 20
BY_TITLE, BY_ABSTRACT = "title", "abstract"
NO_TITLE, TITLE_DIFFERS, NO_BODY = "no_title", "title_differs", "no_body"
NOT_ENGLISH, TOO_SHORT, NC_OR_ND = "not_english", "too_short", "nc_or_nd_statement"
UNREADABLE = "unreadable_xml"
REASONS = (UNREADABLE, NO_TITLE, NO_BODY, NOT_ENGLISH, TITLE_DIFFERS, TOO_SHORT, NC_OR_ND)

#: The terms of a NonCommercial or NoDerivatives license, as articles write them.
_NC_ND = re.compile(
    r"non[\s-]?commercial|no[\s-]?deriv(?:ative|s)|\bcc[\s-]?by[\s-]nc|\bcc[\s-]?by[\s-]nd|"
    r"licenses/by-n[cd]",
    re.IGNORECASE,
)
#: What makes a sentence a license statement about the article itself.
_ITSELF = re.compile(
    r"open[\s-]access article|"
    r"(?:this|the) (?:article|work|paper|publication|manuscript|chapter|journal)\b"
    r"[^.]{0,120}(?:licen[cs]ed?|distributed|published|available|permits?|creative commons)|"
    r"articles? (?:is|are) (?:distributed|licen[cs]ed|published)|"
    r"(?:distributed|licen[cs]ed|published|made available) under (?:the terms of )?"
    r"(?:the |a )?(?:creative commons|cc)",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.!?;])\s+(?=[A-Z(])")


def title_matches(title: str, text_title: str, opening: str) -> bool:
    """Whether the text is the work's: its title is similar enough, one title holds the other
    (a subtitle left out), or the work's title stands in the text's opening."""
    a, b = normalized(title) or "", normalized(text_title) or ""
    if not a:
        return False
    if b:
        if difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= MIN_TITLE_SIMILARITY:
            return True
        short, long = sorted((a, b), key=len)
        if len(short.split()) >= MIN_TITLE_WORDS and f" {short} " in f" {long} ":
            return True
    if len(a.split()) < MIN_TITLE_WORDS:
        return False
    return f" {a} " in f" {normalized(opening) or ''} "


def _sequences(text: str) -> set[tuple[str, ...]]:
    words = (normalized(text) or "").split()
    n = ABSTRACT_SEQUENCE
    return {tuple(words[i : i + n]) for i in range(len(words) - n + 1)}


def abstract_matches(abstract: str, text: str) -> bool:
    """Whether enough of the work's published abstract stands in the text, word for word."""
    own = _sequences(abstract)
    if len(own) < MIN_ABSTRACT_SEQUENCES:
        return False
    return len(own & _sequences(text)) / len(own) >= MIN_ABSTRACT_SHARE


def read_abstracts(table: Path, ids: Iterable[str]) -> dict[str, str]:
    """The published abstracts of these works, from the version's abstracts table. They stay in
    memory: they are only compared with the texts."""
    wanted = set(ids)
    out = {}
    for batch in pq.read_table(table, columns=["id", "abstract"]).to_batches():
        for r in batch.to_pylist():
            if r["id"] in wanted and r["abstract"]:
                out[r["id"]] = r["abstract"]
    return out


def nc_or_nd(statements: Iterable[str]) -> bool:
    """Whether a sentence says that the article itself is under a NonCommercial or
    NoDerivatives license. A sentence that only names such a license (an image's, a data
    set's, or as a topic) does not count."""
    for text in statements:
        sentences = _SENTENCE.split(text)
        for n, sentence in enumerate(sentences):
            if _NC_ND.search(sentence):
                around = " ".join(sentences[max(0, n - 1) : n + 1])
                if _ITSELF.search(around):
                    return True
    return False


@dataclass(frozen=True)
class Verdict:
    """The check of one text: eligible or the first reason why not, with counts only."""

    reason: str
    words: int
    english: str
    blocks: str
    matched_by: str = ""

    @property
    def eligible(self) -> bool:
        return not self.reason


def eligibility(title: str, abstract: str, document: Any, method_b: Any) -> Verdict:
    """The rules, in order: the work has a title, there is a body, the body is English by both
    methods of the language check, the text is the work's (by its title, or else by its abstract),
    the body has at least ``MIN_WORDS`` words, and no statement says that the article is
    NonCommercial or NoDerivatives. The first rule that fails is the reason; the language
    comes before the title, because an article in
    another language often carries its English title further in.

    The language check calls an abstract mixed when one block of 40 words is in another
    language. An English article may quote other languages at length, so here both methods must
    find the whole body English, and the blocks' verdict is only recorded."""
    body = document.body_text()
    words = len(language.words(body))
    if not (title or "").strip():
        return Verdict(NO_TITLE, words, "", "")
    if not words:
        return Verdict(NO_BODY, 0, "", "")
    result = language.check(body, method_b)
    both = result.a == result.b == language.ENGLISH
    english = language.ENGLISH if both else language.NOT_ENGLISH
    if not both:
        return Verdict(NOT_ENGLISH, words, english, result.status)
    if title_matches(title, document.title, document.opening()):
        by = BY_TITLE
    elif abstract_matches(abstract, "\n".join([*document.abstract, body, *document.notes])):
        by = BY_ABSTRACT
    else:
        return Verdict(TITLE_DIFFERS, words, english, result.status)
    if words < MIN_WORDS:
        return Verdict(TOO_SHORT, words, english, result.status, by)
    if nc_or_nd(document.statements()):
        return Verdict(NC_OR_ND, words, english, result.status, by)
    return Verdict("", words, english, result.status, by)
