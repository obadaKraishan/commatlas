"""Shared test fixtures. Tests never reach the network: every HTTP call is mocked with
``responses``, and ``socket.connect`` is blocked so an unmocked call fails loudly."""

from __future__ import annotations

import socket
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
import responses

from commatlas.client import OpenAlexClient
from commatlas.usage import UsageLog

FAKE_KEY = "test-key-" + "0" * 16  # not a real key
NOW = datetime(2026, 11, 11, 12, 0, 0, tzinfo=timezone.utc)
HEADERS_OK = {
    "X-RateLimit-Limit": "10000",
    "X-RateLimit-Remaining": "9999",
    "X-RateLimit-Credits-Used": "1",
    "X-RateLimit-Reset": "43200",
}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("network access is blocked in tests")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No test sees the real key, secrets file, contact or data directory."""
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    monkeypatch.delenv("COMMATLAS_CONTACT", raising=False)
    monkeypatch.setenv("COMMATLAS_SECRETS_FILE", str(tmp_path / "no-secrets.env"))
    monkeypatch.setenv("COMMATLAS_DATA_DIR", str(tmp_path / "data"))


#: The commit every test's build runs from (a fake): tests never depend on the working tree.
FAKE_COMMIT = "0123456789abcdef" * 2 + "01234567"


@pytest.fixture(autouse=True)
def _committed_code(monkeypatch: pytest.MonkeyPatch) -> None:
    """Builds run from a fake clean commit; tests/test_pack.py checks the real
    ``source_commit`` on a git repository of its own."""
    from commatlas import pack

    monkeypatch.setattr(pack, "source_commit", lambda root=None: FAKE_COMMIT)


@pytest.fixture
def mocked() -> Any:
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        yield rsps


class Sleeper:
    def __init__(self) -> None:
        self.waits: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


@pytest.fixture
def sleeper() -> Sleeper:
    return Sleeper()


@pytest.fixture
def make_client(tmp_path: Path, sleeper: Sleeper) -> Callable[..., OpenAlexClient]:
    def factory(clock: datetime = NOW, **kwargs: Any) -> OpenAlexClient:
        log = kwargs.pop("usage_log", None) or UsageLog(tmp_path / "data" / "usage_log.csv")
        return OpenAlexClient(
            FAKE_KEY,
            log,
            run_id="test-run",
            sleep=sleeper,
            clock=lambda: clock,
            jitter=lambda: 1.0,
            **kwargs,
        )

    return factory


def page(results: list[dict[str, Any]], next_cursor: str | None, count: int) -> dict[str, Any]:
    return {
        "meta": {"count": count, "per_page": 100, "next_cursor": next_cursor},
        "results": results,
    }


@pytest.fixture
def mini(tmp_path: Path):
    """The invented internal tables of the release tests (tests/release_data.py)."""
    from release_data import make_mini

    return make_mini(tmp_path)
