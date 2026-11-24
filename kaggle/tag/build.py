"""Build the Kaggle tagging kernel, or the private dataset of texts, in kaggle/tag/build/.

    uv run python kaggle/tag/build.py smoke     # invented works only; both open models
    uv run python kaggle/tag/build.py pilot     # the 29 pilot ids; texts from the dataset
    uv run python kaggle/tag/build.py dataset   # the 323 pilot and gold works' texts

Everything written goes to kaggle/tag/build/<job>/ (gitignored): the kernel with its payload
(the commatlas and reliacode wheels, the codebook, the ids, the settings) and its
kernel-metadata.json (private, GPU, internet for vLLM and the weights only), or the dataset's
units.parquet and dataset-metadata.json. The tracked files hold code only. Nothing here is
pushed or uploaded; that is done by hand with the kaggle CLI (see README.md).
"""

from __future__ import annotations

import base64
import csv
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
BUILD = HERE / "build"
OWNER = "obadakraishan"
DATASET = f"{OWNER}/commatlas-pilot-gold-texts"
RELIACODE = Path.home() / "research" / "reliacode"
RELIACODE_COMMIT = "60410f5e66993eab5de986f812dc679e88ce5c22"
VLLM_VERSION = "0.34.0"
CONTEXT_TOKENS = 16_384
MAX_TOKENS = 64
SEED = 0

COMMON = ["--dtype", "half", "--max-model-len", str(CONTEXT_TOKENS), "--enable-prefix-caching"]
COMMON += ["--seed", str(SEED)]
MODELS = {
    "qwen3-4b": {
        "base_model": "Qwen/Qwen3-4B-Instruct-2507",
        "license": "apache-2.0",
        "variants": [
            {
                "repo": "Qwen/Qwen3-4B-Instruct-2507",
                "revision": "cdbee75f17c01a7cc42f958dc650907174af0554",
                "quantization": None,
                "args": [*COMMON, "--data-parallel-size", "2", "--gpu-memory-utilization", "0.90"],
            },
            {
                "repo": "Qwen/Qwen3-4B-Instruct-2507",
                "revision": "cdbee75f17c01a7cc42f958dc650907174af0554",
                "quantization": None,
                "args": [
                    *COMMON,
                    "--tensor-parallel-size",
                    "2",
                    "--gpu-memory-utilization",
                    "0.90",
                ],
            },
            {
                "repo": "Qwen/Qwen3-4B-Instruct-2507",
                "revision": "cdbee75f17c01a7cc42f958dc650907174af0554",
                "quantization": None,
                "args": [*COMMON, "--enforce-eager", "--gpu-memory-utilization", "0.90"],
            },
        ],
    },
    "qwen3-30b-a3b": {
        "base_model": "Qwen/Qwen3-30B-A3B-Instruct-2507",
        "license": "apache-2.0",
        "variants": [
            {
                "repo": "JunHowie/Qwen3-30B-A3B-Instruct-2507-GPTQ-Int4",
                "revision": "549c70c676d1b79afb5d435ff8c900c18d9e2483",
                "quantization": "GPTQ 4-bit (third-party build of Qwen's model)",
                "args": [
                    *COMMON,
                    "--tensor-parallel-size",
                    "2",
                    "--gpu-memory-utilization",
                    "0.92",
                ],
            },
            {
                "repo": "JunHowie/Qwen3-30B-A3B-Instruct-2507-GPTQ-Int4",
                "revision": "549c70c676d1b79afb5d435ff8c900c18d9e2483",
                "quantization": "GPTQ 4-bit, vLLM's moe_wna16 kernels (third-party build)",
                "args": [
                    *COMMON,
                    "--tensor-parallel-size",
                    "2",
                    "--quantization",
                    "moe_wna16",
                    "--gpu-memory-utilization",
                    "0.92",
                ],
            },
            {
                "repo": "cyankiwi/Qwen3-30B-A3B-Instruct-2507-AWQ-4bit",
                "revision": "8d3f99eda08b18a8090de5289ff02e6dc51d47e2",
                "quantization": "AWQ 4-bit, compressed-tensors format (third-party build)",
                "args": [
                    *COMMON,
                    "--tensor-parallel-size",
                    "2",
                    "--gpu-memory-utilization",
                    "0.92",
                ],
            },
        ],
    },
}

