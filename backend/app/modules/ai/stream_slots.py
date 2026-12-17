"""Concurrent-stream caps per session and per client address (SHOP-071 review).

A stream holds a database connection for as long as its turn runs and a request task for its
lifetime, so the number of open streams is bounded, not only the request rate. Two Redis
counters (hashed keys, no raw session or address) are taken atomically before anything else is
charged and given back when the stream ends. Each counter has a TTL a little above the stream
lifetime, so a slot that is never released (the process died, the client left before the first
byte) frees itself. A Redis outage fails open, like the other assistant limits: the plain
admission checks and the keyword fallback still apply.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.errors import AppError
from app.database.redis import redis_key

logger = logging.getLogger(__name__)
TTL_SLACK_SECONDS = 30
RETRY_AFTER_SECONDS = 5
# KEYS: session counter, address counter. ARGV: session cap, address cap, ttl.
# Increments both; if either is over its cap both are given back and 0 is returned.
ACQUIRE = """
local s = redis.call('INCR', KEYS[1])
local a = redis.call('INCR', KEYS[2])
if s > tonumber(ARGV[1]) or a > tonumber(ARGV[2]) then
  if s <= 1 then redis.call('DEL', KEYS[1]) else redis.call('DECR', KEYS[1]) end
  if a <= 1 then redis.call('DEL', KEYS[2]) else redis.call('DECR', KEYS[2]) end
  return 0
end
redis.call('EXPIRE', KEYS[1], ARGV[3])
redis.call('EXPIRE', KEYS[2], ARGV[3])
return 1
"""
RELEASE = """
for i = 1, 2 do
  local n = redis.call('DECR', KEYS[i])
  if n <= 0 then redis.call('DEL', KEYS[i]) end
end
return 1
"""


class TooManyStreamsError(AppError):
    status_code = 429
    code = "too_many_streams"
    title = "Too many open answers"
    headers = {"Retry-After": str(RETRY_AFTER_SECONDS)}  # noqa: RUF012 - read-only class default

    def __init__(self) -> None:
        super().__init__("Too many answers are being written. Wait for one to finish or stop it.")


@dataclass(frozen=True, slots=True)
class StreamCaps:
    per_session: int
    per_address: int
    ttl_seconds: int  # at least the stream lifetime


class StreamSlot:
    """One taken slot; `release` is idempotent and never raises."""

    def __init__(self, owner: StreamSlots, keys: list[str] | None) -> None:
        self._owner, self._keys = owner, keys

    async def release(self) -> None:
        keys, self._keys = self._keys, None
        if keys is not None:
            await self._owner.give_back(keys)


class StreamSlots:
    def __init__(self, client: Redis, caps: StreamCaps) -> None:
        self._acquire = client.register_script(ACQUIRE)
        self._release = client.register_script(RELEASE)
        self._caps = caps

    @staticmethod
    def _key(kind: str, identity: str) -> str:
        return redis_key("ai", "streams", kind, hashlib.sha256(identity.encode()).hexdigest()[:32])

    async def acquire(self, session_key: str, address_key: str) -> StreamSlot:
        """A slot, or `TooManyStreamsError` (nothing else is charged by then)."""
        keys = [self._key("session", session_key), self._key("ip", address_key)]
        caps = self._caps
        try:
            taken = await self._acquire(
                keys=keys, args=[caps.per_session, caps.per_address, caps.ttl_seconds]
            )
        except RedisError:
            logger.warning("Assistant stream slots unavailable; not limiting")
            return StreamSlot(self, None)
        if not taken:
            raise TooManyStreamsError
        return StreamSlot(self, keys)

    async def give_back(self, keys: list[str]) -> None:
        try:
            await self._release(keys=keys)
        except RedisError:
            logger.warning("Assistant stream slot could not be released (it expires)")
