"""CommAtlas tagging on Kaggle: vLLM on T4 x2, `commatlas.tagging` as the client.

A private script kernel. `build.py` copies this file into `kaggle/tag/build/<job>/` (gitignored)
and fills `PAYLOAD` with the job: the commatlas and reliacode wheels, the codebook, the ids to
tag, the settings and, for the smoke job only, a table of invented works. Real texts come only
from the private dataset attached to the kernel.

What it does, model by model:
1. installs one pinned vLLM version if the image does not have it (the only package fetched);
2. installs the two wheels with --no-deps;
3. downloads the model's weights at their pinned commit (the only other download);
4. starts vLLM's OpenAI-compatible server (fp16, a fixed context, prefix caching, a seed),
   trying the job's server variants in order until one starts;
5. runs `commatlas.tagging.execute` against it, with the model's own tokenizer for the context
   rule, several workers and a call limit, while a thread logs GPU memory;
6. stops the server and records what ran, how fast, and what it held.

Nothing it prints or writes holds a title, an abstract or an answer: the run's parts hold ids
and codes, its ledger holds hashes and counts, and the server's log is copied out only after
every line that holds an 8-word piece of any unit is dropped. Nothing leaves the kernel: the
outputs stay in /kaggle/working, private like the kernel.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

PAYLOAD = "@@PAYLOAD@@"

WORK = Path(os.environ.get("COMMATLAS_WORK", "/kaggle/working"))
TMP = Path(os.environ.get("COMMATLAS_TMP", "/tmp/commatlas"))
INPUT = Path(os.environ.get("COMMATLAS_INPUT", "/kaggle/input"))
FRAGMENT_WORDS = 8


def log(message: str) -> None:
    line = f"[commatlas {time.strftime('%H:%M:%S')}] {message}"
    print(line, flush=True)
    WORK.mkdir(parents=True, exist_ok=True)
    with (WORK / "kernel_log.txt").open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def decode(payload: str) -> dict[str, Any]:
    return json.loads(base64.b64decode(payload).decode("utf-8"))


def unpack(config: dict[str, Any], into: Path) -> dict[str, Path]:
    """Write the payload's files; return their paths by name."""
    into.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, data in config["files"].items():
        path = into / name
        path.write_bytes(base64.b64decode(data))
        paths[name] = path
    return paths


# -- keeping texts out of the logs ----------------------------------------------------------------


def fragments(texts: list[str], words: int = FRAGMENT_WORDS) -> set[str]:
    """Every run of ``words`` words, at every fourth word, of every text."""
    found = set()
    for text in texts:
        tokens = text.split()
        for start in range(0, max(len(tokens) - words + 1, 1), 4):
            piece = " ".join(tokens[start : start + words])
            if len(piece.split()) == words:
                found.add(piece)
    return found


def redact(lines: list[str], pieces: set[str]) -> tuple[list[str], int]:
    """The lines that hold no piece of a unit, and how many were dropped."""
    kept, dropped = [], 0
    for line in lines:
        flat = " ".join(line.split())
        if any(piece in flat for piece in pieces):
            dropped += 1
        else:
            kept.append(line)
    return kept, dropped


# -- the machine, vLLM and the weights ------------------------------------------------------------


def gpus() -> list[dict[str, str]]:
    query = "--query-gpu=index,name,memory.total,driver_version"
    try:
        out = subprocess.run(
            ["nvidia-smi", query, "--format=csv,noheader"], capture_output=True, text=True
        ).stdout
    except FileNotFoundError:
        return []
    rows = []
    for line in out.strip().splitlines():
        index, name, memory, driver = (x.strip() for x in line.split(","))
        rows.append({"index": index, "name": name, "memory": memory, "driver": driver})
    return rows


def vllm_version() -> str | None:
    probe = "import vllm; print(vllm.__version__)"
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True)
    return done.stdout.strip().splitlines()[-1] if done.returncode == 0 and done.stdout else None


