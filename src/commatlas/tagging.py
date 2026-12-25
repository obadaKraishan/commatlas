"""Tagging works with the codebook: reliacode's ``code()`` through an OpenAI-compatible endpoint.

**The unit** is what the coders saw: a work's title and abstract (``unit_text``). **The
population** is the tagging scope: articles and reviews in journals with ``tag_scope=yes``,
with an English abstract by ``tag_language``, not excluded; the same works the gold set was
drawn from (``commatlas.sample.gold_population``). A run may also take only the pilot's works
(the development set), only the gold set's, or a list of ids.

**The engine** is ``reliacode.code()``, with one of two recipes. By default, one prompt per
variable, built from the codebook alone, each answer checked against the variable's codes and
asked again once when it cannot be used. With ``recipe="per_unit"``, one call per work asks
for every variable at once, with the codebook's cross-variable rules
(``coding.cross_variable_rules``) stated in the prompt and checked in the answer; a broken rule
is asked again once, and if the last answer still breaks it, the variables it names are missing
with the reason.
Every call goes into reliacode's ledger, and the ledger's budget stops the run before a call
that would pass a limit on cost, tokens or calls. The backend is
``reliacode.OpenAICompatibleBackend``, so a local Ollama server, vLLM in a Kaggle kernel and a
hosted service all run the same code; only ``--base-url``, ``--model`` and the name of the
key's environment variable change. The key itself is never read here.

**Anthropic's own API** (``backend="anthropic"``) is reliacode's ``AnthropicBackend``, with
the prompt cache's time to live, the thinking setting and the effort sent as given and
recorded. With ``route="batches"`` every work goes through the Message Batches API
(``reliacode.code_in_batches``), one call per work, with the run's own state file
(``batch_state.json``):
- **A warm-up before each round.** Just before a round of batches is sent (the first asks,
  the second asks, or the one resubmission), one synchronous call codes an invented text at
  least as long as the run's longest text (``warm_up_text``), through the same backend and the
  same system prompt. It writes the prompt cache, and it gives the ledger the size of a call,
  from which reliacode keeps back the round's worst case. Its codes are discarded; its ledger
  line is kept, and the run's start records name it as a warm-up.
- **Requests that expire or fail** are sent again once, in the same run. A request that fails
  again has no codes, and its rows say why.
- **Resuming** is the same command again: the batches already sent are read again (Anthropic
  keeps results for 29 days), nothing is sent or recorded twice, and only missing rows are
  written.

**How it runs.** A run lives in ``data/interim/tags/<run id>/`` (gitignored):
- ``manifest.json``, written once at the start: the model, its license, the endpoint, the
  settings, the codebook hash, every variable's prompt hash and the works selected. A later
  start with other settings is refused, so one run never mixes two set-ups.
- ``ledger.jsonl``: reliacode's ledger, one line per call. It never holds a text.
- ``parts/part-NNNNN.parquet``: one row per work and variable, with the code (or none and the
  reason), the model asked and the model that answered, its license, the prompt hash, the
  codebook hash, the provenance, the tokens and the time. Each part is written to a temporary
  file, moved into place, then read back and checked: every code is one of its variable's
  codes, no work and variable is coded twice, and the hashes and the model are the manifest's.
- ``invocations.jsonl``: one line per start, with the budget and what came of it: the counts,
  the ledger's cost, the kinds of problem behind every second ask (``AskProblems``), and who
  served the answers, with the prompt tokens read from a cache (``ResponseTally``). A batch
  run adds a line per warm-up and per resubmission, and its ``end`` line lists every batch
  (its requests, times and counts).
- ``batch_state.json`` (batch runs only): reliacode's state file, ids and counts only.

Within a part the works are coded one variable at a time, so consecutive calls share their
system prompt and a server's prefix cache can reuse it. **Resuming** reads the parts, keeps
every work and variable already coded, and codes only the rest, so a stop at the budget, a
failed server or a closed laptop loses at most the calls of the variable in progress. A part
that fails its check stops the run until it is moved away.

**Nothing is printed but ids, counts and paths**: never a title, an abstract or a model's
answer.

**Provenance.** A model's tag on a work no person looked at is ``llm_generated_unreviewed``
(``PROVENANCE``), the fourth value of the project's rule (the maintainer, 2026-11-24): a model's
output on a row no person reviewed, whose validity is the tag's score on the gold set.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import math
import re
import threading
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import reliacode
from reliacode.anthropic_backend import API_VERSION as ANTHROPIC_API_VERSION
from reliacode.coding import UNIT_PROMPT_VERSION, build_prompt, build_unit_prompt

from commatlas import __version__

#: A model's tag on a work no person looked at (the maintainer, 2026-11-24).
PROVENANCE = "llm_generated_unreviewed"
PART_SIZE = 200
SELECTIONS = ("pilot", "gold", "population")
#: One call per variable (reliacode's default), or one call per work for every variable, with
#: the codebook's cross-variable rules (``coding.cross_variable_rules``).
RECIPES = ("per_variable", "per_unit")
#: An OpenAI-compatible endpoint, or Anthropic's own Messages API.
BACKENDS = ("openai", "anthropic")
#: One request at a time, or Anthropic's Message Batches API (one call per work only).
ROUTES = ("sync", "batches")
MANIFEST = "manifest.json"
LEDGER = "ledger.jsonl"
INVOCATIONS = "invocations.jsonl"
PARTS = "parts"
STATE = "batch_state.json"
#: The id of a warm-up's invented text in the ledger (a work id is never like it).
WARM_UP_ID = "warm-up"

ROW_SCHEMA = pa.schema(
    [
        ("id", pa.string()),
        ("variable", pa.string()),
        ("code", pa.string()),
        ("missing_reason", pa.string()),
        ("answers", pa.int16()),
        ("model_requested", pa.string()),
        ("model_returned", pa.string()),
        ("model_license", pa.string()),
        ("provenance", pa.string()),
        ("prompt_hash", pa.string()),
        ("codebook_hash", pa.string()),
        ("reliacode_version", pa.string()),
        ("commatlas_version", pa.string()),
        ("run_id", pa.string()),
        ("endpoint", pa.string()),
        ("temperature", pa.float64()),
        ("seed", pa.int64()),
        ("prompt_tokens", pa.int64()),
        ("completion_tokens", pa.int64()),
        ("finish_reason", pa.string()),
        ("answered_utc", pa.string()),
    ]
)
#: The manifest's fields that a resumed run must share with the run it resumes.
FIXED = (
    "run_id",
    "model",
    "model_license",
    "base_url",
    "api_key_env",
    "temperature",
    "seed",
    "max_tokens",
    "structured_output",
    "attempts",
    "part_size",
    "variables",
    "codebook",
    "codebook_hash",
    "prompt_hashes",
    "reliacode_version",
    "provenance",
    "selection",
    "model_revision",
    "context_tokens",
    "answer_reserve",
    "server",
    "extra_body",
    "recipe",
    "unit_prompt",
    "backend",
    "route",
    "cache",
    "thinking",
    "effort",
    "api_version",
)
#: The value of a field that a manifest written before the field existed is read as having.
FIXED_DEFAULTS: dict[str, Any] = {
    "extra_body": {},
    "recipe": "per_variable",
    "unit_prompt": {},
    "backend": "openai",
    "route": "sync",
    "cache": None,
    "thinking": None,
    "effort": None,
    "api_version": None,
}


class TaggingError(RuntimeError):
    """A run cannot start or go on: its settings differ from its manifest, or a part fails."""


# -- the unit and the works ------------------------------------------------------------------------


def unit_text(title: str | None, abstract: str) -> str:
    """What the coders saw, and all a model sees: the title, then the abstract."""
    title = (title or "").strip()
    body = f"Abstract: {abstract.strip()}"
    return f"Title: {title}\n\n{body}" if title else body


def population_ids(table: Path) -> list[str]:
    """The tagging population's ids, sorted: the gold set's population."""
    from commatlas.sample import gold_population

    return sorted(w for ids in gold_population(table).values() for w in ids)


def select_ids(
    kind: str | None,
    table: Path,
    *,
    design: Sequence[Mapping[str, str]] = (),
    ids: Sequence[str] | None = None,
) -> list[str]:
    """The works of a run, sorted: the whole population, the design's ``pilot`` or ``gold``
    sample, or the ``ids`` given. Every id must be in the population."""
    population = population_ids(table)
    if ids is not None:
        chosen = sorted(set(ids))
        outside = sorted(set(chosen) - set(population))
        if outside:
            raise TaggingError(
                f"{len(outside)} of the ids are not in the tagging population, for example "
                f"{outside[0]}"
            )
        return chosen
    if kind == "population":
        return population
    if kind in ("pilot", "gold"):
        members = set(population)
        return sorted(r["id"] for r in design if r.get("sample") == kind and r["id"] in members)
    raise TaggingError(f"choose the works: one of {', '.join(SELECTIONS)}, or a list of ids")


#: Works per slice of the population (the slice plan of 2026-11-25).
SLICE_SIZE = 10_000


def slice_count(works: int, size: int = SLICE_SIZE) -> int:
    return -(-works // size)


def slice_ids(ids: Sequence[str], number: int, size: int = SLICE_SIZE) -> list[str]:
    """The ``number``-th slice (from 1) of the sorted ids, ``size`` works each; the last slice
    holds the rest."""
    if size < 1:
        raise TaggingError("a slice holds at least one work")
    count = slice_count(len(ids), size)
    if not 1 <= number <= count:
        raise TaggingError(f"the slices are numbered 1 to {count}, not {number}")
    ordered = sorted(ids)
    return ordered[(number - 1) * size : number * size]


def slice_kind(number: int, works: int, size: int = SLICE_SIZE) -> str:
    return f"population:slice {number} of {slice_count(works, size)} ({size} a slice, id order)"


#: The manifest's fixed fields that a slice of the population may hold apart from the gold run.
OWN_FIELDS = ("run_id", "selection")


def installed_reliacode_commit() -> str | None:
    """The commit of the installed reliacode, from its install record (a pinned GitHub
    commit), or None."""
    from importlib.metadata import PackageNotFoundError, distribution

    try:
        text = distribution("reliacode").read_text("direct_url.json")
    except PackageNotFoundError:
        return None
    if not text:
        return None
    return (json.loads(text).get("vcs_info") or {}).get("commit_id")


def frozen_differences(
    manifest: Mapping[str, Any],
    reference: Mapping[str, Any],
    freeze: Mapping[str, Any] | None = None,
    *,
    prices_sha256: str | None = None,
    reliacode_commit: str | None = None,
) -> list[str]:
    """How a new run's manifest differs from the frozen set-up: every fixed field but its own
    (``OWN_FIELDS``) against the reference run's manifest (the gold run's), and, with the freeze
    file, the hashes, the model, the settings, the reliacode commit and the price table's
    SHA-256 it records. Field names and settings only; an empty list when nothing differs."""
    out = []
    for name in FIXED:
        if name in OWN_FIELDS:
            continue
        mine = manifest.get(name, FIXED_DEFAULTS.get(name))
        theirs = reference.get(name, FIXED_DEFAULTS.get(name))
        if mine != theirs:
            out.append(f"{name}: {mine!r}, the reference run has {theirs!r}")
    if freeze is None:
        return out
    settings = freeze.get("settings", {})
    checks = [
        ("codebook hash", manifest.get("codebook_hash"), freeze["codebook"]["hash"]),
        ("unit prompt hash", manifest["unit_prompt"].get("hash"), freeze["unit_prompt"]["hash"]),
        (
            "unit prompt version",
            manifest["unit_prompt"].get("version"),
            freeze["unit_prompt"]["version"],
        ),
        ("unit prompt rules", manifest["unit_prompt"].get("rules"), freeze["unit_prompt"]["rules"]),
        ("prompt hashes", manifest.get("prompt_hashes"), freeze["prompt_hashes"]),
        ("model", manifest.get("model"), freeze["model"]["id"]),
        ("model license", manifest.get("model_license"), freeze["model"]["license"]),
        ("model revision", manifest.get("model_revision"), freeze["model"]["revision"]),
        ("api version", manifest.get("api_version"), freeze["route"]["api_version"]),
        ("max_tokens", manifest.get("max_tokens"), settings.get("max_tokens")),
        ("thinking", manifest.get("thinking"), settings.get("thinking")),
        ("effort", manifest.get("effort"), settings.get("effort")),
        ("attempts", manifest.get("attempts"), settings.get("attempts")),
        ("cache", manifest.get("cache"), freeze["outside_the_method"]["cache"]),
        ("reliacode version", manifest.get("reliacode_version"), freeze["reliacode"]["version"]),
    ]
    if reliacode_commit is not None:
        checks.append(("reliacode commit", reliacode_commit, freeze["reliacode"]["commit"]))
    if prices_sha256 is not None:
        checks.append(("price table SHA-256", prices_sha256, freeze["prices"]["sha256"]))
    for name, mine, theirs in checks:
        if mine != theirs:
            out.append(f"{name}: {mine!r}, the freeze file has {theirs!r}")
    return out


def read_units(table: Path, ids: Sequence[str]) -> list[tuple[str, str]]:
    """(id, unit text) for the ids, in their order. The texts stay in memory only."""
    wanted = set(ids)
    t = pq.read_table(table, columns=["id", "title", "abstract"])
    texts = {}
    for batch in t.to_batches(max_chunksize=20_000):
        for r in batch.to_pylist():
            if r["id"] in wanted:
                texts[r["id"]] = unit_text(r["title"], r["abstract"] or "")
    missing = [w for w in ids if w not in texts]
    if missing:
        raise TaggingError(f"{len(missing)} works are not in the table, for example {missing[0]}")
    return [(w, texts[w]) for w in ids]


def read_ids_file(path: Path) -> list[str]:
    """Work ids, one per line; blank lines and lines starting with # are skipped."""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.startswith("#")]


