"""The HTTP client: every OpenAlex request goes through ``OpenAlexClient.get_json``.

Why not pyalex's own paginator: pyalex hides the response headers that carry the cost of each
call, and its urllib3 retry honours ``Retry-After`` without a cap, so a daily-budget 429 could
sleep until midnight. CommAtlas builds queries with pyalex and sends them here. The client
does five things:

- It sends the key as ``Authorization: Bearer``, never in a URL.
- It logs every response, including errors and retries, to the usage log.
- It stops *before* a request when the day's logged cost (UTC), or the spend the server
  reports for the day, would pass the cap.
- It retries a per-second 429, 5xx and network errors with capped exponential backoff.
- It stops at once on a daily-budget 429 or a "plan upgrade required" 429.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

import requests

from commatlas.config import user_agent
from commatlas.usage import (
    DEFAULT_DAILY_CAP_USD,
    UsageLog,
    UsageRecord,
    build_record,
    credits_to_usd,
    redact_url,
    usd_to_credits,
    utc_now,
)

RETRY_STATUSES = frozenset({500, 502, 503, 504})


class OpenAlexError(RuntimeError):
    """A request failed. Messages carry the redacted URL and the server's message, never a key."""


class StopHarvest(OpenAlexError):
    """A deliberate stop: no further requests should be made today."""


class BudgetStop(StopHarvest):
    """CommAtlas's own daily cap would be passed by the next request."""


class BudgetExhausted(StopHarvest):
    """OpenAlex says the daily budget is used up (or the call costs more than is left)."""


class PlanRequired(StopHarvest):
    """OpenAlex refused a filter that needs a paid plan (the sync filters)."""


class RetriesExhausted(OpenAlexError):
    """A transient error persisted through every retry."""


