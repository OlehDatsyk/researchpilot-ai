"""Small in-process sliding-window rate limiter.

Suitable for a single application instance. When running several instances
behind a load balancer, limits apply per instance (documented in SECURITY.md).
"""

from __future__ import annotations

import threading
import time
from collections import deque

from fastapi import HTTPException, Request, status


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._last_sweep = time.monotonic()

    def hit(self, key: str, limit: int, window_seconds: float) -> tuple[bool, float]:
        """Register a hit. Returns (allowed, retry_after_seconds)."""
        now = time.monotonic()
        with self._lock:
            if now - self._last_sweep > 300:
                self._sweep(now, window_seconds)
            bucket = self._hits.setdefault(key, deque())
            while bucket and now - bucket[0] >= window_seconds:
                bucket.popleft()
            if len(bucket) >= limit:
                return False, max(0.0, window_seconds - (now - bucket[0]))
            bucket.append(now)
            return True, 0.0

    def _sweep(self, now: float, window_seconds: float) -> None:
        stale = [k for k, b in self._hits.items() if not b or now - b[-1] >= max(window_seconds, 3600)]
        for key in stale:
            del self._hits[key]
        self._last_sweep = now

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = SlidingWindowLimiter()


def client_ip(request: Request) -> str:
    # Render and most PaaS proxies set X-Forwarded-For; uvicorn is started with
    # --proxy-headers so request.client already reflects the forwarded address.
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def enforce(key: str, limit: int, window_seconds: float = 60.0) -> None:
    allowed, retry_after = limiter.hit(key, limit, window_seconds)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please wait and try again.",
            headers={"Retry-After": str(int(retry_after) + 1)},
        )
