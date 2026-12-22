"""Process-wide LLM request scheduler with RPM, concurrency, spacing, and retry discipline."""

from __future__ import annotations

import random
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

import httpx

RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 502, 503, 504})


class LLMSchedulerError(Exception):
    """Base error raised by LLMScheduler with a safe user-facing message."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class LLMRateLimitError(LLMSchedulerError):
    """Raised when rate-limit protection stops retries or a turn exceeds its time cap."""


class LLMProviderError(LLMSchedulerError):
    """Raised when the upstream LLM provider returns a non-retryable or exhausted error."""


def _parse_retry_after(header_value: str | None) -> float | None:
    if not header_value:
        return None
    raw = header_value.strip()
    try:
        val = float(raw)
        if val >= 0:
            return min(val, 60.0)
    except ValueError:
        return None
    return None


class LLMScheduler:
    """Thread-safe, process-wide LLM scheduler enforcing:

    - at most ``max_rpm`` requests per 60-second sliding window
    - at most 1 concurrent in-flight request
    - at least ``min_interval_seconds`` between request starts
    - retries ONLY on 429/502/503/504 with exponential backoff + full jitter,
      honoring ``Retry-After``
    - circuit break (stop retrying) after ``max_consecutive_429`` consecutive 429s
    """

    def __init__(
        self,
        *,
        max_rpm: int = 30,
        min_interval_seconds: float = 2.0,
        max_consecutive_429: int = 3,
        max_retries: int = 3,
        base_backoff_seconds: float = 1.0,
        max_backoff_seconds: float = 16.0,
        clock: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
    ) -> None:
        if max_rpm <= 0:
            raise ValueError("max_rpm must be positive")
        if min_interval_seconds < 0:
            raise ValueError("min_interval_seconds must be non-negative")
        self.max_rpm = max_rpm
        self.min_interval_seconds = min_interval_seconds
        self.max_consecutive_429 = max_consecutive_429
        self.max_retries = max_retries
        self.base_backoff_seconds = base_backoff_seconds
        self.max_backoff_seconds = max_backoff_seconds
        self._clock = clock
        self._sleep = sleep_fn
        self._rng = rng or random.Random()

        self._inflight_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._recent_starts: deque[float] = deque()
        self._last_start: float | None = None
        self.consecutive_429: int = 0
        self.total_requests: int = 0
        self.total_retries: int = 0
        self.total_429s: int = 0

    def reset(self) -> None:
        """Reset scheduler counters and timestamps (useful for tests)."""
        with self._state_lock:
            self._recent_starts.clear()
            self._last_start = None
            self.consecutive_429 = 0
            self.total_requests = 0
            self.total_retries = 0
            self.total_429s = 0

    def _compute_wait(self, now: float) -> float:
        wait = 0.0
        cutoff = now - 60.0
        while self._recent_starts and self._recent_starts[0] <= cutoff:
            self._recent_starts.popleft()
        if self._last_start is not None:
            gap_wait = self.min_interval_seconds - (now - self._last_start)
            if gap_wait > wait:
                wait = gap_wait
        if len(self._recent_starts) >= self.max_rpm:
            rpm_wait = (self._recent_starts[0] + 60.0) - now
            if rpm_wait > wait:
                wait = rpm_wait
        return max(0.0, wait)

    def _acquire_slot(self, deadline: float | None) -> None:
        while True:
            with self._state_lock:
                now = self._clock()
                wait = self._compute_wait(now)
                if wait <= 0.0:
                    self._last_start = now
                    self._recent_starts.append(now)
                    self.total_requests += 1
                    return
            if deadline is not None and (self._clock() + wait) > deadline:
                raise LLMRateLimitError(
                    "The assistant is busy and timed out waiting for capacity. Please try again shortly.",
                    status_code=429,
                )
            self._sleep(wait)

    def _compute_backoff(self, attempt: int, retry_after: float | None) -> float:
        if retry_after is not None:
            return retry_after
        cap = min(self.max_backoff_seconds, self.base_backoff_seconds * (2**attempt))
        return self._rng.uniform(0.0, cap)

    def execute(
        self,
        request_fn: Callable[[], httpx.Response] | None = None,
        *,
        request_with_timeout: Callable[[float | None], httpx.Response] | None = None,
        deadline: float | None = None,
        on_status: Callable[[int, int], None] | None = None,
    ) -> httpx.Response:
        """Run a single LLM HTTP request under global pacing and safe retry policy."""
        if request_fn is None and request_with_timeout is None:
            raise ValueError("Either request_fn or request_with_timeout must be provided.")
        if deadline is None:
            acquired = self._inflight_lock.acquire()
        else:
            remaining = deadline - self._clock()
            if remaining <= 0:
                raise LLMRateLimitError(
                    "The assistant reached its time limit for this turn. Please try a simpler request.",
                    status_code=504,
                )
            acquired = self._inflight_lock.acquire(timeout=remaining)
        if not acquired:
            raise LLMRateLimitError(
                "The assistant is busy and timed out waiting for capacity. Please try again shortly.",
                status_code=429,
            )
        try:
            last_status: int | None = None
            for attempt in range(self.max_retries + 1):
                if deadline is not None and self._clock() >= deadline:
                    raise LLMRateLimitError(
                        "The assistant reached its time limit for this turn. Please try a simpler request.",
                        status_code=504,
                    )

                self._acquire_slot(deadline)

                remaining_timeout: float | None = None
                if deadline is not None:
                    remaining_timeout = deadline - self._clock()
                    if remaining_timeout <= 0:
                        raise LLMRateLimitError(
                            "The assistant reached its time limit for this turn. Please try a simpler request.",
                            status_code=504,
                        )

                try:
                    if request_with_timeout is not None:
                        resp = request_with_timeout(remaining_timeout)
                    else:
                        assert request_fn is not None
                        resp = request_fn()
                except httpx.TimeoutException as exc:
                    if on_status is not None:
                        on_status(504, attempt)
                    raise LLMRateLimitError(
                        "The assistant reached its time limit for this turn. Please try a simpler request.",
                        status_code=504,
                    ) from exc
                except httpx.RequestError as exc:
                    if on_status is not None:
                        on_status(0, attempt)
                    raise LLMProviderError(
                        "Could not reach the assistant model. Please try again shortly.",
                        status_code=None,
                    ) from exc

                status = resp.status_code
                last_status = status
                if on_status is not None:
                    on_status(status, attempt)

                if status < 400:
                    with self._state_lock:
                        self.consecutive_429 = 0
                    return resp

                if status == 429:
                    with self._state_lock:
                        self.total_429s += 1
                        self.consecutive_429 += 1
                        streak = self.consecutive_429
                    if streak >= self.max_consecutive_429:
                        raise LLMRateLimitError(
                            "Genie is temporarily rate-limited by the AI provider. Please try again in a minute.",
                            status_code=429,
                        )
                else:
                    with self._state_lock:
                        self.consecutive_429 = 0

                if status in RETRYABLE_STATUS_CODES and attempt < self.max_retries:
                    retry_after = _parse_retry_after(resp.headers.get("Retry-After"))
                    delay = self._compute_backoff(attempt, retry_after)
                    if deadline is not None and (self._clock() + delay) > deadline:
                        raise LLMRateLimitError(
                            "The assistant is temporarily rate-limited and ran out of time for this turn. Please try again shortly.",
                            status_code=status,
                        )
                    with self._state_lock:
                        self.total_retries += 1
                    self._sleep(delay)
                    continue

                if status == 429:
                    raise LLMRateLimitError(
                        "Genie is temporarily rate-limited by the AI provider. Please try again shortly.",
                        status_code=429,
                    )
                raise LLMProviderError(
                    "The assistant model is temporarily unavailable. Please try again shortly.",
                    status_code=status,
                )

            raise LLMProviderError(
                "The assistant model is temporarily unavailable. Please try again shortly.",
                status_code=last_status,
            )
        finally:
            self._inflight_lock.release()


default_llm_scheduler = LLMScheduler()
