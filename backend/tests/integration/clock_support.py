"""Controlled time for integration tests: no wall-clock sleeps to wait out a real TTL (SHOP-077).

Redis expiry runs on Redis' own clock, so a test cannot advance it with the application's fake
clock. These helpers move the Redis-side deadlines instead: the TTL (or the deadline stored in a
sorted set) is brought forward and the real expiry logic then does the removal.
"""

from __future__ import annotations

import asyncio

from redis.asyncio import Redis

POLL_SECONDS = 0.005
POLL_LIMIT = 400  # at most two seconds, only reached when expiry is broken


async def expire_now(client: Redis, key: str, *, within_ms: int) -> None:
    """Prove `key` carries a TTL of at most `within_ms`, then let Redis expire it for real.

    The TTL is cut to 1 ms and the key is polled until Redis reports it gone, so the expiry
    itself is Redis' own while the test never sleeps for the full window.
    """
    ttl = int(await client.pttl(key))
    assert 0 < ttl <= within_ms, ttl  # the window really was set as a TTL
    await client.pexpire(key, 1)
    for _ in range(POLL_LIMIT):
        if not await client.exists(key):
            return
        await asyncio.sleep(POLL_SECONDS)
    raise AssertionError("the key did not expire")


async def age_slots(client: Redis, key: str, milliseconds: int) -> None:
    """Let `milliseconds` pass for the members of a stream-slot sorted set.

    Slots are scored by their own Redis-clock deadline, so moving every deadline back is the
    same as time passing; the acquire script's expiry sweep is what removes them.
    """
    for member in await client.zrange(key, 0, -1):
        await client.zincrby(key, -milliseconds, member)
