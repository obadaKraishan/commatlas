"""The language check: is a work's abstract in English?

OpenAlex declares a language for every work, and it is sometimes wrong. The tagging scope and
the gold set are works in English, so the check reads each abstract with two methods that
must agree.

- **Method A**, written here: the share of the abstract's words that are common English
  function words (``ENGLISH_WORDS``). It is simple, deterministic, and anyone can read it.
  The list leaves out short English words that are also frequent words of other languages of
  the corpus ("a", "in", "is", "to", "on", "at", "for", "as", "an", "was", "so", "will" …).
- **Method B**: py3langid, a naive Bayes language identifier with a fixed model, pinned as
  the optional extra ``language`` (``uv sync --extra language``); the package itself never
  needs it. Its verdict comes from the probability it gives English.

**The verdicts.** ``check`` gives one status per abstract:
- ``english`` or ``not_english``: both methods say so, the abstract has at least
  ``MIN_WORDS`` words, and it does not carry two languages.
- ``unsure_short``: fewer than ``MIN_WORDS`` words.
- ``unsure_mixed``: the abstract carries two languages. It is cut into blocks of
  ``BLOCK_WORDS`` words, and both methods find one block English and another not English.
- ``unsure_disagree``: anything else: the methods disagree, or one of them has no verdict.

**What a verdict changes** (``tag_language``). The population for tagging and for the gold set
uses the detected language where the check is sure, and the declared language otherwise: a
declared-English work found ``not_english`` leaves it, and a work declared in another
language, or in none, found ``english`` joins it. No work leaves the dataset for its language.
Only the works whose language changes across the English line are listed, in
``data/language_changes.csv``, and ``normalize`` reads that file into the ``tag_language``
column.

**Words.** A word is a run of letters (with inner apostrophes), or a single Chinese or
Japanese character, since those scripts do not separate words with spaces.

**The thresholds** were fixed on 2026-11-19, before the batch ran, on invented sentences (the
tests) and on the hand-checked language sample; they are never tuned on the batch's results.
"""

from __future__ import annotations

import csv
import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: The method's version, recorded with every result. A change to a threshold or to the word
#: list is a new version, and the batch is run again.
METHOD_VERSION = "1"
MIN_WORDS = 20
#: Method A: English at or above this share of function words, not English at or below the
#: second; between them, no verdict.
A_ENGLISH = 0.15
A_NOT_ENGLISH = 0.05
#: Method B: English when py3langid gives English at least this probability, not English when
#: it gives it at most the second; between them, no verdict.
B_ENGLISH = 0.90
B_NOT_ENGLISH = 0.10
#: The blocks for mixed abstracts: consecutive words, a short last block joining the one before.
BLOCK_WORDS = 40
MIN_BLOCK_WORDS = 20
LIBRARY = "py3langid"
LIBRARY_VERSION = "0.4.0"

ENGLISH, NOT_ENGLISH = "english", "not_english"
SHORT, MIXED, DISAGREE = "unsure_short", "unsure_mixed", "unsure_disagree"
STATUSES = (ENGLISH, NOT_ENGLISH, SHORT, MIXED, DISAGREE)
EN = "en"

ENGLISH_WORDS = frozenset(  # a word list is easier to read than a list literal
    """
    the of and that with by this are be from or which we it these their its were has have
    been not between how our they than more can such but both those who whose whom what when
    where while through into about among across within without after before during there here
    would could should may might must does did being each other only most some any many much
    very them his she you your us upon toward towards against because however therefore thus
    whether if although though whereas further then one all well
    """.split()  # noqa: SIM905
)

_CJK = "぀-ヿ㐀-䶿一-鿿豈-﫿"
_APOSTROPHES = "'\u2019"
WORD_RE = re.compile(rf"[{_CJK}]|[^\W\d_{_CJK}]+(?:[{_APOSTROPHES}][^\W\d_{_CJK}]+)*")


class LanguageError(RuntimeError):
    """Method B is not installed, or an input cannot be used."""


def words(text: str | None) -> list[str]:
    """The words of a text, lower-cased (see the module docstring)."""
    return [w.lower() for w in WORD_RE.findall(text or "")]


def english_share(tokens: Sequence[str]) -> float:
    """Method A's measure: the share of the words that are in ``ENGLISH_WORDS``."""
    if not tokens:
        return 0.0
    return sum(t.replace("\u2019", "'") in ENGLISH_WORDS for t in tokens) / len(tokens)


def verdict(value: float, english: float, not_english: float) -> str:
    """ "english", "not_english" or "" (no verdict) for a share or a probability."""
    if value >= english:
        return ENGLISH
    if value <= not_english:
        return NOT_ENGLISH
    return ""


class MethodB:
    """py3langid with normalized probabilities. Raises ``LanguageError`` when it is missing."""

    def __init__(self) -> None:
        try:
            from py3langid.langid import MODEL_FILE, LanguageIdentifier
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise LanguageError(
                "the language check needs py3langid, the optional extra: "
                "uv sync --extra language (or pip install 'commatlas[language]')"
            ) from exc
        self._identifier = LanguageIdentifier.from_model_file(MODEL_FILE, norm_probs=True)

    def __call__(self, text: str) -> tuple[str, float]:
        """The most likely language and the probability of English."""
        ranked = self._identifier.rank(text)
        english = next((float(p) for lang, p in ranked if lang == EN), 0.0)
        return str(ranked[0][0]), english


