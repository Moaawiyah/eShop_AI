"""Concurrent-stream caps per session and per client address (SHOP-071 review).

A stream holds a database connection for as long as its turn runs and a request task for its
lifetime, so the number of open streams is bounded, not only the request rate. Each open
stream is one member of two Redis sorted sets (session and address; hashed keys, no raw
identity) scored by its own expiry time. Acquiring (one Lua script, atomic for both sets)
first drops expired members, then adds the slot to both sets or to neither. Releasing removes
that one member. A slot that is never released (process death, a body never iterated) expires
by itself at its own deadline, and later acquires cannot extend it, so no key can stay full
for good. A Redis outage fails open, like the other assistant limits.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import secrets
from dataclasses import dataclass

import anyio
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.errors import AppError
from app.core.telemetry import metrics
from app.core.telemetry.catalog import RATE_LIMITED
from app.database.redis import redis_key
from app.modules.ai import stream

logger = logging.getLogger(__name__)
RETRY_AFTER_SECONDS = 5
# KEYS: session set, address set. ARGV: session cap, address cap, ttl ms, slot id.
ACQUIRE = """
local t = redis.call('TIME')
local now = t[1] * 1000 + math.floor(t[2] / 1000)
for i = 1, 2 do redis.call('ZREMRANGEBYSCORE', KEYS[i], '-inf', now) end
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[1]) then return 0 end
if redis.call('ZCARD', KEYS[2]) >= tonumber(ARGV[2]) then return 0 end
local expiry = now + tonumber(ARGV[3])
for i = 1, 2 do
  redis.call('ZADD', KEYS[i], expiry, ARGV[4])
  redis.call('PEXPIRE', KEYS[i], ARGV[3])
end
return 1
"""
RELEASE = """
for i = 1, 2 do redis.call('ZREM', KEYS[i], ARGV[1]) end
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
    ttl_seconds: int  # each slot's own lifetime: stream lifetime, cleanup bound and a margin


class StreamSlot:
    """One taken slot. The slot is freed only after the turn it covers has settled: `release`
    cancels a watched turn that is still running and waits for it (shielded, bounded), then
    removes the slot. Idempotent, never raises; if the turn does not settle in time the slot is
    kept and expires at its own deadline (the cap fails closed)."""

    def __init__(self, owner: StreamSlots, keys: list[str] | None, slot_id: str) -> None:
        self._owner, self._keys, self._id = owner, keys, slot_id
        self._turn: asyncio.Task[object] | None = None

    def watch(self, turn: asyncio.Task[object]) -> None:
        """The turn task this slot stands for."""
        self._turn = turn

    async def release(self) -> None:
        keys, self._keys = self._keys, None
        if keys is None:
            return
        turn = self._turn
        if turn is not None and not turn.done():
            turn.cancel()
            bound = stream.CLEANUP_SECONDS
            with anyio.CancelScope(shield=True), anyio.move_on_after(bound):
                await asyncio.shield(asyncio.wait({turn}, timeout=bound))
            if not turn.done():
                logger.warning("Assistant stream slot kept: its turn has not settled (it expires)")
                return
        await self._owner.give_back(keys, self._id)


RULE = "assistant-stream"  # in the metrics, next to the scopes of `RateRules`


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
        caps, slot_id = self._caps, secrets.token_hex(8)
        try:
            taken = await self._acquire(
                keys=keys,
                args=[caps.per_session, caps.per_address, caps.ttl_seconds * 1000, slot_id],
            )
        except RedisError:
            logger.warning("Assistant stream slots unavailable; not limiting")
            return StreamSlot(self, None, slot_id)
        if not taken:
            metrics.count(RATE_LIMITED, rule=RULE)
            raise TooManyStreamsError
        return StreamSlot(self, keys, slot_id)

    async def give_back(self, keys: list[str], slot_id: str) -> None:
        try:
            await self._release(keys=keys, args=[slot_id])
        except RedisError:
            logger.warning("Assistant stream slot could not be released (it expires)")
