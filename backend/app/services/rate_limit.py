"""Thread-safe in-memory sliding-window rate limiter."""

from __future__ import annotations

import math
import threading
import time
from collections import deque

from fastapi import HTTPException, Request, status

from backend.app.config import settings


class SlidingWindowRateLimiter:
    """In-memory sliding-window rate limiter keyed by an arbitrary string (e.g., client IP)."""

    def __init__(self, limit: int, window_seconds: int) -> None:
        if limit <= 0:
            raise ValueError("limit must be positive")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")
        self.limit = limit
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, timestamps: deque[float], cutoff: float) -> None:
        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()

    def check(self, key: str) -> tuple[bool, int]:
        """Record a request if allowed. Returns (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - self.window_seconds

        with self._lock:
            timestamps = self._hits.get(key)
            if timestamps is None:
                timestamps = deque()
                self._hits[key] = timestamps
            else:
                self._prune(timestamps, cutoff)

            if len(timestamps) >= self.limit:
                retry_after = max(1, math.ceil(timestamps[0] + self.window_seconds - now))
                return False, retry_after

            timestamps.append(now)
            return True, 0

    def enforce(self, key: str) -> None:
        """Raise HTTP 429 if the key has exceeded its rate limit."""
        allowed, retry_after = self.check(key)
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please try again later.",
                headers={"Retry-After": str(retry_after)},
            )

    def reset(self) -> None:
        """Clear all recorded hits (useful for tests)."""
        with self._lock:
            self._hits.clear()


eval_token_limiter = SlidingWindowRateLimiter(
    limit=settings.eval_token_rate_limit,
    window_seconds=settings.eval_token_window_seconds,
)


def get_client_ip(request: Request) -> str:
    """Extract client IP address from a FastAPI request."""
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for:
        first_ip = forwarded_for.split(",", 1)[0].strip()
        if first_ip:
            return first_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"