def ensure_vllm(version: str) -> dict[str, Any]:
    """The pinned vLLM: kept if the image has it, else installed (the only package fetched)."""
    found = vllm_version()
    if found == version:
        return {"vllm_version": found, "installed_here": False}
    log(f"vLLM in the image: {found or 'none'}; installing vllm=={version}")
    started = time.monotonic()
    with (TMP / "pip_vllm.log").open("w") as out:
        done = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet", f"vllm=={version}"],
            stdout=out,
            stderr=subprocess.STDOUT,
        )
    seconds = round(time.monotonic() - started)
    if done.returncode != 0:
        tail = (TMP / "pip_vllm.log").read_text(errors="replace").splitlines()[-15:]
        log("pip failed: " + " | ".join(tail))
        return {"vllm_version": None, "installed_here": False, "pip_seconds": seconds}
    return {"vllm_version": vllm_version(), "installed_here": True, "pip_seconds": seconds}


def install_wheels(wheels: list[Path]) -> None:
    command = [sys.executable, "-m", "pip", "install", "--quiet", "--no-deps", *map(str, wheels)]
    subprocess.run(command, check=True)


def download(repo: str, revision: str, into: Path) -> dict[str, Any]:
    from huggingface_hub import snapshot_download

    started = time.monotonic()
    path = snapshot_download(repo_id=repo, revision=revision, local_dir=str(into))
    size = sum(f.stat().st_size for f in Path(path).rglob("*") if f.is_file())
    return {"seconds": round(time.monotonic() - started), "gigabytes": round(size / 1e9, 2)}


def start_server(model_dir: Path, served: str, args: list[str], port: int, log_path: Path) -> Any:
    command = [
        sys.executable,
        "-m",
        "vllm.entrypoints.openai.api_server",
        "--model",
        str(model_dir),
        "--served-model-name",
        served,
        "--port",
        str(port),
        *args,
    ]
    handle = log_path.open("w")
    return subprocess.Popen(command, stdout=handle, stderr=subprocess.STDOUT)


def wait_ready(process: Any, port: int, timeout: float = 1500.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=5) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        time.sleep(10)
    return False


def stop_server(process: Any) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=90)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    time.sleep(10)  # let the GPUs free their memory


class Memory(threading.Thread):
    """Each GPU's memory in use every ``every`` seconds, and the peak."""

    def __init__(self, every: float = 15.0) -> None:
        super().__init__(daemon=True)
        self.every, self.peak, self.samples = every, {}, 0
        self._halt = threading.Event()

    def run(self) -> None:
        while not self._halt.is_set():
            query = "--query-gpu=index,memory.used,memory.total"
            try:
                out = subprocess.run(
                    ["nvidia-smi", query, "--format=csv,noheader,nounits"],
                    capture_output=True,
                    text=True,
                ).stdout
            except FileNotFoundError:
                return  # no GPU here (a local test)
            for line in out.strip().splitlines():
                index, used, total = (x.strip() for x in line.split(","))
                self.peak[index] = max(self.peak.get(index, 0), int(used))
                self.peak[f"{index}_total"] = int(total)
            self.samples += 1
            self._halt.wait(self.every)

    def stop(self) -> dict[str, Any]:
        self._halt.set()
        self.join(timeout=30)
        return {"peak_mib": self.peak, "samples": self.samples}


# -- one model ------------------------------------------------------------------------------------


