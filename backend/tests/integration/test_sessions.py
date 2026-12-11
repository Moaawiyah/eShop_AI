"""Redis session store (SHOP-031, ADR-0012): lifecycle, expiry maths and revocation."""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator

import pytest

from app.core.settings import Settings
from app.database.redis import RedisStore, redis_key
from app.modules.auth.sessions import SessionRecord, SessionStore, hash_token
from tests.integration.auth_support import FakeClock

pytestmark = pytest.mark.anyio


@pytest.fixture
async def redis(database_settings: Settings, live_redis: None) -> AsyncIterator[RedisStore]:
    store = RedisStore(database_settings)
    yield store
    await store.close()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


def make_store(
    redis: RedisStore, settings: Settings, clock: FakeClock, **values: int
) -> SessionStore:
    return SessionStore(redis, settings.model_copy(update=values), clock)


@pytest.fixture
def store(redis: RedisStore, database_settings: Settings, clock: FakeClock) -> SessionStore:
    return make_store(redis, database_settings, clock)


def new_user_id() -> int:
    return secrets.randbelow(10**12) + 10**9


async def test_guest_session_is_stored_under_the_token_hash(
    store: SessionStore, redis: RedisStore
) -> None:
    issued = await store.create()
    key = redis_key("session", hash_token(issued.token))
    assert issued.record.id_hash == hash_token(issued.token)
    assert await redis.client.exists(key) == 1
    assert await redis.client.exists(redis_key("session", issued.token)) == 0
    assert issued.token not in (await redis.client.get(key)).decode()
    loaded = await store.load(issued.token)
    assert loaded == issued.record
    assert loaded is not None
    assert loaded.is_authenticated is False
    assert len(issued.token) >= 43  # 256 bits, URL-safe base64
    await store.delete_hash(issued.record.id_hash)


async def test_unknown_malformed_and_oversized_tokens_load_nothing(store: SessionStore) -> None:
    assert await store.load(secrets.token_urlsafe(32)) is None
    assert await store.load("") is None
    assert await store.load("x" * 500) is None


async def test_ttl_is_the_smaller_of_idle_and_remaining_absolute(
    redis: RedisStore, database_settings: Settings, clock: FakeClock
) -> None:
    short_absolute = make_store(
        redis,
        database_settings,
        clock,
        session_idle_timeout_minutes=30,
        session_absolute_timeout_hours=1,
    )
    long_absolute = make_store(redis, database_settings, clock)
    first = await short_absolute.create()
    second = await long_absolute.create()
    assert 0 < await redis.client.ttl(redis_key("session", first.record.id_hash)) <= 1800
    assert 0 < await redis.client.ttl(redis_key("session", second.record.id_hash)) <= 1800
    for _ in range(2):
        clock.advance(minutes=25)  # 10 minutes of absolute lifetime remain
        assert await short_absolute.load(first.token) is not None
    assert 0 < await redis.client.ttl(redis_key("session", first.record.id_hash)) <= 600
    for issued in (first, second):
        await long_absolute.delete_hash(issued.record.id_hash)


async def test_idle_expiry_is_enforced_in_code(store: SessionStore, clock: FakeClock) -> None:
    issued = await store.create()
    clock.advance(minutes=29, seconds=59)
    assert await store.load(issued.token) is not None  # refreshed
    clock.advance(minutes=30)
    assert await store.load(issued.token) is None
    assert await store.load(issued.token) is None  # and the record is gone


async def test_absolute_expiry_is_enforced_even_when_active(
    redis: RedisStore, database_settings: Settings, clock: FakeClock
) -> None:
    store = make_store(redis, database_settings, clock, session_absolute_timeout_hours=1)
    issued = await store.create()
    for _ in range(2):
        clock.advance(minutes=25)
        assert await store.load(issued.token) is not None
    clock.advance(minutes=25)  # 75 minutes since creation, never idle
    assert await store.load(issued.token) is None


async def test_refresh_writes_are_throttled(store: SessionStore, clock: FakeClock) -> None:
    issued = await store.create()
    clock.advance(seconds=30)
    unchanged = await store.load(issued.token)
    assert unchanged is not None
    assert unchanged.last_seen_at == issued.record.last_seen_at
    clock.advance(seconds=31)
    touched = await store.load(issued.token)
    assert touched is not None
    assert touched.last_seen_at == clock.now
    reloaded = await store.load(issued.token)
    assert reloaded is not None
    assert reloaded.last_seen_at == clock.now  # persisted
    await store.delete_hash(issued.record.id_hash)


async def test_delete_removes_session_and_user_set_member(
    store: SessionStore, redis: RedisStore
) -> None:
    user_id = new_user_id()
    issued = await store.create(user_id=user_id, role="customer")
    members = await redis.client.smembers(redis_key("user-sessions", str(user_id)))
    assert members == {issued.record.id_hash.encode()}
    await store.delete_hash(issued.record.id_hash)
    assert await store.load(issued.token) is None
    assert await redis.client.scard(redis_key("user-sessions", str(user_id))) == 0


async def test_revoke_user_deletes_all_of_that_users_sessions_only(store: SessionStore) -> None:
    user_id, other_id = new_user_id(), new_user_id()
    mine = [await store.create(user_id=user_id, role="customer") for _ in range(3)]
    other = await store.create(user_id=other_id, role="customer")
    assert await store.revoke_user(user_id) == 3
    for issued in mine:
        assert await store.load(issued.token) is None
    assert await store.load(other.token) is not None
    assert await store.revoke_user(user_id) == 0
    await store.revoke_user(other_id)


async def test_refresh_never_resurrects_a_revoked_session(
    store: SessionStore, clock: FakeClock, redis: RedisStore
) -> None:
    issued = await store.create()
    await store.delete_hash(issued.record.id_hash)
    clock.advance(minutes=5)
    assert await store.load(issued.token) is None
    assert await redis.client.exists(redis_key("session", issued.record.id_hash)) == 0


async def test_corrupt_record_is_discarded(store: SessionStore, redis: RedisStore) -> None:
    token = secrets.token_urlsafe(32)
    await redis.client.set(redis_key("session", hash_token(token)), b"{not json", ex=30)
    assert await store.load(token) is None
    assert await redis.client.exists(redis_key("session", hash_token(token))) == 0


def test_record_round_trips_through_json(clock: FakeClock) -> None:
    record = SessionRecord(
        "h",
        7,
        "customer",
        "csrf",
        clock.now,
        clock.now,
        clock.now,
        public_id="pub",
        device="Chrome",
    )
    assert SessionRecord.loads("h", record.dumps()) == record
