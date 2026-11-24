"""The Kaggle tagging kernel (kaggle/tag/kernel.py), run here on invented works with a fake
server, a fake download and reliacode's FakeBackend: no network, no GPU."""

import base64
import importlib.util
import json
import re

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import reliacode

from commatlas.codebook import DEFAULT_CODEBOOK, load
from test_codebook import ROOT

KERNEL = ROOT / "kaggle" / "tag" / "kernel.py"
BUILD = ROOT / "kaggle" / "tag" / "build.py"


def _module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def kernel(tmp_path, monkeypatch):
    module = _module(KERNEL, "commatlas_kernel")
    monkeypatch.setattr(module, "WORK", tmp_path / "working")
    monkeypatch.setattr(module, "TMP", tmp_path / "tmp")
    return module


def test_the_tracked_kernel_holds_code_only():
    source = KERNEL.read_text(encoding="utf-8")
    assert source.count('PAYLOAD = "@@PAYLOAD@@"') == 1
    build = _module(BUILD, "commatlas_kernel_build")
    assert all(title.startswith("Invented:") for _, title, _ in build.INVENTED)
    longest = build.longest_unit()
    assert longest["fits"] and longest["context_tokens"] == 16384
    assert longest["largest_call_tokens_bound_qwen3"] < 16384 - 64


def test_the_payload_round_trips(kernel, tmp_path):
    config = {"files": {"a.txt": base64.b64encode(b"hello").decode()}, "job": "t"}
    payload = base64.b64encode(json.dumps(config).encode()).decode()
    decoded = kernel.decode(payload)
    paths = kernel.unpack(decoded, tmp_path / "p")
    assert paths["a.txt"].read_bytes() == b"hello" and decoded["job"] == "t"


def test_a_log_line_holding_a_piece_of_a_unit_is_dropped(kernel):
    text = "one two three four five six seven eight nine ten eleven twelve"
    pieces = kernel.fragments([text])
    lines = ["INFO server ready", f"WARNING prompt: {text[:60]}", "INFO 12 requests"]
    kept, dropped = kernel.redact(lines, pieces)
    assert kept == ["INFO server ready", "INFO 12 requests"] and dropped == 1


class _Process:
    def poll(self):
        return None


def test_a_model_runs_on_the_first_server_variant_that_starts(kernel, tmp_path):
    codebook = load(ROOT / DEFAULT_CODEBOOK)
    staging = tmp_path / "staging"
    staging.mkdir()
    rows = [
        {"id": "X01", "title": "Invented: one", "abstract": "An invented abstract about news."},
        {"id": "X02", "title": "Invented: two", "abstract": "Another invented abstract."},
    ]
    pq.write_table(pa.Table.from_pylist(rows), staging / "units.parquet")
    (staging / "ids.txt").write_text("X01\nX02\n", encoding="utf-8")
    files = {
        "units.parquet": staging / "units.parquet",
        "ids.txt": staging / "ids.txt",
        "codebook.yaml": ROOT / DEFAULT_CODEBOOK,
    }
    codes = {v.name: v.codes for v in codebook.variables}

    def answer(messages):
        name = re.search(r"^Variable: (\w+)", messages[0]["content"], re.M).group(1)
        return json.dumps({"code": codes[name][0]})

    started = []

    def start(model_dir, served, args, port, log_path):
        started.append(args)
        log_path.write_text("INFO starting\n", encoding="utf-8")
        return _Process()

    spec = {
        "run_id": "smoke-test",
        "base_model": "Qwen/Qwen3-4B-Instruct-2507",
        "license": "apache-2.0",
        "variants": [
            {"repo": "org/model", "revision": "a" * 40, "args": ["--v1"]},
            {"repo": "org/model", "revision": "a" * 40, "args": ["--v2"]},
        ],
    }
    config = {
        "seed": 0,
        "max_tokens": 64,
        "part_size": 200,
        "context_tokens": 16384,
        "workers": 4,
        "call_limit": 100,
        "selection": "smoke:invented",
        "kernel": "owner/commatlas-tag-smoke",
        "longest_unit": {"fits": True},
    }
    texts = [f"{r['title']} {r['abstract']}" for r in rows]
    result = kernel.run_model(
        spec,
        config,
        files,
        staging / "units.parquet",
        kernel.fragments(texts, words=3),
        {"vllm_version": "0.34.0", "gpus": []},
        start=start,
        ready=lambda process, port: len(started) == 2,  # the first variant fails to start
        stop=lambda process: None,
        fetch=lambda repo, revision, into: {"seconds": 0, "gigabytes": 0.0},
        backend_factory=lambda settings: reliacode.FakeBackend(answer, model=settings.model),
        count_tokens=lambda messages: sum(len(m["content"].split()) for m in messages),
    )
    assert result["ran"] and result["variant"] == 2
    assert [a["started"] for a in result["attempts"]] == [False, True]
    run = result["result"]
    assert run["codes_done"] == run["codes_total"] == 2 * len(codebook.variables)
    assert run["refused"] == 0 and run["missing"] == 0 and run["stopped"] is None
    manifest = json.loads(
        (kernel.WORK / "runs" / "smoke-test" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["server"]["vllm_version"] == "0.34.0" and manifest["model_revision"] == "a" * 40
    for path in kernel.WORK.rglob("*"):
        if path.is_file() and path.suffix != ".parquet":
            assert "Invented" not in path.read_text(encoding="utf-8")