@dataclass(frozen=True)
class Result:
    """The check of one abstract. ``detected`` is the language the check settles on, or ""."""

    status: str
    words: int
    english_share: float
    a: str
    b_language: str
    b_english: float
    b: str
    blocks: int
    detected: str


def blocks(tokens: Sequence[str]) -> list[list[str]]:
    """Consecutive blocks of ``BLOCK_WORDS`` words; a last block of fewer than
    ``MIN_BLOCK_WORDS`` words joins the one before."""
    out = [list(tokens[i : i + BLOCK_WORDS]) for i in range(0, len(tokens), BLOCK_WORDS)]
    if len(out) > 1 and len(out[-1]) < MIN_BLOCK_WORDS:
        out[-2].extend(out.pop())
    return out


def check(text: str | None, method_b: Any) -> Result:
    """Check one abstract (see the module docstring)."""
    tokens = words(text)
    share = english_share(tokens)
    a = verdict(share, A_ENGLISH, A_NOT_ENGLISH)
    b_language, b_english = method_b(text or "") if tokens else ("", 0.0)
    b = verdict(b_english, B_ENGLISH, B_NOT_ENGLISH)
    parts = blocks(tokens)

    def result(status: str, detected: str = "") -> Result:
        return Result(status, len(tokens), share, a, b_language, b_english, b, len(parts), detected)

    if len(tokens) < MIN_WORDS:
        return result(SHORT)
    if len(parts) > 1:
        found = set()
        for part in parts:
            pa = verdict(english_share(part), A_ENGLISH, A_NOT_ENGLISH)
            pb = verdict(method_b(" ".join(part))[1], B_ENGLISH, B_NOT_ENGLISH)
            if pa and pa == pb:
                found.add(pa)
        if found == {ENGLISH, NOT_ENGLISH}:
            return result(MIXED)
    if a == b == ENGLISH:
        return result(ENGLISH, EN)
    if a == b == NOT_ENGLISH:
        return result(NOT_ENGLISH, b_language if b_language != EN else "")
    return result(DISAGREE)


def tag_language(declared: str | None, result: Result | None) -> str | None:
    """The language the population uses: the detected one where the check is sure that the
    work's English status differs from the declared language, the declared one otherwise."""
    declared = declared or None
    if result is None:
        return declared
    if result.status == ENGLISH and declared != EN:
        return EN
    if result.status == NOT_ENGLISH and declared == EN:
        return result.detected or "und"
    return declared


def settings() -> dict[str, Any]:
    """The method and its thresholds, for every record of a run."""
    listed = " ".join(sorted(ENGLISH_WORDS))
    return {
        "method_version": METHOD_VERSION,
        "min_words": MIN_WORDS,
        "method_a": {
            "english_at_or_above": A_ENGLISH,
            "not_english_at_or_below": A_NOT_ENGLISH,
            "function_words": len(ENGLISH_WORDS),
            "function_words_sha256": hashlib.sha256(listed.encode()).hexdigest(),
        },
        "method_b": {
            "library": LIBRARY,
            "version": LIBRARY_VERSION,
            "english_probability_at_or_above": B_ENGLISH,
            "english_probability_at_or_below_for_not_english": B_NOT_ENGLISH,
        },
        "blocks": {"words": BLOCK_WORDS, "last_block_min_words": MIN_BLOCK_WORDS},
    }


# -- the changes file ---------------------------------------------------------------------------

CHANGES_COLUMNS = [
    "work_id",
    "declared_language",
    "detected_language",
    "status",
    "english_share",
    "method_b_english",
    "method_version",
]


def write_changes(path: Path, rows: Iterable[Mapping[str, Any]]) -> int:
    """Write ``data/language_changes.csv``, sorted by id: the works whose language for the
    population differs from the declared one. Ids, codes and numbers only."""
    ordered = sorted(rows, key=lambda r: (len(r["work_id"]), r["work_id"]))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CHANGES_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for r in ordered:
            writer.writerow({c: r.get(c, "") for c in CHANGES_COLUMNS})
    tmp.replace(path)
    return len(ordered)


def load_changes(path: Path) -> dict[str, str]:
    """work id -> the language the population uses, from ``data/language_changes.csv``; an
    empty mapping when the file does not exist."""
    path = Path(path)
    if not path.is_file():
        return {}
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != CHANGES_COLUMNS:
            raise LanguageError(
                f"{path}: the columns are {reader.fieldnames}, not {CHANGES_COLUMNS}"
            )
        out = {}
        for n, r in enumerate(reader, start=2):
            wid, lang = r["work_id"].strip(), r["detected_language"].strip()
            if not re.fullmatch(r"W\d+", wid) or not lang:
                raise LanguageError(f"{path}, line {n}: needs a work id and a detected language")
            out[wid] = lang
    return out
