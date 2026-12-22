"""Thread-safe in-memory sliding-window rate limiter."""

from __future__ import annotations

import ipaddress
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

chat_user_limiter = SlidingWindowRateLimiter(
    limit=settings.chat_rate_limit_per_minute,
    window_seconds=60,
)


def _parse_trusted_networks(raw_cidrs: str) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    nets: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for part in (raw_cidrs or "").split(","):
        cleaned = part.strip()
        if not cleaned:
            continue
        try:
            nets.append(ipaddress.ip_network(cleaned, strict=False))
        except ValueError:
            continue
    return nets


def _ip_in_networks(
    ip_str: str,
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network],
) -> bool:
    if not networks:
        return False
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return any(addr in net for net in networks)


def get_client_ip(request: Request) -> str:
    """Extract client IP without blindly trusting client-supplied X-Forwarded-For.

    Only honors ``X-Forwarded-For`` when ``TRUST_PROXY_HEADERS=true`` or when
    the immediate peer address belongs to ``TRUSTED_PROXY_CIDRS``. Walks hops
    right-to-left and returns the first untrusted address so a client cannot
    spoof the leftmost entry.
    """
    peer = request.client.host if (request.client and request.client.host) else "unknown"
    trusted_nets = _parse_trusted_networks(settings.trusted_proxy_cidrs)
    trust_xff = bool(settings.trust_proxy_headers) or _ip_in_networks(peer, trusted_nets)

    if trust_xff:
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            hops = [h.strip() for h in forwarded_for.split(",") if h.strip()]
            # Walk right-to-left skipping known trusted proxy hops.
            for hop in reversed(hops):
                if not trusted_nets or not _ip_in_networks(hop, trusted_nets):
                    return hop
            if hops:
                return hops[0]

    return peer
