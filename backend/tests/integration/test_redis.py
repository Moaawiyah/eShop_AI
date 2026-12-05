"""Redis client and access restrictions against a real Redis (SHOP-030, ADR-0012).

Uses the Compose ACL: the application user may only touch `eshop:*` keys and
may not run administrative or dangerous commands. Keys are unique per test
and removed afterwards; nothing outside the test's own keys is touched.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator

import pytest
from redis.exceptions import NoPermissionError

from app.core.settings import Settings
from app.database.redis import KEY_PREFIX, RedisStore, redis_key

pytestmark = pytest.mark.anyio

REQUIRED = os.environ.get("REQUIRE_DATABASE_TESTS") == "1"


@pytest.fixture
async def store(database_settings: Settings) -> AsyncIterator[RedisStore]:
    redis = RedisStore(database_settings)  # REDIS_* captured from the environment
    if not await redis.ping():
        await redis.close()
        if REQUIRED:
            pytest.fail("Redis unreachable but REQUIRE_DATABASE_TESTS=1")
        pytest.skip("Redis unreachable (start it with docker compose)")
    yield redis
    await redis.close()


@pytest.fixture
def prefix() -> str:
    return redis_key("test", uuid.uuid4().hex)


async def test_ping_and_namespaced_keys_with_expiry(store: RedisStore, prefix: str) -> None:
    key = f"{prefix}:value"
    assert key.startswith(KEY_PREFIX)
    try:
        assert await store.client.set(key, b"1", ex=30)
        assert await store.client.get(key) == b"1"
        assert 0 < await store.client.ttl(key) <= 30
    finally:
        await store.client.delete(key)


async def test_keys_outside_the_namespace_are_refused(store: RedisStore) -> None:
    with pytest.raises(NoPermissionError):
        await store.client.set(f"outside-{uuid.uuid4().hex}", b"1", ex=5)


@pytest.mark.parametrize("command", [("FLUSHALL",), ("KEYS", "*"), ("CONFIG", "GET", "*")])
async def test_dangerous_commands_are_refused(store: RedisStore, command: tuple[str, ...]) -> None:
    with pytest.raises(NoPermissionError):
        await store.client.execute_command(*command)


async def test_lua_scripts_are_allowed_for_rate_limiting(store: RedisStore, prefix: str) -> None:
    key = f"{prefix}:counter"
    script = "return redis.call('INCR', KEYS[1])"
    try:
        assert await store.client.eval(script, 1, key) == 1
    finally:
        await store.client.delete(key)


async def test_unreachable_redis_is_not_ready(database_settings: Settings) -> None:
    unreachable = database_settings.model_copy(update={"redis_port": 1})
    redis = RedisStore(unreachable)
    try:
        assert await redis.ping() is False
    finally:
        await redis.close()