def table_ids(table: Path) -> list[str]:
    """Every id in a table of units (``id``, ``title``, ``abstract``)."""
    return pq.read_table(table, columns=["id"])["id"].to_pylist()


def longest_unit(
    codebook: Any, table: Path, ids: Sequence[str], recipe: str = "per_variable"
) -> dict[str, Any]:
    """The longest of these units (by UTF-8 bytes) and an upper bound on the tokens of its
    largest call (the byte bound with the longest system prompt, or with one call per work the
    unit prompt's). Counts only, no text."""
    wanted = set(ids)
    t = pq.read_table(table, columns=["id", "title", "abstract"])
    best = (0, 0)
    for batch in t.to_batches(max_chunksize=20_000):
        for r in batch.to_pylist():
            if r["id"] in wanted:
                text = unit_text(r["title"], r["abstract"] or "")
                size = len(text.encode("utf-8"))
                if size > best[0]:
                    best = (size, len(text))
    if recipe == "per_unit":
        system = len(unit_prompt(codebook, [v.name for v in codebook.variables]).system.encode())
    else:
        system = max(
            len(build_prompt(codebook, v.name).system.encode("utf-8")) for v in codebook.variables
        )
    user = len(reliacode.coding.USER_TEMPLATE.format(text="").encode("utf-8"))
    return {
        "recipe": recipe,
        "works": len(wanted),
        "longest_unit_bytes": best[0],
        "longest_unit_characters": best[1],
        "largest_call_byte_bound_tokens": best[0] + system + user + 32,
    }


def token_counter_for(tok: Any) -> TokenCounter:
    """The exact prompt tokens of a call with a Hugging Face tokenizer: the chat template is
    rendered as text, then tokenized with its special tokens. This does not depend on what
    ``apply_chat_template(tokenize=True)`` returns, which changed between transformers versions
    (a list of ids, or a dict of them)."""

    def count(messages: Sequence[Mapping[str, str]]) -> int:
        text = tok.apply_chat_template(list(messages), tokenize=False, add_generation_prompt=True)
        return len(tok(text, add_special_tokens=False)["input_ids"])

    return count


