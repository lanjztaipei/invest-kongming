"""In-memory sliding-window rate limiter with clock injection and bounded memory."""

from __future__ import annotations

import math
import threading
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from starlette.requests import Request

from app.core.errors import RateLimitExceededError
from app.providers.base import Clock

DEFAULT_MAX_TRACKED_KEYS: Final[int] = 10_000
DAILY_WINDOW_SECONDS: Final[int] = 86_400


@dataclass(frozen=True)
class RateLimitDecision:
    """Result of a single rate-limit evaluation."""

    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


@dataclass(frozen=True)
class RateLimitRule:
    """Rule definition for atomic multi-bucket rate-limit enforcement."""

    bucket: str
    limit: int
    window_seconds: int | None = None
    message: str = "請求過於頻繁，請稍後再試"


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
        self._entries: dict[tuple[str, str], tuple[timedelta, deque[datetime]]] = {}

    def _resolve_window(self, window_seconds: int | None) -> timedelta:
        if window_seconds is None:
            return self._window
        if window_seconds < 1:
            raise ValueError("window_seconds must be >= 1")
        return timedelta(seconds=window_seconds)

    def _prune_stale_locked(self, now: datetime) -> None:
        stale_keys: list[tuple[str, str]] = []
        for entry_key, (entry_window, timestamps) in self._entries.items():
            cutoff = now - entry_window
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()
            if not timestamps:
                stale_keys.append(entry_key)
        for entry_key in stale_keys:
            del self._entries[entry_key]

    def _ensure_capacity_locked(self, now: datetime) -> None:
        if len(self._entries) < self._max_tracked_keys:
            return
        self._prune_stale_locked(now)
        while len(self._entries) >= self._max_tracked_keys:
            oldest_key = min(self._entries.items(), key=lambda item: item[1][1][-1])[0]
            del self._entries[oldest_key]

    def _prune_entry_locked(
        self,
        entry_key: tuple[str, str],
        window: timedelta,
        now: datetime,
    ) -> deque[datetime] | None:
        entry = self._entries.get(entry_key)
        if entry is None:
            return None
        _, timestamps = entry
        cutoff = now - window
        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()
        if not timestamps:
            del self._entries[entry_key]
            return None
        self._entries[entry_key] = (window, timestamps)
        return timestamps

    def check(
        self,
        bucket: str,
        key: str,
        *,
        limit: int,
        window_seconds: int | None = None,
    ) -> RateLimitDecision:
        """Record an event if under limit and return the resulting RateLimitDecision."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        window = self._resolve_window(window_seconds)
        now = self._clock.now()
        entry_key = (bucket, key)

        with self._lock:
            timestamps = self._prune_entry_locked(entry_key, window, now)

            if timestamps is not None and len(timestamps) >= limit:
                oldest = timestamps[0]
                wait_seconds = (oldest + window - now).total_seconds()
                retry_after = max(1, math.ceil(wait_seconds))
                return RateLimitDecision(
                    allowed=False,
                    limit=limit,
                    remaining=0,
                    retry_after_seconds=retry_after,
                )

            if timestamps is None:
                self._ensure_capacity_locked(now)
                timestamps = deque()
                self._entries[entry_key] = (window, timestamps)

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
        window_seconds: int | None = None,
        message: str = "請求過於頻繁，請稍後再試",
    ) -> RateLimitDecision:
        """Check the rate limit and raise RateLimitExceededError when exceeded."""
        decision = self.check(bucket, key, limit=limit, window_seconds=window_seconds)
        if not decision.allowed:
            raise RateLimitExceededError(
                message,
                retry_after_seconds=decision.retry_after_seconds,
            )
        return decision

    def enforce_all(
        self,
        key: str,
        rules: Sequence[RateLimitRule],
    ) -> list[RateLimitDecision]:
        """Atomically evaluate multiple rules; record events only when all rules allow."""
        resolved: list[tuple[RateLimitRule, timedelta]] = []
        for rule in rules:
            if rule.limit < 1:
                raise ValueError("limit must be >= 1")
            resolved.append((rule, self._resolve_window(rule.window_seconds)))

        now = self._clock.now()
        with self._lock:
            pruned_buckets: list[tuple[RateLimitRule, timedelta, deque[datetime] | None]] = []
            for rule, window in resolved:
                entry_key = (rule.bucket, key)
                timestamps = self._prune_entry_locked(entry_key, window, now)
                if timestamps is not None and len(timestamps) >= rule.limit:
                    oldest = timestamps[0]
                    wait_seconds = (oldest + window - now).total_seconds()
                    retry_after = max(1, math.ceil(wait_seconds))
                    raise RateLimitExceededError(
                        rule.message,
                        retry_after_seconds=retry_after,
                    )
                pruned_buckets.append((rule, window, timestamps))

            decisions: list[RateLimitDecision] = []
            for rule, window, timestamps in pruned_buckets:
                entry_key = (rule.bucket, key)
                if timestamps is None:
                    self._ensure_capacity_locked(now)
                    timestamps = deque()
                    self._entries[entry_key] = (window, timestamps)
                timestamps.append(now)
                decisions.append(
                    RateLimitDecision(
                        allowed=True,
                        limit=rule.limit,
                        remaining=max(0, rule.limit - len(timestamps)),
                        retry_after_seconds=0,
                    )
                )
            return decisions
