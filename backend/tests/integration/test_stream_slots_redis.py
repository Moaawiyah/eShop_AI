"""Stream slots on a real Redis: caps, atomicity, expiry per slot, idempotent release."""

from __future__ import annotations

import asyncio
import secrets

import pytest

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.modules.ai.stream_slots import StreamCaps, StreamSlots, TooManyStreamsError
from tests.integration.clock_support import age_slots

pytestmark = pytest.mark.anyio


@pytest.fixture
async def redis(database_settings: Settings, live_redis: None):  # type: ignore[no-untyped-def]
    store = RedisStore(database_settings)
    yield store
    await store.close()


def ids() -> tuple[str, str]:
    return f"s-{secrets.token_hex(6)}", f"a-{secrets.token_hex(6)}"


async def pass_time(
    slots: StreamSlots, redis: RedisStore, identities: tuple[str, str], ms: int
) -> None:
    """Let `ms` milliseconds pass for the slots of one session and address."""
    session, address = identities
    await age_slots(redis.client, slots._key("session", session), ms)
    await age_slots(redis.client, slots._key("ip", address), ms)


async def count(slots: StreamSlots, redis: RedisStore, kind: str, identity: str) -> int:
    return int(await redis.client.zcard(slots._key(kind, identity)))


async def test_caps_apply_per_session_and_per_address(redis: RedisStore) -> None:
    slots = StreamSlots(redis.client, StreamCaps(2, 3, 60))
    session, address = ids()
    first, second = await slots.acquire(session, address), await slots.acquire(session, address)
    with pytest.raises(TooManyStreamsError):
        await slots.acquire(session, address)  # session cap
    other = await slots.acquire(ids()[0], address)  # the address has room for a third
    with pytest.raises(TooManyStreamsError):
        await slots.acquire(ids()[0], address)  # address cap
    for slot in (first, second, other):
        await slot.release()
    assert await count(slots, redis, "ip", address) == 0
    assert await count(slots, redis, "session", session) == 0


async def test_a_failed_address_check_leaves_nothing_on_the_session_key(redis: RedisStore) -> None:
    slots = StreamSlots(redis.client, StreamCaps(5, 1, 60))
    session, address = ids()
    held = await slots.acquire(ids()[0], address)
    with pytest.raises(TooManyStreamsError):
        await slots.acquire(session, address)
    assert await count(slots, redis, "session", session) == 0  # neither set got the slot
    await held.release()


async def test_concurrent_acquires_never_exceed_the_cap(redis: RedisStore) -> None:
    slots = StreamSlots(redis.client, StreamCaps(3, 100, 60))
    session, address = ids()
    results = await asyncio.gather(
        *(slots.acquire(session, address) for _ in range(25)), return_exceptions=True
    )
    taken = [r for r in results if not isinstance(r, BaseException)]
    assert len(taken) == 3
    assert all(isinstance(r, TooManyStreamsError) for r in results if isinstance(r, BaseException))
    assert await count(slots, redis, "session", session) == 3
    for slot in taken:
        await slot.release()  # type: ignore[union-attr]


async def test_release_is_idempotent_and_frees_only_its_own_slot(redis: RedisStore) -> None:
    slots = StreamSlots(redis.client, StreamCaps(2, 4, 60))
    session, address = ids()
    one, two = await slots.acquire(session, address), await slots.acquire(session, address)
    await one.release()
    await one.release()  # a second release must not free the other slot
    assert await count(slots, redis, "session", session) == 1
    third = await slots.acquire(session, address)  # exactly one slot was freed, not two
    with pytest.raises(TooManyStreamsError):
        await slots.acquire(session, address)
    await two.release()
    await third.release()


async def test_a_slot_that_is_never_released_expires_on_its_own_despite_later_acquires(
    redis: RedisStore,
) -> None:
    slots = StreamSlots(redis.client, StreamCaps(1, 10, 1))  # slots live one second
    session, address = ids()
    await slots.acquire(session, address)  # leaked: never released
    with pytest.raises(TooManyStreamsError):
        await slots.acquire(session, address)  # refused hits must not extend it
    await pass_time(slots, redis, (session, address), 1200)  # past its own 1 s deadline
    fresh = await slots.acquire(session, address)  # the leaked slot expired at its own deadline
    await fresh.release()
    # Acquires that succeed on other slots of the same key do not keep a leaked one alive either.
    wide = StreamSlots(redis.client, StreamCaps(3, 10, 1))
    session2, address2 = ids()
    await wide.acquire(session2, address2)  # leaked
    for _ in range(4):
        await pass_time(wide, redis, (session2, address2), 400)
        await (await wide.acquire(session2, address2)).release()
    assert await count(wide, redis, "session", session2) <= 1
    await pass_time(wide, redis, (session2, address2), 1100)
    await wide.acquire(session2, address2)
    assert await count(wide, redis, "session", session2) == 1  # the old member is gone


async def test_release_waits_for_a_watched_turn_to_settle_before_freeing_the_slot(
    redis: RedisStore,
) -> None:
    slots = StreamSlots(redis.client, StreamCaps(1, 5, 60))
    session, address = ids()
    slot = await slots.acquire(session, address)
    settled, may_settle = asyncio.Event(), asyncio.Event()

    async def turn() -> None:
        try:
            await asyncio.sleep(60)
        finally:
            await may_settle.wait()  # settling takes as long as the test decides
            settled.set()

    task = asyncio.create_task(turn())
    await asyncio.sleep(0)
    slot.watch(task)
    release = asyncio.create_task(slot.release())
    for _ in range(5):  # let the cancellation reach the turn's `finally`
        await asyncio.sleep(0)
    assert not settled.is_set()
    assert not release.done()
    assert await count(slots, redis, "session", session) == 1  # still held while it settles
    may_settle.set()
    await release
    assert settled.is_set()
    assert task.done()
    assert await count(slots, redis, "session", session) == 0
    await slot.release()  # idempotent


async def test_a_turn_that_never_settles_keeps_the_slot_until_it_expires(
    redis: RedisStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.ai import stream

    monkeypatch.setattr(stream, "CLEANUP_SECONDS", 0.2)
    slots = StreamSlots(redis.client, StreamCaps(1, 5, 60))
    session, address = ids()
    slot = await slots.acquire(session, address)
    stop = asyncio.Event()

    async def stubborn() -> None:
        while not stop.is_set():
            try:
                await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                continue  # swallows cancellation

    task = asyncio.create_task(stubborn())
    await asyncio.sleep(0)
    slot.watch(task)
    await slot.release()
    assert await count(slots, redis, "session", session) == 1  # fails closed: not freed early
    stop.set()
    await task