def tag_with(
    spec: dict[str, Any],
    variant: dict[str, Any],
    config: dict[str, Any],
    model_dir: Path,
    files: dict[str, Path],
    units_table: Path,
    port: int,
    environment: dict[str, Any],
    backend_factory: Any = None,
    count_tokens: Any = None,
) -> dict[str, Any]:
    import reliacode

    from commatlas import tagging
    from commatlas.codebook import label, load

    codebook = load(files["codebook.yaml"])
    ids = tagging.read_ids_file(files["ids.txt"])
    settings = tagging.Settings(
        run_id=spec["run_id"],
        model=variant["repo"],
        model_license=spec["license"],
        base_url=f"http://127.0.0.1:{port}/v1",
        temperature=0.0,
        seed=config["seed"],
        max_tokens=config["max_tokens"],
        attempts=2,
        part_size=config["part_size"],
        model_revision=variant["revision"],
        context_tokens=config["context_tokens"],
        workers=config["workers"],
    )
    server = {
        "software": "vllm",
        "vllm_version": environment.get("vllm_version"),
        "base_model": spec["base_model"],
        "weights": variant["repo"],
        "revision": variant["revision"],
        "quantization": variant.get("quantization"),
        "args": variant["args"],
        "gpus": [g["name"] for g in environment.get("gpus", [])],
        "kernel": config["kernel"],
    }
    manifest = tagging.manifest_for(
        codebook,
        settings,
        tagging.selection_record(config["selection"], ids),
        label(codebook),
        server=server,
        longest_unit=config["longest_unit"],
    )
    units = tagging.read_units(units_table, ids)
    counter = count_tokens or tagging.hf_token_counter(str(model_dir))
    refusals = sum(
        not tagging.fits(codebook, v, text, manifest, counter)[0]
        for _, text in units
        for v in manifest["variables"]
    )
    log(f"{spec['run_id']}: {len(units)} works; {refusals} calls refused for the context")
    run_dir = WORK / "runs" / spec["run_id"]
    done = tagging.execute(
        codebook,
        units,
        run_dir,
        manifest,
        budget=reliacode.Budget(call_limit=config["call_limit"]),
        backend_factory=backend_factory or tagging.make_backend,
        settings=settings,
        count_tokens=counter,
        on_part=lambda path, n: log(f"{spec['run_id']}: wrote {path.name}, {n} codes"),
    )
    totals = done.totals
    o = done.outcome
    return {
        "run_id": spec["run_id"],
        "works": o.works,
        "codes_done": o.pairs_done,
        "codes_total": o.pairs_total,
        "missing": o.missing,
        "refused": o.refused,
        "stopped": o.stopped,
        "detail": o.detail,
        "calls": done.calls_in_ledger,
        "seconds": round(done.seconds, 1),
        "calls_per_second": round(done.calls_in_ledger / done.seconds, 3) if done.seconds else None,
        "input_tokens": totals.input_tokens,
        "output_tokens": totals.output_tokens,
        "failed_calls": totals.failed,
        "latency_seconds": totals.latency_seconds,
        "summary": tagging.run_summary(run_dir),
    }


def run_model(
    spec: dict[str, Any],
    config: dict[str, Any],
    files: dict[str, Path],
    units_table: Path,
    pieces: set[str],
    environment: dict[str, Any],
    *,
    start: Any = start_server,
    ready: Any = wait_ready,
    stop: Any = stop_server,
    fetch: Any = download,
    backend_factory: Any = None,
    count_tokens: Any = None,
) -> dict[str, Any]:
    """Try the model's server variants in order; tag with the first that starts."""
    attempts = []
    port = 8000
    TMP.mkdir(parents=True, exist_ok=True)
    for number, variant in enumerate(spec["variants"], 1):
        name = f"{spec['run_id']}-v{number}"
        model_dir = TMP / "models" / variant["repo"].replace("/", "__")
        log(f"{name}: weights {variant['repo']}@{variant['revision'][:12]}")
        try:
            fetched = fetch(variant["repo"], variant["revision"], model_dir)
        except Exception as exc:  # a failed download is recorded, then the next variant
            attempts.append({"variant": number, "started": False, "error": type(exc).__name__})
            continue
        server_log = TMP / f"server_{name}.log"
        started = time.monotonic()
        process = start(model_dir, variant["repo"], variant["args"], port, server_log)
        up = ready(process, port)
        attempt = {
            "variant": number,
            "weights": variant["repo"],
            "download": fetched,
            "started": up,
            "start_seconds": round(time.monotonic() - started),
        }
        if not up:
            stop(process)
            attempt["log_tail"] = _redacted_tail(server_log, pieces)
            attempts.append(attempt)
            log(f"{name}: the server did not start; trying the next variant")
            continue
        memory = Memory()
        memory.start()
        try:
            result = tag_with(
                spec,
                variant,
                config,
                model_dir,
                files,
                units_table,
                port,
                environment,
                backend_factory,
                count_tokens,
            )
        finally:
            attempt["memory"] = memory.stop()
            stop(process)
            _copy_redacted(server_log, WORK / f"server_{name}.log", pieces)
        attempts.append(attempt)
        shutil.rmtree(model_dir, ignore_errors=True)  # room for the next model's weights
        return {"ran": True, "variant": number, "result": result, "attempts": attempts}
    return {"ran": False, "attempts": attempts}


