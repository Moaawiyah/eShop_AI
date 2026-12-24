"""Writes a signed-in session and keeps the account within its session limit.

One WATCH transaction over the user's index and revocation generation: the new session is
stored and indexed, and the oldest live sessions beyond the limit are deleted with it, so
concurrent sign-ins cannot exceed the limit. Index members that are no longer live (TTL run
out, expired, revoked) are removed and do not count. The session being replaced (rotation) is
deleted in the same transaction, so it does not count either. A conflicting write (another
sign-in, sign-out or revocation) makes the transaction start again after a short random pause,
`MAX_ATTEMPTS` times at most; then the request fails as a session store outage (503).
"""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from redis.asyncio import Redis
from redis.exceptions import TimeoutError as RedisTimeoutError
from redis.exceptions import WatchError

MAX_ATTEMPTS = 16
MAX_PAUSE_MS = 10


class SessionIndexBusyError(RedisTimeoutError):
    """The account's session index kept changing; handled like a Redis timeout (503)."""


@dataclass(frozen=True, slots=True)
class CappedWrite:
    index_key: str
    generation_key: str
    index_ttl_seconds: int
    id_hash: str
    value: str
    ttl_seconds: int
    generation: int
    cap: int
    replaces: str | None = None  # id hash of the session this one rotates out


async def store_capped(
    redis: Redis,
    write: CappedWrite,
    *,
    session_key: Callable[[str], str],
    created_if_live: Callable[[str, bytes | str | None, int], datetime | None],
) -> int:
    """Store the session; returns how many live sessions were ended to make room.

    `created_if_live(id_hash, raw, generation)` is the creation time of a usable session,
    else None.
    """
    for _ in range(MAX_ATTEMPTS):
        async with redis.pipeline(transaction=True) as pipe:
            try:
                await pipe.watch(write.index_key, write.generation_key)
                current = int(await pipe.get(write.generation_key) or 0)
                members = [
                    m.decode() if isinstance(m, bytes) else m
                    for m in await pipe.smembers(write.index_key)
                ]
                raws = await pipe.mget([session_key(m) for m in members]) if members else []
                live: list[tuple[datetime, str]] = []
                dead: list[str] = []
                for member, raw in zip(members, raws, strict=True):
                    if member == write.replaces:  # only ever one of this user's own
                        dead.append(member)
                        continue
                    created = created_if_live(member, raw, current)
                    if created is None:
                        dead.append(member)
                    else:
                        live.append((created, member))
                # A session outdated by a revocation must not end anybody else's.
                excess = len(live) + 1 - write.cap if write.generation == current else 0
                ended = [member for _, member in sorted(live)[: max(0, excess)]]
                pipe.multi()  # type: ignore[no-untyped-call]
                if dead or ended:
                    pipe.delete(*(session_key(m) for m in dead + ended))
                    pipe.srem(write.index_key, *dead, *ended)
                pipe.set(session_key(write.id_hash), write.value, ex=write.ttl_seconds)
                pipe.sadd(write.index_key, write.id_hash)
                pipe.expire(write.index_key, write.index_ttl_seconds)
                await pipe.execute()
            except WatchError:
                await asyncio.sleep(secrets.randbelow(MAX_PAUSE_MS) / 1000)
                continue
            return len(ended)
    raise SessionIndexBusyError("session index busy")
