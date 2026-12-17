"""Simple in-memory rate limiter for local/API protection.

This is process-local (suitable for single-process dev/staging). Production can
replace it with Redis-backed limiting; interface is intentionally small.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from convai.errors import RateLimitError


@dataclass
class _Bucket:
    tokens: float
    updated_at: float


class InMemoryRateLimiter:
    def __init__(self, *, limit_per_minute: int) -> None:
        self.limit_per_minute = max(1, int(limit_per_minute))
        self._buckets: dict[str, _Bucket] = {}

    def check(self, key: str, *, cost: float = 1.0) -> None:
        now = time.monotonic()
        refill_rate = self.limit_per_minute / 60.0
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = _Bucket(tokens=float(self.limit_per_minute), updated_at=now)
            self._buckets[key] = bucket
        elapsed = max(0.0, now - bucket.updated_at)
        bucket.tokens = min(float(self.limit_per_minute), bucket.tokens + elapsed * refill_rate)
        bucket.updated_at = now
        if bucket.tokens < cost:
            raise RateLimitError("Rate limit exceeded", details={"key": key})
        bucket.tokens -= cost