def hf_token_counter(tokenizer: str) -> TokenCounter:
    """``token_counter_for`` a Hugging Face tokenizer. ``transformers`` is imported here only:
    it is not a dependency of CommAtlas (the Kaggle kernel has it, with vLLM)."""
    from transformers import AutoTokenizer  # type: ignore[import-not-found]

    return token_counter_for(AutoTokenizer.from_pretrained(tokenizer))


def selection_record(kind: str, ids: Sequence[str]) -> dict[str, Any]:
    digest = hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest()
    return {"kind": kind, "works": len(ids), "ids_sha256": digest}


# -- the settings and the manifest -----------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    """How a run calls the model. Everything here is fixed for the life of a run."""

    run_id: str
    model: str
    model_license: str
    base_url: str
    api_key_env: str | None = None
    #: None: the field is not sent (for a model that refuses it).
    temperature: float | None = 0.0
    seed: int | None = None
    max_tokens: int | None = None
    structured_output: bool = True
    attempts: int = 2
    part_size: int = PART_SIZE
    variables: tuple[str, ...] = ()
    #: The model's commit (a Hugging Face revision), when the server serves pinned weights.
    model_revision: str | None = None
    #: The server's context, in tokens: a call whose prompt and answer cannot fit is refused.
    context_tokens: int | None = None
    #: Tokens kept free for the answer when ``max_tokens`` is not set.
    answer_reserve: int = 256
    #: Calls sent at once (threads sharing one backend and one ledger). Not fixed for a run.
    workers: int = 1
    #: Extra request fields (reliacode's ``extra_body``), such as a provider's routing or a
    #: reasoning setting: sent with every request and recorded in every ledger line.
    extra_body: Mapping[str, Any] = field(default_factory=dict)
    #: ``per_variable`` (one call per work and variable) or ``per_unit`` (one call per work).
    recipe: str = "per_variable"
    #: ``openai`` (an OpenAI-compatible endpoint) or ``anthropic`` (Anthropic's Messages API).
    backend: str = "openai"
    #: ``sync`` (one request at a time) or ``batches`` (the Message Batches API).
    route: str = "sync"
    #: Anthropic only: the prompt cache's time to live (``5m``, ``1h``) or None for no caching;
    #: the thinking setting, sent as given (None sends no field); the effort (None sends none);
    #: the ``anthropic-version`` header.
    cache: str | None = None
    thinking: Mapping[str, Any] | None = None
    effort: str | None = None
    api_version: str | None = None
    #: Seconds between two looks at a batch's state. Not fixed for a run.
    poll_every: float = 60.0
    #: A batch run's warm-up text is this many times the run's longest text, in characters
    #: (and never shorter in bytes). Invented prose has fewer tokens a character than real
    #: abstracts, so 1.35 makes the warm-up's prompt at least as large in tokens. Not fixed for
    #: a run: the warm-up's codes are discarded.
    warm_up_factor: float = 1.0


def check_settings(settings: Settings) -> None:
    """Refuse settings that do not go together, before anything is written or sent."""
    if not settings.warm_up_factor >= 1.0:
        raise TaggingError("the warm-up factor is at least 1: the warm-up is never shorter")
    if settings.backend not in BACKENDS:
        raise TaggingError(f"the backend is one of {', '.join(BACKENDS)}, not {settings.backend}")
    if settings.route not in ROUTES:
        raise TaggingError(f"the route is one of {', '.join(ROUTES)}, not {settings.route}")
    anthropic_only = {
        "cache": settings.cache,
        "thinking": settings.thinking,
        "effort": settings.effort,
        "api_version": settings.api_version,
    }
    if settings.backend != "anthropic":
        given = [name for name, value in anthropic_only.items() if value is not None]
        if settings.route == "batches":
            given.insert(0, "batches")
        if given:
            raise TaggingError(f"{', '.join(given)}: for Anthropic's own API only (--backend)")
        return
    if settings.max_tokens is None:
        raise TaggingError("Anthropic's API needs a limit on each answer: give --max-tokens")
    if settings.seed is not None:
        raise TaggingError("Anthropic's API takes no seed: leave --seed out")
    if settings.route == "batches":
        if settings.recipe != "per_unit":
            raise TaggingError("batches run one call per work only: use --recipe per_unit")
        if settings.workers != 1:
            raise TaggingError("batches need no workers: leave --workers at 1")


def make_backend(settings: Settings, transport: Any = None) -> Any:
    """reliacode's backend for the settings: Anthropic's own (``AnthropicBackend``) or the
    OpenAI-compatible one. The key is read by reliacode, from the variable named, and only
    when a request is sent. With ``temperature=None`` reliacode leaves the field out of the
    request, for a model that refuses it (Claude Haiku 5.5), and every response records it as
    None. ``extra_body`` is sent with every request and recorded in every ledger line.
    ``transport`` is an httpx transport (tests pass a mock one; a run passes
    ``ResponseTally``)."""
    check_settings(settings)
    if settings.backend == "anthropic":
        return reliacode.AnthropicBackend(
            settings.model,
            api_key_env=settings.api_key_env or "ANTHROPIC_API_KEY",
            max_tokens=settings.max_tokens,
            cache=settings.cache,
            thinking=dict(settings.thinking) if settings.thinking is not None else None,
            effort=settings.effort,
            structured_output=settings.structured_output,
            temperature=settings.temperature,
            extra_body=dict(settings.extra_body) or None,
            base_url=settings.base_url,
            api_version=settings.api_version or ANTHROPIC_API_VERSION,
            transport=transport,
        )
    return reliacode.OpenAICompatibleBackend(
        settings.base_url,
        settings.model,
        api_key_env=settings.api_key_env,
        temperature=settings.temperature,
        seed=settings.seed,
        max_tokens=settings.max_tokens,
        structured_output=settings.structured_output,
        transport=transport,
        extra_body=dict(settings.extra_body) or None,
    )


def unit_rules(codebook: Any, names: Sequence[str]) -> list[Any]:
    """The codebook's cross-variable rules whose variables are all among ``names``."""
    from commatlas import coding, reporting_coding

    # The reporting study's codebook has rules of its own; every other one has CommAtlas's.
    study = codebook.name == reporting_coding.CODEBOOK_NAME
    module: Any = reporting_coding if study else coding
    return [r for r in module.cross_variable_rules(codebook) if set(r.variables) <= set(names)]


def unit_prompt(codebook: Any, names: Sequence[str]) -> Any:
    """reliacode's one-call-per-work prompt for these variables, with their rules."""
    return build_unit_prompt(codebook, list(names), rules=unit_rules(codebook, names))


def variable_names(codebook: Any, settings: Settings) -> list[str]:
    names = list(settings.variables) or [v.name for v in codebook.variables]
    for name in names:
        codebook.variable(name)  # a KeyError that lists the codebook's variables
    return names