#: Invented works for the smoke run. No real title or abstract. The last one is far longer than
#: the context, so that the refusal is tested with the model's own tokenizer.
INVENTED = [
    (
        "X01",
        "Invented: framing of a city budget in local television news",
        "This invented study codes 300 local television news stories about a city budget and "
        "finds that conflict frames outnumber economic frames two to one.",
    ),
    (
        "X02",
        "Invented: a survey of parents and children's tablet use",
        "We surveyed 1,200 parents about rules for children's tablet use. Parents who used the "
        "tablet themselves set fewer rules. An invented abstract for a smoke test.",
    ),
    (
        "X03",
        "Invented: an experiment on health warnings with images",
        "In a lab experiment, 240 students saw a health warning with or without an image. The "
        "image raised recall but not intentions. The abstract is invented.",
    ),
    (
        "X04",
        "Invented: a rhetorical reading of a mayor's farewell speech",
        "A close reading of an invented farewell speech shows how a mayor recasts defeat as "
        "service, drawing on the jeremiad and the eulogy.",
    ),
    (
        "X05",
        "Invented: interviews with newsroom data journalists",
        "Interviews with 25 invented data journalists show how they negotiate with editors over "
        "charts, deadlines and the meaning of accuracy.",
    ),
    (
        "X06",
        "Invented: a computational study of hashtags in a protest",
        "Using topic models on 2 million invented posts, we trace how a protest hashtag moved "
        "from grievance to celebration over six weeks.",
    ),
    (
        "X07",
        "Invented: a theory of attention markets",
        "This invented essay proposes a theory of attention as a market with two prices and "
        "discusses what it implies for platform regulation.",
    ),
    (
        "X08",
        "Invented: a very long abstract for the context test",
        " ".join(
            ["This invented sentence repeats to make the unit longer than the context."] * 1500
        ),
    ),
]


def run(command: list[str], cwd: Path | None = None) -> None:
    subprocess.run(command, cwd=cwd, check=True, capture_output=True)


def build_wheels(into: Path) -> dict[str, str]:
    """The commatlas wheel from this tree, and reliacode's from its pinned commit."""
    into.mkdir(parents=True, exist_ok=True)
    run(["uv", "build", "--wheel", "--out-dir", str(into)], cwd=ROOT)
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "reliacode"
        source.mkdir()
        archive = subprocess.run(
            ["git", "-C", str(RELIACODE), "archive", RELIACODE_COMMIT],
            check=True,
            capture_output=True,
        ).stdout
        subprocess.run(["tar", "-x", "-C", str(source)], input=archive, check=True)
        run(["uv", "build", "--wheel", "--out-dir", str(into)], cwd=source)
    wheels = {}
    for path in into.glob("*.whl"):
        key = "commatlas" if path.name.startswith("commatlas-") else "reliacode"
        wheels[key] = path.name
    return wheels


def longest_unit() -> dict[str, object]:
    """The population's longest unit and largest call, measured with Qwen3's tokenizer
    (data/evidence/tagging_token_lengths_2026-11-24.json): counts only."""
    lengths = json.loads(
        (ROOT / "data" / "evidence" / "tagging_token_lengths_2026-11-24.json").read_text()
    )
    qwen = lengths["tokenizers"]["qwen3"]
    user = qwen["sets"]["population"]["user_tokens"]["max"]
    system = max(qwen["system_tokens"].values())
    largest = user + system + qwen["frame_tokens_per_call"]
    return {
        "population_works": lengths["population"],
        "longest_user_message_characters": lengths["user_message_characters"]["max"],
        "longest_user_message_tokens_qwen3": user,
        "largest_system_prompt_tokens_qwen3": system,
        "largest_call_tokens_bound_qwen3": largest,
        "context_tokens": CONTEXT_TOKENS,
        "answer_tokens": MAX_TOKENS,
        "fits": largest + MAX_TOKENS <= CONTEXT_TOKENS,
        "source": "data/evidence/tagging_token_lengths_2026-11-24.json",
    }


def invented_units(path: Path) -> list[str]:
    import pyarrow as pa
    import pyarrow.parquet as pq

    rows = [{"id": w, "title": t, "abstract": a} for w, t, a in INVENTED]
    pq.write_table(pa.Table.from_pylist(rows), path)
    return [w for w, _, _ in INVENTED]


