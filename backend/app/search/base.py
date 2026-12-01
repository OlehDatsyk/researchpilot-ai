"""Provider-independent search interface."""

from __future__ import annotations

import logging
import random
import re
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class SearchProviderError(Exception):
    def __init__(self, message: str, *, kind: str = "error", retryable: bool = False) -> None:
        super().__init__(message)
        self.kind = kind  # auth | rate_limit | timeout | bad_response | unavailable | error
        self.retryable = retryable


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str
    rank: int
    published_date: str | None = None  # ISO date as reported by the provider (unconfirmed)
    publisher: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_MONTHS = "%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y", "%Y-%m-%d"


def parse_provider_date(value: Any) -> str | None:
    """Parse an absolute date reported by a provider. Relative dates ("3 days ago") return None
    because converting them would require guessing."""
    if not value or not isinstance(value, str):
        return None
    value = value.strip()
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", value)
    parsed: date | None = None
    if match:
        try:
            parsed = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            parsed = None
    else:
        for fmt in _MONTHS:
            try:
                parsed = datetime.strptime(value, fmt).date()
                break
            except ValueError:
                continue
    if parsed is None or parsed.year < 1900 or parsed > date.today():
        return None
    return parsed.isoformat()


class _RateLimiter:
    def __init__(self, per_second: float) -> None:
        self.interval = 1.0 / per_second if per_second > 0 else 0.0
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        if self.interval <= 0:
            return
        with self._lock:
            now = time.monotonic()
            delay = self._next - now
            self._next = max(now, self._next) + self.interval
        if delay > 0:
            time.sleep(delay)


class SearchProvider(ABC):
    name: str = "base"
    label: str = "Search provider"

    def __init__(
        self,
        api_key: str,
        *,
        timeout: float = 20.0,
        requests_per_second: float = 1.0,
        max_retries: int = 2,
        transport: httpx.BaseTransport | None = None,
        sleep: Any = time.sleep,
    ) -> None:
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.transport = transport
        self._limiter = _RateLimiter(requests_per_second)
        self._sleep = sleep

    def search(self, query: str, count: int = 8) -> list[SearchResult]:
        query = query.strip()[:400]
        if not query:
            return []
        attempt = 0
        while True:
            attempt += 1
            self._limiter.wait()
            try:
                with httpx.Client(timeout=self.timeout, transport=self.transport, trust_env=False) as client:
                    response = self._send(client, query, count)
                return self._handle(response, count)
            except httpx.TimeoutException as exc:
                error = SearchProviderError("Search request timed out", kind="timeout", retryable=True)
                error.__cause__ = exc
            except httpx.HTTPError as exc:
                error = SearchProviderError(
                    f"Could not reach search provider ({type(exc).__name__})",
                    kind="unavailable",
                    retryable=True,
                )
                error.__cause__ = exc
            except SearchProviderError as exc:
                error = exc
            if not error.retryable or attempt > self.max_retries:
                raise error
            backoff = min(8.0, 0.5 * 2 ** (attempt - 1)) + random.uniform(0, 0.25)  # noqa: S311  # nosec B311 - retry jitter, not security
            logger.info("search retry %s after %s (%s)", attempt, error.kind, self.name)
            self._sleep(backoff)

    def _handle(self, response: httpx.Response, count: int) -> list[SearchResult]:
        if response.status_code in (401, 403):
            raise SearchProviderError("Search provider rejected the API key", kind="auth")
        if response.status_code == 429:
            raise SearchProviderError("Search provider rate limit reached", kind="rate_limit", retryable=True)
        if response.status_code >= 500:
            raise SearchProviderError(
                f"Search provider error (HTTP {response.status_code})", kind="unavailable", retryable=True
            )
        if response.status_code >= 400:
            raise SearchProviderError(f"Search request rejected (HTTP {response.status_code})", kind="error")
        try:
            data = response.json()
        except ValueError as exc:
            raise SearchProviderError("Search provider returned invalid JSON", kind="bad_response") from exc
        if not isinstance(data, dict):
            raise SearchProviderError("Search provider returned an unexpected payload", kind="bad_response")
        results = self._parse(data)
        clean: list[SearchResult] = []
        for r in results:
            if not r.url or not r.title:
                continue
            clean.append(r)
        return clean[:count]

    @abstractmethod
    def _send(self, client: httpx.Client, query: str, count: int) -> httpx.Response: ...

    @abstractmethod
    def _parse(self, data: dict[str, Any]) -> list[SearchResult]: ...


def text_of(value: Any, limit: int = 2000) -> str:
    if not isinstance(value, str):
        return ""
    value = re.sub(r"<[^>]{0,200}>", "", value)  # providers sometimes include <strong> highlights
    return re.sub(r"\s+", " ", value).strip()[:limit]