def _redacted_tail(path: Path, pieces: set[str], lines: int = 40) -> list[str]:
    if not path.exists():
        return []
    kept, _ = redact(path.read_text(errors="replace").splitlines()[-lines:], pieces)
    return kept


def _copy_redacted(source: Path, target: Path, pieces: set[str]) -> int:
    if not source.exists():
        return 0
    kept, dropped = redact(source.read_text(errors="replace").splitlines(), pieces)
    target.write_text("\n".join(kept) + "\n", encoding="utf-8")
    return dropped


def find_units(files: dict[str, Path]) -> Path:
    """The invented table of the smoke job, or the attached private dataset's table."""
    if "units.parquet" in files:
        return files["units.parquet"]
    found = sorted(INPUT.rglob("units.parquet"))
    if len(found) != 1:
        raise FileNotFoundError(f"expected one units.parquet under {INPUT}, found {len(found)}")
    return found[0]


def unit_texts(table: Path) -> list[str]:
    import pyarrow.parquet as pq

    t = pq.read_table(table, columns=["title", "abstract"])
    titles, abstracts = t["title"].to_pylist(), t["abstract"].to_pylist()
    return [f"{a or ''} {b or ''}" for a, b in zip(titles, abstracts, strict=True)]


def main() -> int:
    config = decode(PAYLOAD)
    TMP.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    files = unpack(config, TMP / "payload")
    environment: dict[str, Any] = {"python": sys.version.split()[0], "gpus": gpus()}
    log(f"job {config['job']}: python {environment['python']}, GPUs {environment['gpus']}")
    environment.update(ensure_vllm(config["vllm_version"]))
    if environment.get("vllm_version") != config["vllm_version"]:
        log("the pinned vLLM is not available; stopping")
        (WORK / "summary.json").write_text(json.dumps({"environment": environment}, indent=2))
        return 1
    install_wheels([files[config["wheels"]["commatlas"]], files[config["wheels"]["reliacode"]]])
    units_table = find_units(files)
    pieces = fragments(unit_texts(units_table))
    results = {}
    for spec in config["models"]:
        log(f"model {spec['base_model']}")
        results[spec["run_id"]] = run_model(spec, config, files, units_table, pieces, environment)
    summary = {
        "job": config["job"],
        "environment": environment,
        "settings": {k: config[k] for k in ("context_tokens", "max_tokens", "seed", "workers")},
        "results": results,
    }
    (WORK / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    # The outputs are checked once more: no file in /kaggle/working may hold a piece of a unit.
    # A line that does hold one is dropped from its file, and counted.
    leaks = 0
    for path in WORK.rglob("*"):
        if path.is_file() and path.suffix in (".txt", ".log", ".json", ".jsonl"):
            kept, dropped = redact(path.read_text(errors="replace").splitlines(), pieces)
            if dropped:
                path.write_text("\n".join(kept) + "\n", encoding="utf-8")
                leaks += dropped
    log(f"done; lines dropped from the outputs for holding a piece of a unit: {leaks}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
