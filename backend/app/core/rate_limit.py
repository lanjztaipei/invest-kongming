"""In-memory sliding-window rate limiter with clock injection and bounded memory."""

from __future__ import annotations

import math
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from starlette.requests import Request

from app.core.errors import RateLimitExceededError
from app.providers.base import Clock

DEFAULT_MAX_TRACKED_KEYS: Final[int] = 10_000


@dataclass(frozen=True)
class RateLimitDecision:
    """Result of a single rate-limit evaluation."""

    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


def get_client_ip(request: Request) -> str:
    """Extract the client IP from request.client (populated by Uvicorn proxy headers)."""
    if request.client is not None and request.client.host:
        return request.client.host
    return "unknown"


class SlidingWindowRateLimiter:
    """Thread-safe, memory-bounded sliding-window rate limiter keyed by (bucket, client_key)."""

    def __init__(
        self,
        *,
        clock: Clock,
        window_seconds: int,
        max_tracked_keys: int = DEFAULT_MAX_TRACKED_KEYS,
    ) -> None:
        if window_seconds < 1:
            raise ValueError("window_seconds must be >= 1")
        if max_tracked_keys < 1:
            raise ValueError("max_tracked_keys must be >= 1")
        self._clock = clock
        self._window = timedelta(seconds=window_seconds)
        self._max_tracked_keys = max_tracked_keys
        self._lock = threading.Lock()
        self._entries: dict[tuple[str, str], deque[datetime]] = {}

    def _prune_stale_locked(self, cutoff: datetime) -> None:
        stale_keys: list[tuple[str, str]] = []
        for entry_key, timestamps in self._entries.items():
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()
            if not timestamps:
                stale_keys.append(entry_key)
        for entry_key in stale_keys:
            del self._entries[entry_key]

    def _ensure_capacity_locked(self, cutoff: datetime) -> None:
        if len(self._entries) < self._max_tracked_keys:
            return
        self._prune_stale_locked(cutoff)
        while len(self._entries) >= self._max_tracked_keys:
            oldest_key = min(self._entries.items(), key=lambda item: item[1][-1])[0]
            del self._entries[oldest_key]

    def check(self, bucket: str, key: str, *, limit: int) -> RateLimitDecision:
        """Record an event if under limit and return the resulting RateLimitDecision."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        now = self._clock.now()
        cutoff = now - self._window
        entry_key = (bucket, key)

        with self._lock:
            timestamps = self._entries.get(entry_key)
            if timestamps is not None:
                while timestamps and timestamps[0] <= cutoff:
                    timestamps.popleft()
                if not timestamps:
                    del self._entries[entry_key]
                    timestamps = None

            if timestamps is not None and len(timestamps) >= limit:
                oldest = timestamps[0]
                wait_seconds = (oldest + self._window - now).total_seconds()
                retry_after = max(1, math.ceil(wait_seconds))
                return RateLimitDecision(
                    allowed=False,
                    limit=limit,
                    remaining=0,
                    retry_after_seconds=retry_after,
                )

            if timestamps is None:
                self._ensure_capacity_locked(cutoff)
                timestamps = deque()
                self._entries[entry_key] = timestamps

            timestamps.append(now)
            return RateLimitDecision(
                allowed=True,
                limit=limit,
                remaining=max(0, limit - len(timestamps)),
                retry_after_seconds=0,
            )

    def enforce(
        self,
        bucket: str,
        key: str,
        *,
        limit: int,
        message: str = "請求過於頻繁，請稍後再試",
    ) -> RateLimitDecision:
        """Check the rate limit and raise RateLimitExceededError when exceeded."""
        decision = self.check(bucket, key, limit=limit)
        if not decision.allowed:
            raise RateLimitExceededError(
                message,
                retry_after_seconds=decision.retry_after_seconds,
            )
        return decision
