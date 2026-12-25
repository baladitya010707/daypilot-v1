"""Lightweight in-memory sliding-window rate limiter for AI extraction."""

from __future__ import annotations

import threading
import time
from collections import deque


class SlidingWindowRateLimiter:
    """Per-key in-memory rate limiter.

    Note: In multi-worker/multi-instance deployments, move rate limiting to Redis or an API gateway.
    """

    def __init__(self, max_requests: int, window_seconds: float = 60.0) -> None:
        self._max_requests = max(1, max_requests)
        self._window_seconds = window_seconds
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check_and_record(self, key: str, *, now: float | None = None) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        current = now if now is not None else time.monotonic()
        cutoff = current - self._window_seconds

        with self._lock:
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self._max_requests:
                retry_after = max(1, int(self._window_seconds - (current - bucket[0])) + 1)
                return False, retry_after

            bucket.append(current)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