def pilot_ids() -> list[str]:
    sys.path.insert(0, str(ROOT / "src"))
    from commatlas.tagging import select_ids

    design = list(csv.DictReader((ROOT / "data" / "gold" / "samples_v2.csv").open()))
    return select_ids("pilot", ROOT / "data" / "interim" / "works.parquet", design=design)


def gold_ids() -> list[str]:
    rows = csv.DictReader((ROOT / "data" / "interim" / "gold" / "gold_v2_agreed.csv").open())
    return sorted({r["unit"] for r in rows})


def kernel(job: str) -> Path:
    out = BUILD / job
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    staging = out / "staging"
    wheels = build_wheels(staging)
    files = {name: staging / name for name in wheels.values()}
    files["codebook.yaml"] = ROOT / "codebooks" / "commatlas_v0.yaml"
    if job == "smoke":
        ids = invented_units(staging / "units.parquet")
        files["units.parquet"] = staging / "units.parquet"
        selection, sources, models, workers, limit = "smoke:invented", [], list(MODELS), 16, 600
    elif job == "pilot":
        ids = pilot_ids()
        selection, sources, models, workers, limit = "pilot", [DATASET], list(MODELS), 32, 1200
    else:
        raise SystemExit(f"unknown job {job}")
    (staging / "ids.txt").write_text("\n".join(ids) + "\n", encoding="utf-8")
    files["ids.txt"] = staging / "ids.txt"
    slug = f"commatlas-tag-{job}"
    config = {
        "job": job,
        "kernel": f"{OWNER}/{slug}",
        "vllm_version": VLLM_VERSION,
        "context_tokens": CONTEXT_TOKENS,
        "max_tokens": MAX_TOKENS,
        "seed": SEED,
        "workers": workers,
        "part_size": 200,
        "call_limit": limit,
        "selection": selection,
        "longest_unit": longest_unit(),
        "wheels": wheels,
        "models": [{"run_id": f"{job}-{name}", **MODELS[name]} for name in models],
        "files": {
            name: base64.b64encode(path.read_bytes()).decode("ascii")
            for name, path in files.items()
        },
    }
    payload = base64.b64encode(json.dumps(config).encode("utf-8")).decode("ascii")
    source = (HERE / "kernel.py").read_text(encoding="utf-8")
    assert source.count('PAYLOAD = "@@PAYLOAD@@"') == 1
    (out / "kernel.py").write_text(source.replace("@@PAYLOAD@@", payload), encoding="utf-8")
    metadata = {
        "id": f"{OWNER}/{slug}",
        "title": slug,
        "code_file": "kernel.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": True,
        "enable_gpu": True,
        "enable_tpu": False,
        "enable_internet": True,
        "dataset_sources": sources,
        "competition_sources": [],
        "kernel_sources": [],
        "model_sources": [],
    }
    (out / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    shutil.rmtree(staging)
    print(f"{out}: kernel.py ({len(payload) // 1024} KB payload), {len(ids)} ids, models {models}")
    return out


def dataset() -> Path:
    """The private dataset: ids, titles and abstracts of the 29 pilot and 294 gold works."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    sys.path.insert(0, str(ROOT / "src"))
    from commatlas.tagging import population_ids

    table = ROOT / "data" / "interim" / "works.parquet"
    ids = sorted(set(pilot_ids()) | set(gold_ids()))
    outside = set(ids) - set(population_ids(table))
    if outside or len(ids) != 323:
        raise SystemExit(f"{len(ids)} works, {len(outside)} outside the population: stopping")
    t = pq.read_table(table, columns=["id", "title", "abstract"])
    keep = set(ids)
    rows = [r for r in t.to_pylist() if r["id"] in keep]
    out = BUILD / "dataset"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(sorted(rows, key=lambda r: r["id"])), out / "units.parquet")
    metadata = {
        "title": "commatlas-pilot-gold-texts",
        "id": DATASET,
        "licenses": [{"name": "other"}],
    }
    (out / "dataset-metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    print(f"{out}: units.parquet with {len(rows)} works (ids, titles, abstracts)")
    return out


if __name__ == "__main__":
    job = sys.argv[1] if len(sys.argv) > 1 else "smoke"
    dataset() if job == "dataset" else kernel(job)