def manifest_for(
    codebook: Any,
    settings: Settings,
    selection: Mapping[str, Any],
    label: str,
    *,
    server: Mapping[str, Any] | None = None,
    longest_unit: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The manifest of a run. ``server`` describes the server (its software, version, dtype,
    quantization, context); ``longest_unit`` records the population's longest unit and whether
    it fits the context."""
    names = variable_names(codebook, settings)
    if settings.recipe not in RECIPES:
        raise TaggingError(f"the recipe is one of {', '.join(RECIPES)}, not {settings.recipe}")
    check_settings(settings)
    record = asdict(settings)
    record["variables"] = names
    record["extra_body"] = dict(settings.extra_body)
    record["thinking"] = dict(settings.thinking) if settings.thinking is not None else None
    if settings.backend == "anthropic":
        # The header every request sends, recorded even when the backend's default is used.
        record["api_version"] = settings.api_version or ANTHROPIC_API_VERSION
    if settings.recipe == "per_unit":
        # Every row of a work carries the unit prompt's hash: one prompt asks for them all.
        unit = unit_prompt(codebook, names)
        hashes = dict.fromkeys(names, unit.hash)
        described = {
            "hash": unit.hash,
            "version": UNIT_PROMPT_VERSION,
            "rules": [[text, list(variables)] for text, variables in unit.rules.items()],
        }
    else:
        hashes = {name: build_prompt(codebook, name).hash for name in names}
        described = {}
    return {
        **record,
        "server": dict(server or {}),
        "longest_unit": dict(longest_unit or {}),
        "codebook": label,
        "codebook_hash": codebook.content_hash(),
        "prompt_hashes": hashes,
        "unit_prompt": described,
        "reliacode_version": reliacode.__version__,
        "commatlas_version": __version__,
        "provenance": PROVENANCE,
        "selection": dict(selection),
        "created_utc": _now(),
    }


def open_run(run_dir: Path, manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Write the manifest of a new run, or check a resumed run's against it."""
    path = run_dir / MANIFEST
    if not path.exists():
        (run_dir / PARTS).mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return dict(manifest)
    stored = json.loads(path.read_text(encoding="utf-8"))
    differ = [
        k
        for k in FIXED
        if _plain(stored.get(k, FIXED_DEFAULTS.get(k)))
        != _plain(manifest.get(k, FIXED_DEFAULTS.get(k)))
    ]
    if differ:
        raise TaggingError(
            f"the run {stored.get('run_id')} was started with other settings "
            f"({', '.join(differ)}); start a new run id, or resume with the same settings"
        )
    return stored


def _plain(value: Any) -> Any:
    return json.loads(json.dumps(value))


# -- the parts ------------------------------------------------------------------------------------


def rows_of(results: Iterable[Any], manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """One output row per reliacode result. With one call per work, the work's call (and any
    second ask) is shared by its rows, so its tokens are on its first row only and the other
    rows have none: a sum over the rows counts each call once."""
    rows = []
    shared = manifest.get("recipe") == "per_unit"
    counted_works: set[str] = set()
    for r in results:
        # A count is kept only when the server reported both counts for every answer: a missing
        # count is never taken as zero.
        counted = all(
            x.prompt_tokens is not None and x.completion_tokens is not None for x in r.responses
        )
        if shared:
            counted = counted and str(r.unit) not in counted_works
            counted_works.add(str(r.unit))
        prompt = sum(x.prompt_tokens or 0 for x in r.responses)
        completion = sum(x.completion_tokens or 0 for x in r.responses)
        last = r.responses[-1]
        rows.append(
            {
                "id": str(r.unit),
                "variable": r.variable,
                "code": r.code,
                "missing_reason": r.missing_reason,
                "answers": len(r.answers),
                "model_requested": last.parameters.model,
                "model_returned": last.model,
                "model_license": manifest["model_license"],
                "provenance": manifest["provenance"],
                "prompt_hash": r.prompt_hash,
                "codebook_hash": r.codebook_hash,
                "reliacode_version": manifest["reliacode_version"],
                "commatlas_version": manifest["commatlas_version"],
                "run_id": manifest["run_id"],
                "endpoint": last.parameters.endpoint,
                "temperature": last.parameters.temperature,
                "seed": last.parameters.seed,
                "prompt_tokens": prompt if counted else None,
                "completion_tokens": completion if counted else None,
                "finish_reason": last.finish_reason,
                "answered_utc": last.created_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        )
    return rows


def check_part(
    path: Path,
    codebook: Any,
    manifest: Mapping[str, Any],
    ids: set[str],
    already: set[tuple[str, str]],
) -> tuple[list[str], set[tuple[str, str]]]:
    """A part's problems (ids and variables only, never a text) and the pairs it holds."""
    try:
        table = pq.read_table(path)
    except (OSError, pa.ArrowException) as exc:
        return [f"{path.name}: cannot be read ({type(exc).__name__})"], set()
    if table.schema.names != ROW_SCHEMA.names:
        return [f"{path.name}: its columns are not the tagging columns"], set()
    codes = {v.name: set(v.codes) for v in codebook.variables}
    problems: list[str] = []
    pairs: set[tuple[str, str]] = set()
    fixed = {
        "codebook_hash": manifest["codebook_hash"],
        "model_requested": manifest["model"],
        "model_license": manifest["model_license"],
        "provenance": manifest["provenance"],
        "run_id": manifest["run_id"],
    }
    for r in table.to_pylist():
        where = f"{path.name}: {r['id']} {r['variable']}"
        key = (r["id"], r["variable"])
        if r["variable"] not in manifest["prompt_hashes"]:
            problems.append(f"{where}: not a variable of this run")
            continue
        if r["id"] not in ids:
            problems.append(f"{where}: not a work of this run")
        if key in pairs or key in already:
            problems.append(f"{where}: coded twice")
        pairs.add(key)
        if r["code"] is None:
            if not r["missing_reason"]:
                problems.append(f"{where}: no code and no reason")
        elif r["code"] not in codes[r["variable"]]:
            problems.append(f"{where}: the code is not one of the variable's codes")
        if r["prompt_hash"] != manifest["prompt_hashes"][r["variable"]]:
            problems.append(f"{where}: another prompt hash")
        for name, expected in fixed.items():
            if r[name] != expected:
                problems.append(f"{where}: another {name}")
    return problems, pairs


def part_paths(run_dir: Path) -> list[Path]:
    return sorted((run_dir / PARTS).glob("part-*.parquet"))


def done_pairs(
    run_dir: Path, codebook: Any, manifest: Mapping[str, Any], ids: set[str]
) -> set[tuple[str, str]]:
    """Every work and variable already coded in the run's parts, each part checked again."""
    done: set[tuple[str, str]] = set()
    for path in part_paths(run_dir):
        problems, pairs = check_part(path, codebook, manifest, ids, done)
        if problems:
            raise TaggingError(
                f"{path} fails its check ({len(problems)} problems, the first: {problems[0]}); "
                "move it out of the run's parts folder, then resume"
            )
        done |= pairs
    return done


def write_part(
    run_dir: Path,
    rows: Sequence[Mapping[str, Any]],
    codebook: Any,
    manifest: Mapping[str, Any],
    ids: set[str],
    done: set[tuple[str, str]],
) -> tuple[Path, set[tuple[str, str]]]:
    """Write the next part, move it into place, then read it back and check it. A part that
    fails is renamed ``.bad`` and stops the run."""
    numbers = [int(p.stem.split("-")[1]) for p in part_paths(run_dir)]
    path = run_dir / PARTS / f"part-{max(numbers, default=0) + 1:05d}.parquet"
    tmp = path.with_suffix(".tmp")
    pq.write_table(pa.Table.from_pylist(list(rows), schema=ROW_SCHEMA), tmp)
    tmp.replace(path)
    problems, pairs = check_part(path, codebook, manifest, ids, done)
    if problems or len(pairs) != len(rows):
        bad = path.with_suffix(".bad")
        path.replace(bad)
        first = problems[0] if problems else "rows lost on reading back"
        raise TaggingError(f"{bad} failed its check after writing: {first}")
    return path, pairs


# -- the run --------------------------------------------------------------------------------------


@dataclass
class Outcome:
    """What one start of a run did: counts only."""

    works: int
    variables: int
    pairs_before: int
    pairs_coded: int = 0
    missing: int = 0
    refused: int = 0
    parts_written: list[str] = field(default_factory=list)
    stopped: str | None = None
    detail: str = ""

    @property
    def pairs_total(self) -> int:
        return self.works * self.variables

    @property
    def pairs_done(self) -> int:
        return self.pairs_before + self.pairs_coded


def _chunks(items: Sequence[Any], size: int) -> Iterator[Sequence[Any]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


#: Counts a call's prompt tokens from its chat messages (the model's own tokenizer and chat
#: template). Without one, the UTF-8 bytes of the messages are an upper bound: a byte-level
#: tokenizer never makes more tokens than bytes.
TokenCounter = Callable[[Sequence[Mapping[str, str]]], int]


def byte_bound(messages: Sequence[Mapping[str, str]]) -> int:
    """An upper bound on any byte-level tokenizer's count: the messages' UTF-8 bytes, plus 16
    tokens a message for the chat template."""
    return sum(len(m["content"].encode("utf-8")) + 16 for m in messages)


def fits(
    codebook: Any,
    variable: str,
    text: str,
    manifest: Mapping[str, Any],
    count_tokens: TokenCounter | None,
    prompt: Any = None,
) -> tuple[bool, int]:
    """Whether one call fits the server's context, and its prompt tokens. ``prompt`` is the
    call's prompt (with one call per work, the unit prompt); by default the variable's. With no
    context recorded, every call fits."""
    messages = (prompt or build_prompt(codebook, variable)).messages(text)
    tokens = (count_tokens or byte_bound)(messages)
    context = manifest.get("context_tokens")
    if not context:
        return True, tokens
    reserve = manifest.get("max_tokens") or manifest.get("answer_reserve") or 0
    return tokens + int(reserve) <= int(context), tokens


def refused_row(
    work: str, variable: str, tokens: int, codebook: Any, manifest: Mapping[str, Any]
) -> dict[str, Any]:
    """The row of a call that was not sent because it cannot fit the context. Nothing is cut
    short: the unit is refused, and the row counts it."""
    reserve = manifest.get("max_tokens") or manifest.get("answer_reserve") or 0
    return {
        "id": work,
        "variable": variable,
        "code": None,
        "missing_reason": (
            f"refused: the prompt needs {tokens} tokens and the answer {reserve}, more than the "
            f"server's context of {manifest['context_tokens']}"
        ),
        "answers": 0,
        "model_requested": manifest["model"],
        "model_returned": None,
        "model_license": manifest["model_license"],
        "provenance": manifest["provenance"],
        "prompt_hash": manifest["prompt_hashes"][variable],
        "codebook_hash": codebook.content_hash(),
        "reliacode_version": manifest["reliacode_version"],
        "commatlas_version": manifest["commatlas_version"],
        "run_id": manifest["run_id"],
        "endpoint": None,
        "temperature": manifest.get("temperature"),
        "seed": manifest.get("seed"),
        "prompt_tokens": None,
        "completion_tokens": None,
        "finish_reason": "refused",
        "answered_utc": _now(),
    }


class LockedLedger(reliacode.Ledger):
    """reliacode's ledger, safe for several threads of one process, with an exact budget.

    Each call reserves its place before it is sent and frees it when its line is written, so
    the budget counts the calls in flight: as calls for the call limit, and, for the token and
    cost limits, as large as the largest call so far (reliacode's own rule for the next call).
    With a token or cost limit, only one call is in flight until the first one has a size. So
    no limit is passed by calls already sent, whatever the number of workers.

    It reads reliacode's counters (``_calls``, ``_tokens``, ``_cost``, ``_largest_tokens``,
    ``_largest_cost``); a test fails if a reliacode version renames them.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._turn = threading.Condition(threading.RLock())
        self._in_flight = 0

    def check(self) -> None:
        with self._turn:
            budget = self.budget
            sized = budget is not None and (
                budget.token_limit is not None or budget.cost_limit is not None
            )
            while sized and self._in_flight and not self._largest_tokens:
                self._turn.wait()
            n = self._in_flight
            saved = (self._calls, self._tokens, self._cost)
            self._calls += n
            self._tokens += n * self._largest_tokens
            self._cost += n * self._largest_cost
            try:
                super().check()
            finally:
                self._calls, self._tokens, self._cost = saved
            self._in_flight += 1

    def record(self, entry: Any) -> None:
        with self._turn:
            super().record(entry)
            self._in_flight = max(0, self._in_flight - 1)
            self._turn.notify_all()


def _split(texts: Mapping[str, str], n: int) -> list[dict[str, str]]:
    items = list(texts.items())
    groups = [dict(items[k::n]) for k in range(max(1, n))]
    return [g for g in groups if g]


def _code_group(
    codebook: Any, texts: Mapping[str, str], name: str, backend: Any, ledger: Any, attempts: int
) -> tuple[list[Any], BaseException | None]:
    """One thread's share of one variable: its results, and the error that stopped it."""
    try:
        run = reliacode.code(
            codebook,
            dict(texts),
            backend=backend,
            variables=[name],
            attempts=attempts,
            ledger=ledger,
        )
        return list(run.results), None
    except reliacode.BudgetError as error:
        return (list(error.run.results) if error.run is not None else []), error
    except reliacode.BackendError as error:
        return [], error


def _code_works(
    codebook: Any,
    texts: Mapping[str, str],
    names: Sequence[str],
    rules: Sequence[Any],
    backend: Any,
    ledger: Any,
    attempts: int,
) -> tuple[list[Any], BaseException | None]:
    """One thread's share of the works, one call per work for every variable: its results, and
    the error that stopped it. Each work is its own ``code()`` call, so a failed server or the
    budget loses no work already answered."""
    results: list[Any] = []
    for work, text in texts.items():
        try:
            run = reliacode.code(
                codebook,
                {work: text},
                backend=backend,
                variables=list(names),
                attempts=attempts,
                ledger=ledger,
                recipe="per_unit",
                rules=list(rules),
            )
        except reliacode.BudgetError as error:
            return results + (list(error.run.results) if error.run is not None else []), error
        except reliacode.BackendError as error:
            return results, error
        results.extend(run.results)
    return results, None


def _gather(jobs: Sequence[Callable[[], tuple[list[Any], BaseException | None]]]) -> list[Any]:
    """Run the jobs, in threads when there are several."""
    if not jobs:
        return []
    if len(jobs) == 1:
        return [jobs[0]()]
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = [pool.submit(job) for job in jobs]
        return [f.result() for f in futures]


def tag(
    codebook: Any,
    units: Sequence[tuple[str, str]],
    run_dir: Path,
    manifest: Mapping[str, Any],
    *,
    backend: Any,
    ledger: reliacode.Ledger,
    on_part: Callable[[Path, int], None] | None = None,
    count_tokens: TokenCounter | None = None,
    workers: int = 1,
) -> Outcome:
    """Code every (work, variable) of ``units`` not yet in the run's parts.

    A call that cannot fit the server's context (``context_tokens`` in the manifest, counted
    with ``count_tokens`` or bounded by the bytes) is not sent: its row is written as refused.
    With ``workers`` above 1, each variable's calls go out from that many threads at once. With
    the ``per_unit`` recipe, each work is one call for every variable, with the codebook's
    cross-variable rules stated in the prompt and checked in the answer; a work is written
    whole, and a refused work gets a refused row for every variable.

    Stops cleanly when the ledger's budget refuses a call (``stopped="budget"``) or the
    backend fails (``stopped="backend"``), after writing what was coded."""
    ids = {w for w, _ in units}
    names = list(manifest["variables"])
    attempts = int(manifest["attempts"])
    per_unit = manifest.get("recipe") == "per_unit"
    prompt = unit_prompt(codebook, names) if per_unit else None
    rules = unit_rules(codebook, names) if per_unit else []
    if per_unit and prompt.hash != manifest["unit_prompt"]["hash"]:
        raise TaggingError("the unit prompt is not the manifest's: start a new run id")
    done = done_pairs(run_dir, codebook, manifest, ids)
    outcome = Outcome(len(units), len(names), len(done))
    pending = [(w, text) for w, text in units if any((w, v) not in done for v in names)]
    for chunk in _chunks(pending, int(manifest["part_size"])):
        results: list[Any] = []
        refused: list[dict[str, Any]] = []
        if per_unit:
            texts = {}
            for w, text in chunk:
                if any((w, v) in done for v in names):
                    raise TaggingError(
                        f"{w} is coded for some variables only; with one call per work a work "
                        "is written whole, so move the part that holds it away"
                    )
                ok, tokens = fits(codebook, names[0], text, manifest, count_tokens, prompt)
                if ok:
                    texts[w] = text
                else:
                    refused += [refused_row(w, v, tokens, codebook, manifest) for v in names]
            groups = _split(texts, workers) if texts else []
            found = _gather(
                [
                    lambda g=g: _code_works(codebook, g, names, rules, backend, ledger, attempts)
                    for g in groups
                ]
            )
            _collect(found, results, outcome)
        else:
            for name in names:
                texts = {}
                for w, text in chunk:
                    if (w, name) in done:
                        continue
                    ok, tokens = fits(codebook, name, text, manifest, count_tokens)
                    if ok:
                        texts[w] = text
                    else:
                        refused.append(refused_row(w, name, tokens, codebook, manifest))
                if not texts:
                    continue
                found = _gather(
                    [
                        lambda g=g, n=name: _code_group(codebook, g, n, backend, ledger, attempts)
                        for g in _split(texts, workers)
                    ]
                )
                _collect(found, results, outcome)
                if outcome.stopped:
                    break
        rows = rows_of(results, manifest) + refused
        if rows:
            path, pairs = write_part(run_dir, rows, codebook, manifest, ids, done)
            done |= pairs
            outcome.pairs_coded += len(rows)
            outcome.missing += sum(r["code"] is None for r in rows)
            outcome.refused += len(refused)
            outcome.parts_written.append(path.name)
            if on_part is not None:
                on_part(path, len(rows))
        if outcome.stopped:
            break
    return outcome


def _collect(
    found: Sequence[tuple[list[Any], BaseException | None]], results: list[Any], outcome: Outcome
) -> None:
    """Keep every thread's results, and note why a thread stopped (the budget first)."""
    for part_results, error in found:
        results.extend(part_results)
        if isinstance(error, reliacode.BudgetError):
            outcome.stopped, outcome.detail = "budget", f"the {error.limit} limit"
        elif isinstance(error, reliacode.BackendError) and outcome.stopped != "budget":
            outcome.stopped, outcome.detail = "backend", error.reason or "failed"


class ResponseTally(httpx.BaseTransport):
    """An httpx transport that passes every request on, and counts, from each answer the
    server sends, who served it and how many prompt tokens it read from a cache. That gives
    the record that every call went to the one provider named, and a measured cache share.

    It reads only the answer's ``provider`` field (OpenRouter names the provider that served
    the call; Anthropic sends none) and ``usage.prompt_tokens_details.cached_tokens``. It keeps
    counts only: no text, no answer and no header.
    """

    NOT_GIVEN = "(not given)"

    def __init__(self, inner: httpx.BaseTransport | None = None) -> None:
        self._inner = inner or httpx.HTTPTransport()
        self._lock = threading.Lock()
        self.served_by: Counter[str] = Counter()
        self.cached_tokens = 0
        self.cached_reported = 0

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self._inner.handle_request(request)
        if response.status_code < 300:
            response.read()
            try:
                data = json.loads(response.content)
            except ValueError:
                data = None
            if isinstance(data, dict):
                provider = data.get("provider")
                usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
                details = usage.get("prompt_tokens_details")
                cached = details.get("cached_tokens") if isinstance(details, dict) else None
                with self._lock:
                    name = provider if isinstance(provider, str) else self.NOT_GIVEN
                    self.served_by[name] += 1
                    if isinstance(cached, int) and not isinstance(cached, bool):
                        self.cached_tokens += cached
                        self.cached_reported += 1
        return response

    def close(self) -> None:
        self._inner.close()

    def summary(self) -> dict[str, Any]:
        with self._lock:
            return {
                "served_by": dict(sorted(self.served_by.items())),
                "cached_prompt_tokens": self.cached_tokens,
                "answers_reporting_cached_tokens": self.cached_reported,
            }


class AskProblems(logging.Handler):
    """Counts the kinds of problem that made reliacode ask a model again, from reliacode's own
    INFO lines ("answer 1 of 2 cannot be used..."). Only the kinds are kept, such as "rule 3 is
    broken" or "the code for empirical is not one of its codes": they name variables, codes and
    rule numbers, never a text, an answer or a work."""

    LOGGER = "reliacode.coding"

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.kinds: Counter[str] = Counter()

    def emit(self, record: logging.LogRecord) -> None:
        if "cannot be used" not in str(record.msg) or not record.args:
            return
        last = record.args[-1] if isinstance(record.args, tuple) else None
        if isinstance(last, str):
            for kind in last.split("; "):
                self.kinds[kind] += 1

    def __enter__(self) -> AskProblems:
        logger = logging.getLogger(self.LOGGER)
        self._level = logger.level
        logger.addHandler(self)
        if logger.getEffectiveLevel() > logging.INFO:
            logger.setLevel(logging.INFO)
        return self

    def __exit__(self, *exc: object) -> None:
        logger = logging.getLogger(self.LOGGER)
        logger.removeHandler(self)
        logger.setLevel(self._level)


@dataclass
class Execution:
    """What ``execute`` did: the outcome, the ledger's totals, and the run's place."""

    outcome: Outcome
    calls_in_ledger: int
    totals: Any
    run_dir: Path
    manifest: dict[str, Any]
    started_utc: str
    ended_utc: str
    seconds: float
    #: A batch run's batches (ids, asks, times, counts) and this start's warm-ups.
    batches: list[dict[str, Any]] = field(default_factory=list)
    warm_ups: list[dict[str, Any]] = field(default_factory=list)


def execute(
    codebook: Any,
    units: Sequence[tuple[str, str]],
    run_dir: Path,
    manifest: Mapping[str, Any],
    *,
    budget: Any,
    prices: Any = None,
    backend_factory: Callable[[Settings], Any] = make_backend,
    settings: Settings,
    count_tokens: TokenCounter | None = None,
    on_part: Callable[[Path, int], None] | None = None,
    inner_transport: httpx.BaseTransport | None = None,
    **batch_options: Any,
) -> Execution:
    """One start of a run, the same from the command line and from the Kaggle kernel: open
    (or resume) the run, code what is missing with a locked ledger, and record the start and
    its end in ``invocations.jsonl``. Counts only; no text is printed or written. A
    ``backend_factory`` that takes a ``transport`` gets a ``ResponseTally`` over
    ``inner_transport`` (by default a real connection; tests pass a mock one). A batch run
    (``settings.route == "batches"``) goes to ``execute_batches``, with ``batch_options``."""
    import time

    if settings.route == "batches":
        return execute_batches(
            codebook,
            units,
            run_dir,
            manifest,
            budget=budget,
            prices=prices,
            settings=settings,
            backend_factory=backend_factory,
            count_tokens=count_tokens,
            on_part=on_part,
            inner_transport=inner_transport,
            **batch_options,
        )
    manifest = open_run(run_dir, manifest)
    ledger = LockedLedger(run_dir / LEDGER, prices=prices, budget=budget)
    tally = ResponseTally(inner_transport)
    if "transport" in inspect.signature(backend_factory).parameters:
        backend = backend_factory(settings, transport=tally)
    else:
        backend = backend_factory(settings)
    started, clock = _now(), time.monotonic()
    record_invocation(
        run_dir,
        {
            "event": "start",
            "recipe": manifest.get("recipe", "per_variable"),
            "budget": budget.model_dump(),
            "prices_read_on": str(prices.read_on) if prices is not None else None,
            "workers": settings.workers,
            "calls_in_ledger": ledger.calls,
        },
    )
    with AskProblems() as asks:
        outcome = tag(
            codebook,
            units,
            run_dir,
            manifest,
            backend=backend,
            ledger=ledger,
            on_part=on_part,
            count_tokens=count_tokens,
            workers=settings.workers,
        )
    seconds = time.monotonic() - clock
    totals = ledger.summary().total
    record_invocation(
        run_dir,
        {
            "event": "end",
            "stopped": outcome.stopped,
            "detail": outcome.detail,
            "codes_this_start": outcome.pairs_coded,
            "codes_done": outcome.pairs_done,
            "codes_total": outcome.pairs_total,
            "refused": outcome.refused,
            "missing": outcome.missing,
            "workers": settings.workers,
            "seconds": round(seconds, 1),
            "calls_in_ledger": ledger.calls,
            "ledger_cost": totals.cost,
            "ask_problems": dict(sorted(asks.kinds.items())),
            **tally.summary(),
        },
    )
    return Execution(outcome, ledger.calls, totals, run_dir, manifest, started, _now(), seconds)


# -- Anthropic's Message Batches -------------------------------------------------------------------

#: The invented text of a warm-up: no work's text, written for the purpose.
WARM_UP_TITLE = "An invented study, written only to warm the prompt cache"
WARM_UP_SENTENCES = (
    "This abstract is invented and describes no real study.",
    "It imagines a survey of the residents of a small town about how they follow local news.",
    "The imagined respondents read a newspaper, watch television and use social media.",
    "The invented results compare how often each group says it trusts each source.",
    "Nothing here reports data, and no real person, place or publication is named.",
)


def warm_up_text(characters: int, size: int = 0) -> str:
    """An invented unit at least ``characters`` characters and ``size`` UTF-8 bytes long: the
    invented title and sentences, repeated as often as needed."""
    sentences: list[str] = []
    while True:
        text = unit_text(WARM_UP_TITLE, " ".join(sentences))
        if sentences and len(text) >= characters and len(text.encode("utf-8")) >= size:
            return text
        sentences.append(WARM_UP_SENTENCES[len(sentences) % len(WARM_UP_SENTENCES)])


def warm_up(
    codebook: Any, backend: Any, ledger: Any, names: Sequence[str], text: str
) -> dict[str, Any]:
    """One synchronous call, one call per work with the rules, on the invented ``text``:
    recorded in the ledger, its codes discarded. Returns its counts (no text, no answer)."""
    before = ledger.calls
    reliacode.code(
        codebook,
        {WARM_UP_ID: text},
        backend=backend,
        variables=list(names),
        attempts=1,
        ledger=ledger,
        recipe="per_unit",
        rules=unit_rules(codebook, names),
    )
    entry = ledger.entries()[before]
    return {
        "ledger_line": before + 1,
        "text_characters": len(text),
        "text_bytes": len(text.encode("utf-8")),
        "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "prompt_tokens": entry.prompt_tokens,
        "completion_tokens": entry.completion_tokens,
        "reasoning_tokens": entry.reasoning_tokens,
        "cache_write_tokens": entry.cache_write_tokens,
        "cache_read_tokens": entry.cache_read_tokens,
        "finish_reason": entry.finish_reason,
        "cost": ledger.prices.cost(entry) if ledger.prices is not None else None,
        "codes": "discarded",
    }


class RoundStart(Exception):
    """A round of batches was about to be sent before any call had a size: the call is
    stopped there, before anything is kept back or sent, so the warm-up can come first."""

    def __init__(self, ask: int, requests: int) -> None:
        super().__init__(f"a round of {requests} requests for ask {ask}")
        self.ask = ask
        self.requests = requests


_SENDING = re.compile(r"Sending ([\d,]+) requests? for ask (\d+) in ")
_SENT = re.compile(r"Batch (\S+) sent: ([\d,]+) requests? \(ask (\d+)\)")


class Rounds:
    """reliacode's progress lines for a batch run (``code_in_batches``' ``report``), with a
    warm-up before each round.

    reliacode writes "Sending N requests for ask K ..." just before it keeps back a round's
    worst case and sends it. Here, that line first makes the warm-up (``warm``), so the round
    is sent right after it. When no call in the ledger has a size yet, reliacode could not
    keep back the round's worst case, so the line stops the call instead (``RoundStart``),
    before anything is sent; the caller warms up and calls again, and the next line of that
    round is ``covered``. The lines are kept and echoed: ids and counts, never a text.
    """

    def __init__(
        self,
        warm: Callable[[str, int, int], None],
        sized: Callable[[], bool],
        echo: Callable[[str], object] = print,
    ) -> None:
        self.warm = warm
        self.sized = sized
        self.echo = echo
        self.phase = "first"
        self.covered = False
        self.lines: list[str] = []
        self.sent: list[dict[str, Any]] = []

    def __call__(self, line: str) -> None:
        sending = _SENDING.match(line)
        if sending:
            ask, requests = int(sending.group(2)), int(sending.group(1).replace(",", ""))
            if self.covered:
                self.covered = False
            elif not self.sized():
                raise RoundStart(ask, requests)
            else:
                self.warm(self.phase, ask, requests)
        sent = _SENT.match(line)
        if sent:
            self.sent.append(
                {
                    "batch_id": sent.group(1),
                    "phase": self.phase,
                    "ask": int(sent.group(3)),
                    "requests": int(sent.group(2).replace(",", "")),
                }
            )
        self.lines.append(line)
        self.echo(f"  {line}")


def resubmitted(state: Path) -> bool:
    """Whether a run's failed requests were already sent once more: some request appears in
    two batches of the same ask in reliacode's state file."""
    if not state.exists():
        return False
    data = json.loads(state.read_text(encoding="utf-8"))
    seen = Counter(
        (batch.get("ask"), custom_id)
        for batch in data.get("batches", [])
        for custom_id in batch.get("custom_ids", [])
    )
    return any(n > 1 for n in seen.values())


def failed_rows(
    failure: Any, codebook: Any, manifest: Mapping[str, Any], endpoint: str
) -> list[dict[str, Any]]:
    """The rows of a work whose request got no answer, even when sent once more: no code, and
    the reason (the API's result type and the ask)."""
    reason = (
        f"no answer: the batch request for ask {failure.ask} ended as {failure.reason}, and "
        "again when it was sent once more"
    )
    return [
        {
            **refused_row(str(failure.unit), v, 0, codebook, manifest),
            "missing_reason": reason,
            "answers": failure.ask - 1,
            "endpoint": endpoint,
            "finish_reason": f"batch_{failure.reason}",
        }
        for v in manifest["variables"]
    ]


def request_sizes(
    codebook: Any, texts: Iterable[str], backend: Any, names: Sequence[str]
) -> list[int]:
    """The bytes each text's first request takes in a batch, as reliacode counts them when it
    splits a round (its JSON line, ``custom_id`` and ``params``, plus 2). The request without
    its text is built once; each text adds its own JSON-escaped bytes. Counts only."""
    prompt = unit_prompt(codebook, names)
    body, _ = backend._request(prompt.messages(""), prompt.json_schema)
    sizes = []
    for n, text in enumerate(texts, 1):
        line = {"custom_id": f"a1-t{n}", "params": body}
        empty = len(json.dumps(line, ensure_ascii=False).encode("utf-8")) + 2
        sizes.append(empty + len(json.dumps(text, ensure_ascii=False)[1:-1].encode("utf-8")))
    return sizes


def batches_needed(sizes: Sequence[int]) -> int:
    """How many batches reliacode's split makes of requests of these sizes: at most 100,000
    requests and 240 MiB each, in order."""
    from reliacode.batches import _MAX_BYTES, _MAX_REQUESTS

    count, size, batches = 0, 0, 0
    for length in sizes:
        if count and (count >= _MAX_REQUESTS or size + length > _MAX_BYTES):
            batches, count, size = batches + 1, 0, 0
        count, size = count + 1, size + length
    return batches + (1 if count else 0)


def _batch_record(info: Any) -> dict[str, Any]:
    return {**info.model_dump(mode="json"), "seconds": info.seconds}


def execute_batches(
    codebook: Any,
    units: Sequence[tuple[str, str]],
    run_dir: Path,
    manifest: Mapping[str, Any],
    *,
    budget: Any,
    prices: Any = None,
    settings: Settings,
    backend_factory: Callable[..., Any] = make_backend,
    count_tokens: TokenCounter | None = None,
    on_part: Callable[[Path, int], None] | None = None,
    inner_transport: httpx.BaseTransport | None = None,
    adopt_batch: str | None = None,
    resubmit_unconfirmed: bool = False,
    echo: Callable[[str], object] = print,
) -> Execution:
    """One start of a batch run (``route="batches"``): every work by Message Batches, one call
    per work with the rules, a warm-up before each round, the failed requests sent once more,
    and the parts written from the results. The same call again resumes the run: nothing is
    sent or recorded twice. Counts, ids and paths only; no text is printed or written."""
    import time

    check_settings(settings)
    manifest = open_run(run_dir, manifest)
    if manifest.get("route") != "batches" or manifest.get("recipe") != "per_unit":
        raise TaggingError("this run was not started as a batch run of one call per work")
    names = list(manifest["variables"])
    prompt = unit_prompt(codebook, names)
    if prompt.hash != manifest["unit_prompt"]["hash"]:
        raise TaggingError("the unit prompt is not the manifest's: start a new run id")
    ledger = reliacode.Ledger(run_dir / LEDGER, prices=prices, budget=budget)
    if "transport" in inspect.signature(backend_factory).parameters:
        backend = backend_factory(settings, transport=inner_transport)
    else:
        backend = backend_factory(settings)
    started, clock = _now(), time.monotonic()
    record_invocation(
        run_dir,
        {
            "event": "start",
            "recipe": "per_unit",
            "route": "batches",
            "budget": budget.model_dump(),
            "prices_read_on": str(prices.read_on) if prices is not None else None,
            "prices": prices.model_dump(mode="json") if prices is not None else None,
            "poll_every": settings.poll_every,
            "warm_up_factor": settings.warm_up_factor,
            "calls_in_ledger": ledger.calls,
        },
    )
    ids = {w for w, _ in units}
    done = done_pairs(run_dir, codebook, manifest, ids)
    outcome = Outcome(len(units), len(names), len(done))
    texts: dict[str, str] = {}
    refused: list[dict[str, Any]] = []
    for w, text in units:
        ok, tokens = fits(codebook, names[0], text, manifest, count_tokens, prompt)
        if ok:
            texts[w] = text
        elif not any((w, v) in done for v in names):
            refused += [refused_row(w, v, tokens, codebook, manifest) for v in names]
    pending = [w for w in texts if any((w, v) not in done for v in names)]
    results: list[Any] = []
    failures: tuple[Any, ...] = ()
    infos: list[dict[str, Any]] = []
    kinds: Counter[str] = Counter()
    warm_ups: list[dict[str, Any]] = []
    state = run_dir / STATE
    finished = False
    if pending:
        text = warm_up_text(
            math.ceil(settings.warm_up_factor * max(len(t) for t in texts.values())),
            max(len(t.encode("utf-8")) for t in texts.values()),
        )

        def warm(phase: str, ask: int, requests: int) -> None:
            info = {"phase": phase, "ask": ask, "requests_in_round": requests}
            info.update(warm_up(codebook, backend, ledger, names, text))
            record_invocation(run_dir, {"event": "warm_up", **info})
            warm_ups.append(info)
            echo(
                f"  warm-up before {phase} round, ask {ask} ({requests} requests): ledger line "
                f"{info['ledger_line']}, {info['prompt_tokens']} in ({info['cache_write_tokens']} "
                f"written to the cache, {info['cache_read_tokens']} read), "
                f"{info['completion_tokens']} out; codes discarded"
            )

        def sized() -> bool:
            return any(e.prompt_tokens is not None for e in ledger.entries())

        rounds = Rounds(warm, sized, echo)
        again = False
        done_once = resubmitted(state)
        while True:
            asks = AskProblems()
            try:
                with asks:
                    run = reliacode.code_in_batches(
                        codebook,
                        texts,
                        backend=backend,
                        state=state,
                        variables=names,
                        attempts=int(manifest["attempts"]),
                        ledger=ledger,
                        recipe="per_unit",
                        rules=unit_rules(codebook, names),
                        poll_every=settings.poll_every,
                        resubmit_failed=again,
                        adopt_batch=adopt_batch,
                        resubmit_unconfirmed=resubmit_unconfirmed,
                        report=rounds,
                    )
            except RoundStart as start:
                # Nothing was sent or kept back for this round: warm up, then call again.
                adopt_batch, resubmit_unconfirmed = None, False
                try:
                    warm(rounds.phase, start.ask, start.requests)
                except (reliacode.BudgetError, reliacode.BackendError) as error:
                    _stopped(outcome, error)
                    break
                rounds.covered = True
                continue
            except reliacode.BudgetError as error:
                kinds = asks.kinds
                results = list(error.run.results) if error.run is not None else []
                _stopped(outcome, error)
                break
            except reliacode.BackendError as error:
                _stopped(outcome, error)
                break
            adopt_batch, resubmit_unconfirmed = None, False
            # Each call reads every batch of the run again, so the last call's kinds are all.
            kinds = asks.kinds
            results, failures = list(run.run.results), run.failed
            infos = [_batch_record(b) for b in run.batches]
            if failures and not again and not done_once:
                again = done_once = True
                rounds.phase = "resubmit"
                record_invocation(
                    run_dir,
                    {
                        "event": "resubmit",
                        "requests": len(failures),
                        "reasons": dict(Counter(f.reason for f in failures)),
                    },
                )
                continue
            finished = True
            break
        sent = rounds.sent
    else:
        finished, sent = True, []
    rows = rows_of([r for r in results if str(r.unit) in set(pending)], manifest) + refused
    if finished:
        for failure in {str(f.unit): f for f in failures}.values():
            if str(failure.unit) in set(pending):
                rows += failed_rows(failure, codebook, manifest, backend.batches_endpoint)
    order = {w: n for n, (w, _) in enumerate(units)}
    by_work: dict[str, list[dict[str, Any]]] = {}
    for row in sorted(rows, key=lambda r: order[r["id"]]):
        by_work.setdefault(row["id"], []).append(row)
    works = list(by_work)
    for chunk in _chunks(works, int(manifest["part_size"])):
        part_rows = [row for w in chunk for row in by_work[w]]
        path, pairs = write_part(run_dir, part_rows, codebook, manifest, ids, done)
        done |= pairs
        outcome.pairs_coded += len(part_rows)
        outcome.missing += sum(r["code"] is None for r in part_rows)
        outcome.refused += sum(r["finish_reason"] == "refused" for r in part_rows)
        outcome.parts_written.append(path.name)
        if on_part is not None:
            on_part(path, len(part_rows))
    seconds = time.monotonic() - clock
    totals = ledger.summary().total
    record_invocation(
        run_dir,
        {
            "event": "end",
            "route": "batches",
            "stopped": outcome.stopped,
            "detail": outcome.detail,
            "codes_this_start": outcome.pairs_coded,
            "codes_done": outcome.pairs_done,
            "codes_total": outcome.pairs_total,
            "refused": outcome.refused,
            "missing": outcome.missing,
            "seconds": round(seconds, 1),
            "calls_in_ledger": ledger.calls,
            "ledger_cost": totals.cost,
            "ask_problems": dict(sorted(kinds.items())),
            "warm_ups": len(warm_ups),
            "sent": sent,
            "batches": infos,
            "failed": dict(Counter(f.reason for f in failures)),
            "resubmitted": resubmitted(state),
        },
    )
    return Execution(
        outcome,
        ledger.calls,
        totals,
        run_dir,
        dict(manifest),
        started,
        _now(),
        seconds,
        batches=infos,
        warm_ups=warm_ups,
    )


def _stopped(outcome: Outcome, error: BaseException) -> None:
    if isinstance(error, reliacode.BudgetError):
        outcome.stopped, outcome.detail = "budget", f"the {error.limit} limit"
    else:
        outcome.stopped = "backend"
        outcome.detail = getattr(error, "reason", None) or "failed"


def record_invocation(run_dir: Path, entry: Mapping[str, Any]) -> None:
    with (run_dir / INVOCATIONS).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"at_utc": _now(), **entry}) + "\n")


def run_summary(run_dir: Path) -> dict[str, Any]:
    """Counts over every part of a run: pairs, missing codes, and codes per variable."""
    rows = 0
    missing: Counter[str] = Counter()
    for path in part_paths(run_dir):
        t = pq.read_table(path, columns=["variable", "code"])
        rows += t.num_rows
        for r in t.to_pylist():
            if r["code"] is None:
                missing[r["variable"]] += 1
    return {
        "parts": len(part_paths(run_dir)),
        "rows": rows,
        "missing": dict(sorted(missing.items())),
    }


def load_prices(path: Path) -> Any:
    """A price table file: reliacode's ``PriceTable`` as JSON, under ``table`` when the file
    also says where the prices were read."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return reliacode.PriceTable.model_validate(data.get("table", data))


def price_table(model: str, read_on: date, per_million_in: float, per_million_out: float) -> Any:
    return reliacode.PriceTable(
        currency="USD",
        read_on=read_on,
        prices={
            model: reliacode.ModelPrice(
                input_per_million=per_million_in, output_per_million=per_million_out
            )
        },
    )


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
