"""Scheduled session housekeeping (SHOP-052, ADR-0012, ADR-0016).

Session records live in Redis under `eshop:session:<hash>` and expire by TTL, so there is
nothing to delete in PostgreSQL and no expired record to purge. What accumulates is the
per-user index `eshop:user-sessions:<id>`: a member whose session expired (idle TTL) or was
deleted stays in the set until the set's own TTL ends. This job removes those dangling
members (never a live session, never the generation counters, which must stay monotonic).
Idempotent: a second run finds nothing to remove.
"""

from __future__ import annotations

from app.database.redis import RedisStore, redis_key
from app.platform.jobs import JobContext, JobHandler, JobResult

JOB_SESSION_CLEANUP = "cleanup.sessions"
SCAN_COUNT = 200
USER_SET_PATTERN = redis_key("user-sessions", "*")


async def purge_dangling_session_index(redis: RedisStore) -> dict[str, int]:
    """Remove index members whose session record no longer exists; returns counts."""
    client = redis.client
    sets = removed = 0
    async for key in client.scan_iter(match=USER_SET_PATTERN, count=SCAN_COUNT):
        sets += 1
        members = [m.decode() if isinstance(m, bytes) else m for m in await client.smembers(key)]
        if not members:
            continue
        async with client.pipeline(transaction=False) as pipe:
            for member in members:
                pipe.exists(redis_key("session", member))
            alive = await pipe.execute()
        stale = [member for member, exists in zip(members, alive, strict=True) if not exists]
        if stale:
            removed += int(await client.srem(key, *stale))
    return {"user_sets_scanned": sets, "members_removed": removed}


def session_cleanup_handler(redis: RedisStore) -> JobHandler:
    async def handle(_: JobContext) -> JobResult:
        return JobResult(summary=await purge_dangling_session_index(redis))

    return handle
