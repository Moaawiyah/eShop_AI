"""The Redis rate limiter against a real Redis (SHOP-033): windows, back-off, sharing."""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.platform.rate_limit import RateLimiter, RateRule
from tests.integration.clock_support import expire_now

pytestmark = pytest.mark.anyio


@pytest.fixture
async def redis(database_settings: Settings, live_redis: None) -> AsyncIterator[RedisStore]:
    store = RedisStore(database_settings)
    yield store
    await store.close()


@pytest.fixture
def who() -> str:
    return f"id-{secrets.token_hex(8)}"


async def test_requests_up_to_the_limit_pass_and_the_next_is_denied(
    redis: RedisStore, who: str
) -> None:
    limiter, rule = RateLimiter(redis), RateRule("test-basic", 5, 60)
    assert [(await limiter.hit(rule, who)).allowed for _ in range(5)] == [True] * 5
    sixth = await limiter.hit(rule, who)
    assert sixth.allowed is False
    assert 1 <= sixth.retry_after_seconds <= 60


async def test_identifiers_and_scopes_are_independent(redis: RedisStore, who: str) -> None:
    limiter = RateLimiter(redis)
    first, second = RateRule("test-a", 1, 60), RateRule("test-b", 1, 60)
    assert (await limiter.hit(first, who)).allowed
    assert not (await limiter.hit(first, who)).allowed
    assert (await limiter.hit(first, who + "-other")).allowed
    assert (await limiter.hit(second, who)).allowed


async def test_window_expiry_restores_the_allowance(redis: RedisStore, who: str) -> None:
    limiter, rule = RateLimiter(redis), RateRule("test-window", 1, 1)
    assert (await limiter.hit(rule, who)).allowed
    assert not (await limiter.hit(rule, who)).allowed
    # Expire the real window key through Redis instead of sleeping for its 1 s lifetime.
    await expire_now(redis.client, limiter._keys(rule, who)[0], within_ms=1000)
    assert (await limiter.hit(rule, who)).allowed


async def test_lockouts_double_and_are_capped(redis: RedisStore, who: str) -> None:
    limiter, rule = RateLimiter(redis), RateRule("test-backoff", 2, 60, backoff_max_seconds=200)
    keys = limiter._keys(rule, who)
    waits: list[int] = []
    for _ in range(4):
        await limiter.hit(rule, who)
        await limiter.hit(rule, who)
        denied = await limiter.hit(rule, who)  # the violation starts a lockout
        assert not denied.allowed
        waits.append(denied.retry_after_seconds)
        during = await limiter.hit(rule, who)  # refused while locked, and not counted
        assert not during.allowed
        await redis.client.delete(keys[1])  # simulate the lockout ending
    assert waits == [60, 120, 200, 200]


async def test_correct_behaviour_is_not_penalised_without_backoff(
    redis: RedisStore, who: str
) -> None:
    limiter, rule = RateLimiter(redis), RateRule("test-plain", 1, 60)
    await limiter.hit(rule, who)
    denied = await limiter.hit(rule, who)
    again = await limiter.hit(rule, who)
    assert (denied.allowed, again.allowed) == (False, False)
    assert again.retry_after_seconds <= 60  # never grows without back-off


async def test_counters_are_shared_between_limiter_instances(
    database_settings: Settings, live_redis: None, who: str
) -> None:
    first, second = RedisStore(database_settings), RedisStore(database_settings)
    try:
        one, two, rule = RateLimiter(first), RateLimiter(second), RateRule("test-shared", 4, 60)
        results = [(await (one if i % 2 == 0 else two).hit(rule, who)).allowed for i in range(6)]
        assert results == [True, True, True, True, False, False]
    finally:
        await first.close()
        await second.close()


async def test_identifiers_are_hashed_in_keys(redis: RedisStore) -> None:
    keys = RateLimiter(redis)._keys(RateRule("test-hash", 1, 60), "ada@example.com")
    assert all(key.startswith("eshop:rl:test-hash:") for key in keys)
    assert not any("ada" in key or "example" in key for key in keys)


async def test_redis_errors_propagate_to_the_caller(database_settings: Settings) -> None:
    down = RedisStore(database_settings.model_copy(update={"redis_port": 1}))
    try:
        with pytest.raises(RedisConnectionError):
            await RateLimiter(down).hit(RateRule("test-down", 1, 60), "x")
    finally:
        await down.close()


async def test_refund_gives_a_hit_back_but_never_below_zero(redis: RedisStore, who: str) -> None:
    limiter, rule = RateLimiter(redis), RateRule("test-refund", 2, 60)
    for _ in range(3):
        await limiter.hit(rule, who)
        await limiter.refund(rule, who)
    await limiter.refund(rule, who)  # nothing to give back
    assert [(await limiter.hit(rule, who)).allowed for _ in range(3)] == [True, True, False]


async def test_plain_windows_never_escalate(redis: RedisStore, who: str) -> None:
    limiter, rule = RateLimiter(redis), RateRule("test-plain-window", 1, 60)
    await limiter.hit(rule, who)
    waits = [(await limiter.hit(rule, who)).retry_after_seconds for _ in range(5)]
    assert max(waits) <= 60
