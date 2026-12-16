"""TTL response cache for external sources (FR-IMP-018, ADR-0017).

Only validated page payloads are stored (never a raw or malformed body), under
`eshop:cache:<source>:<digest>` so the Redis ACL prefix applies. A hit means no request and
no quota charge. Cache failures are never fatal: a Redis error is a miss and a failed write
is skipped (outbound quotas still fail closed in the Gatekeeper).
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import Callable
from typing import Protocol

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.database.redis import redis_key

logger = logging.getLogger(__name__)


class ResponseCache(Protocol):
    async def get(self, source: str, key: str) -> bytes | None: ...

    async def set(self, source: str, key: str, value: bytes) -> None: ...


def cache_key(source: str, key: str) -> str:
    return redis_key("cache", source, hashlib.sha256(key.encode()).hexdigest())


class RedisResponseCache:
    def __init__(self, client: Redis, ttl_seconds: int) -> None:
        self._client = client
        self._ttl = ttl_seconds

    async def get(self, source: str, key: str) -> bytes | None:
        if self._ttl <= 0:
            return None
        try:
            value = await self._client.get(cache_key(source, key))
        except (RedisError, OSError, TimeoutError):
            logger.warning("external source cache unavailable (read)")
            return None
        return value if isinstance(value, bytes) else None

    async def set(self, source: str, key: str, value: bytes) -> None:
        if self._ttl <= 0:
            return
        try:
            await self._client.set(cache_key(source, key), value, ex=self._ttl)
        except (RedisError, OSError, TimeoutError):
            logger.warning("external source cache unavailable (write)")


class MemoryResponseCache:
    """In-process cache with an injectable clock (tests and Redis-less runs)."""

    def __init__(self, ttl_seconds: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl, self._clock = ttl_seconds, clock
        self._store: dict[str, tuple[float, bytes]] = {}

    async def get(self, source: str, key: str) -> bytes | None:
        entry = self._store.get(cache_key(source, key))
        if entry is None or entry[0] <= self._clock():
            return None
        return entry[1]

    async def set(self, source: str, key: str, value: bytes) -> None:
        if self._ttl > 0:
            self._store[cache_key(source, key)] = (self._clock() + self._ttl, value)