class HTTPStatusError(OpenAlexError):
    """A non-retryable error status (400, 401, 403, 404 and so on)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _error_text(payload: Any, response: requests.Response) -> str:
    if isinstance(payload, Mapping):
        parts = [str(payload.get(k)) for k in ("error", "code", "message") if payload.get(k)]
        if parts:
            return " | ".join(parts)
    return response.text[:300]


def classify_429(payload: Any, headers: Mapping[str, str], retry_after_max: float) -> str:
    """Return 'plan', 'budget' or 'rate' for a 429 response.

    Anything that looks like a spent budget (an explicit code, Remaining at 0, or a Retry-After
    longer than we are willing to wait) is treated as 'budget', so the safe outcome of a doubt
    is to stop rather than to keep calling.
    """
    text = ""
    if isinstance(payload, Mapping):
        text = " ".join(str(payload.get(k, "")) for k in ("error", "code", "message")).lower()
    if "plan upgrade" in text or "plan_upgrade" in text:
        return "plan"
    budget_words = ("not_enough_credits", "budget", "daily limit", "daily_limit", "insufficient")
    if any(word in text for word in budget_words):
        return "budget"
    if str(headers.get("X-RateLimit-Remaining", "")).strip() == "0":
        return "budget"
    wait = _retry_after_seconds(headers)
    if wait is not None and wait > retry_after_max:
        return "budget"
    return "rate"


def _retry_after_seconds(headers: Mapping[str, str]) -> float | None:
    value = headers.get("Retry-After")
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


class OpenAlexClient:
    """A small, polite, cost-capped OpenAlex HTTP client."""

    def __init__(
        self,
        api_key: str,
        usage_log: UsageLog,
        *,
        run_id: str,
        cap_usd: float = DEFAULT_DAILY_CAP_USD,
        max_retries: int = 5,
        backoff_base: float = 1.0,
        backoff_max: float = 60.0,
        retry_after_max: float = 300.0,
        timeout: float = 30.0,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] = utc_now,
        monotonic: Callable[[], float] = time.monotonic,
        jitter: Callable[[], float] = random.random,
    ):
        if not api_key:
            raise ValueError("api_key is empty")
        self.usage = usage_log
        self.run_id = run_id
        self.cap_credits = usd_to_credits(cap_usd)
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.backoff_max = backoff_max
        self.retry_after_max = retry_after_max
        self.timeout = timeout
        self._sleep = sleep
        self._clock = clock
        self._monotonic = monotonic
        self._jitter = jitter
        self._server_used: tuple[str, int] | None = None  # (UTC day, credits used per headers)
        self.session = session or requests.Session()
        self.session.headers.update(
            {
                "Authorization": f"Bearer {api_key}",
                "User-Agent": user_agent(),
                "Accept": "application/json",
            }
        )

    # -- budget ------------------------------------------------------------------------------

    def credits_today(self) -> int:
        """The larger of the day's logged credits and the server-reported credits used today."""
        day = self._clock().strftime("%Y-%m-%d")
        logged = self.usage.credits_on(day)
        server = self._server_used[1] if self._server_used and self._server_used[0] == day else 0
        return max(logged, server)

    def check_budget(self, next_credits: int = 1) -> None:
        """Raise BudgetStop if a request costing ``next_credits`` would pass the cap."""
        used = self.credits_today()
        if used + next_credits > self.cap_credits:
            raise BudgetStop(
                f"stopping: today's OpenAlex spend is ${credits_to_usd(used):.4f} (UTC day), and "
                f"the next call would pass the ${credits_to_usd(self.cap_credits):.2f} cap"
            )

    def _note_server_usage(self, record: UsageRecord) -> None:
        try:
            used = int(float(record.daily_limit)) - int(float(record.remaining))
        except ValueError:
            return
        if used >= 0:
            self._server_used = (record.date_utc, used)

    # -- requests ----------------------------------------------------------------------------

    def _backoff(self, attempt: int) -> float:
        delay = min(self.backoff_max, self.backoff_base * 2 ** (attempt - 1))
        return delay * (0.5 + 0.5 * self._jitter())

    def get_json(
        self, url: str, *, purpose: str, expected_credits: int = 1, log_url: str | None = None
    ) -> tuple[dict[str, Any], UsageRecord]:
        """GET a URL and return (JSON body, usage row). Raises an OpenAlexError subclass.

        ``log_url`` is what the usage log and the messages show instead of the URL, for a
        lookup whose URL names a work (the tracked log holds no work id)."""
        shown = redact_url(log_url or url)
        last_problem = ""
        for attempt in range(1, self.max_retries + 2):
            self.check_budget(expected_credits)
            started = self._monotonic()
            try:
                response = self.session.get(url, timeout=self.timeout)
            except (requests.Timeout, requests.ConnectionError) as exc:
                record = build_record(
                    url=log_url or url,
                    status=None,
                    headers={},
                    payload=None,
                    run_id=self.run_id,
                    purpose=purpose,
                    attempt=attempt,
                    elapsed_s=self._monotonic() - started,
                    now=self._clock(),
                )
                self.usage.append(record)
                last_problem = type(exc).__name__
                wait = self._backoff(attempt)
            else:
                try:
                    payload: Any = response.json()
                except ValueError:
                    payload = None
                record = build_record(
                    url=log_url or url,
                    status=response.status_code,
                    headers=response.headers,
                    payload=payload if isinstance(payload, Mapping) else None,
                    run_id=self.run_id,
                    purpose=purpose,
                    attempt=attempt,
                    elapsed_s=self._monotonic() - started,
                    now=self._clock(),
                )
                self.usage.append(record)
                self._note_server_usage(record)
                status = response.status_code

                if status == 200:
                    if not isinstance(payload, dict):
                        raise OpenAlexError(f"{shown}: the response is not a JSON object")
                    return payload, record
                message = _error_text(payload, response)
                if status == 429:
                    kind = classify_429(payload, response.headers, self.retry_after_max)
                    if kind == "plan":
                        raise PlanRequired(f"{shown}: {message}")
                    if kind == "budget":
                        raise BudgetExhausted(f"{shown}: {message}")
                    retry_after = _retry_after_seconds(response.headers)
                    wait = retry_after if retry_after is not None else self._backoff(attempt)
                elif status in RETRY_STATUSES:
                    wait = self._backoff(attempt)
                else:
                    raise HTTPStatusError(status, f"{shown}: HTTP {status}: {message}")
                last_problem = f"HTTP {status}"

            if attempt > self.max_retries:
                break
            self._sleep(wait)
        raise RetriesExhausted(f"{shown}: {last_problem} after {self.max_retries} retries")
