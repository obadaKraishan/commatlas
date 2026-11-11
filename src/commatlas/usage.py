"""The usage log: one CSV row per OpenAlex response, and the day's running cost.

OpenAlex prices calls in credits: 1 credit is $0.0001, a list or group-by call costs 1 credit,
a single-record lookup is free, and an error response costs nothing. Each response reports its
cost in the ``X-RateLimit-Credits-Used`` header, and the account's daily budget in
``X-RateLimit-Limit`` and ``X-RateLimit-Remaining``. The budget resets at midnight UTC, so
"the day" here is always the UTC date.
"""

from __future__ import annotations

import csv
import json
import math
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

#: The price of one credit in US dollars (help.openalex.org/access/example-costs).
CREDIT_USD = 0.0001
DEFAULT_DAILY_CAP_USD = 0.80

_API_KEY_PARAM = re.compile(r"(?i)([?&]api_key=)[^&#]*")


def redact_url(url: str) -> str:
    """Remove any api_key value from a URL (a guard: CommAtlas never puts the key in a URL)."""
    return _API_KEY_PARAM.sub(r"\1REDACTED", url)


def usd_to_credits(usd: float) -> int:
    return round(usd / CREDIT_USD)


def credits_to_usd(credits: int) -> float:
    return round(credits * CREDIT_USD, 4)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class UsageRecord:
    """One logged response. Empty strings stand for values the response did not carry."""

    ts_utc: str
    date_utc: str
    run_id: str
    purpose: str
    url: str
    status: str
    attempt: int
    credits_used: int
    cost_usd: str
    cost_source: str
    daily_limit: str
    remaining: str
    reset_s: str
    meta_count: str
    results: str
    meta_cost_raw: str
    elapsed_s: str


COLUMNS = [f.name for f in fields(UsageRecord)]


def _int_or_none(value: Any) -> int | None:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return round(number)


def _meta_cost_fields(meta: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in meta.items() if "cost" in k.lower() or "credit" in k.lower()}


def build_record(
    *,
    url: str,
    status: int | None,
    headers: Mapping[str, str],
    payload: Mapping[str, Any] | None,
    run_id: str,
    purpose: str,
    attempt: int,
    elapsed_s: float,
    now: datetime,
) -> UsageRecord:
    """Turn one HTTP response (or a failed attempt, with status None) into a usage row.

    The cost comes from the ``X-RateLimit-Credits-Used`` header when present, else from
    ``meta.cost_usd`` (OpenAlex reports both). Without either, a successful list response (one
    with a ``meta`` block) is assumed to cost 1 credit, and anything else 0, so that a missing
    header never lets spending go unlogged.
    """
    meta: Mapping[str, Any] = {}
    if isinstance(payload, Mapping) and isinstance(payload.get("meta"), Mapping):
        meta = payload["meta"]

    header_credits = _int_or_none(headers.get("X-RateLimit-Credits-Used"))
    meta_usd = meta.get("cost_usd")
    if header_credits is not None:
        credits, source = header_credits, "header"
    elif isinstance(meta_usd, (int, float)) and not isinstance(meta_usd, bool):
        credits, source = usd_to_credits(float(meta_usd)), "meta"
    elif status == 200 and meta:
        credits, source = 1, "assumed"
    else:
        credits, source = 0, "assumed" if status == 200 else "none"

    results = ""
    if isinstance(payload, Mapping):
        for key in ("results", "group_by"):
            if isinstance(payload.get(key), list):
                results = str(len(payload[key]))
                break

    cost_fields = _meta_cost_fields(meta)
    return UsageRecord(
        ts_utc=now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        date_utc=now.astimezone(timezone.utc).strftime("%Y-%m-%d"),
        run_id=run_id,
        purpose=purpose,
        url=redact_url(url),
        status="" if status is None else str(status),
        attempt=attempt,
        credits_used=credits,
        cost_usd=f"{credits_to_usd(credits):.4f}",
        cost_source=source,
        daily_limit=headers.get("X-RateLimit-Limit", ""),
        remaining=headers.get("X-RateLimit-Remaining", ""),
        reset_s=headers.get("X-RateLimit-Reset", ""),
        meta_count="" if meta.get("count") is None else str(meta.get("count")),
        results=results,
        meta_cost_raw=json.dumps(cost_fields, sort_keys=True) if cost_fields else "",
        elapsed_s=f"{elapsed_s:.3f}",
    )


class UsageLog:
    """Appends usage rows to a CSV file and keeps the current UTC day's credit total."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._day: str | None = None
        self._day_credits = 0

    def _load_day(self, day: str) -> None:
        total = 0
        if self.path.is_file():
            with self.path.open(newline="", encoding="utf-8") as handle:
                for row in csv.DictReader(handle):
                    if row.get("date_utc") == day:
                        total += _int_or_none(row.get("credits_used")) or 0
        self._day, self._day_credits = day, total

    def credits_on(self, day: str) -> int:
        """Credits logged on a UTC date (YYYY-MM-DD)."""
        if self._day != day:
            self._load_day(day)
        return self._day_credits

    def cost_on(self, day: str) -> float:
        return credits_to_usd(self.credits_on(day))

    def append(self, record: UsageRecord) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new_file = not self.path.exists() or self.path.stat().st_size == 0
        with self.path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
            if new_file:
                writer.writeheader()
            writer.writerow(asdict(record))
        if self._day != record.date_utc:
            self._load_day(record.date_utc)
        else:
            self._day_credits += record.credits_used

    def rows(self) -> list[dict[str, str]]:
        if not self.path.is_file():
            return []
        with self.path.open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))
