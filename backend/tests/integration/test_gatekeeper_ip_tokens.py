"""The per-client-address hourly token budget (SHOP-067): atomic with the session and day
budgets, shared by every session of one address, bounded in time."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest

from app.core.settings import Settings
from app.database.redis import RedisStore, redis_key
from app.platform.gatekeeper import TokenLimits, TokenScope
from app.platform.gatekeeper.fallback import FallbackKind
from tests.integration.gatekeeper_support import make_gatekeeper, unique_provider

pytestmark = pytest.mark.anyio
# request 100, session 1000, day 5000; address 300 per hour (unique providers count as real
# providers, so the real daily cap is given too).
LIMITS = TokenLimits(100, 1000, 5000, FallbackKind.DEGRADED_MESSAGE, 5000, 100_000, 300)


@pytest.fixture
async def redis(database_settings: Settings, live_redis: None) -> AsyncIterator[RedisStore]:
    store = RedisStore(database_settings)
    yield store
    await store.close()


async def test_sessions_of_one_address_share_the_address_budget(redis: RedisStore) -> None:
    gate = make_gatekeeper(redis, {}, tokens=LIMITS)
    provider = unique_provider()
    results = []
    for session in ("s1", "s2", "s3", "s4"):  # rotating sessions, one address
        results.append(await gate.check_tokens(TokenScope(provider, session, "addr"), 100))
    assert [r.allowed for r in results] == [True, True, True, False]  # 300 per hour, then deny
    assert results[3].reason == "token_budget_ip"
    other = await gate.check_tokens(TokenScope(provider, "s5", "another-addr"), 100)
    assert other.allowed  # a different address has its own budget


async def test_settlement_frees_unused_address_tokens(redis: RedisStore) -> None:
    gate = make_gatekeeper(redis, {}, tokens=LIMITS)
    scope = TokenScope(unique_provider(), "s1", "addr")
    for _ in range(3):
        assert (await gate.check_tokens(scope, 100)).allowed
        await gate.record_tokens(scope, 10, reserved=100)  # only 10 were used
    assert (await gate.check_tokens(scope, 100)).allowed  # 30 used, not 300


async def test_a_denial_by_one_budget_consumes_none_of_the_others(redis: RedisStore) -> None:
    gate = make_gatekeeper(redis, {}, tokens=LIMITS)
    provider = unique_provider()
    for _ in range(3):
        assert (await gate.check_tokens(TokenScope(provider, "s1", "addr"), 100)).allowed
    session = TokenScope(provider, "fresh-session", "addr")
    assert not (await gate.check_tokens(session, 100)).allowed  # the address is exhausted
    free = TokenScope(provider, "fresh-session", "elsewhere")
    assert (await gate.check_tokens(free, 100)).allowed
    assert (await gate.check_tokens(free, 100)).allowed  # the denied attempt held no session tokens


async def test_the_session_budget_still_denies_before_the_address_is_charged(
    redis: RedisStore,
) -> None:
    limits = TokenLimits(100, 150, 5000, FallbackKind.DEGRADED_MESSAGE, 5000, 100_000, 10_000)
    gate = make_gatekeeper(redis, {}, tokens=limits)
    scope = TokenScope(unique_provider(), "s1", "addr")
    assert (await gate.check_tokens(scope, 100)).allowed
    denied = await gate.check_tokens(scope, 100)
    assert denied.reason == "token_budget_session"
    other_session = TokenScope(scope.provider, "s2", "addr")
    for _ in range(1):
        assert (await gate.check_tokens(other_session, 100)).allowed  # only 100 charged so far


async def test_concurrent_reservations_cannot_overshoot_the_address_budget(
    redis: RedisStore,
) -> None:
    gate = make_gatekeeper(redis, {}, tokens=LIMITS)
    provider = unique_provider()
    decisions = await asyncio.gather(
        *(gate.check_tokens(TokenScope(provider, f"s{n}", "addr"), 100) for n in range(20))
    )
    assert sum(d.allowed for d in decisions) == 3  # exactly the 300 tokens of the window
    assert {d.reason for d in decisions if not d.allowed} == {"token_budget_ip"}


async def test_keys_expire_and_hold_no_raw_identifiers(
    redis: RedisStore, database_settings: Settings
) -> None:
    gate = make_gatekeeper(redis, {}, tokens=LIMITS)
    provider = unique_provider()
    await gate.check_tokens(TokenScope(provider, "raw-session", "203.0.113.9"), 100)
    from hashlib import sha256

    digest = sha256(b"203.0.113.9").hexdigest()[:32]
    key = redis_key("gk", "ai", provider, "ip", digest)
    ttl = await redis.client.ttl(key)
    assert 0 < ttl <= 3600  # a fixed one-hour window
    assert "203.0.113.9" not in key


async def test_without_a_client_key_or_cap_there_is_no_address_budget(redis: RedisStore) -> None:
    gate = make_gatekeeper(redis, {}, tokens=LIMITS)
    provider = unique_provider()
    for n in range(10):  # no client key: only the session and day budgets apply
        assert (await gate.check_tokens(TokenScope(provider, f"s{n}"), 100)).allowed
    uncapped = TokenLimits(100, 1000, 5000, FallbackKind.DEGRADED_MESSAGE, 5000, 100_000)
    free = make_gatekeeper(redis, {}, tokens=uncapped)
    for n in range(10):
        assert (await free.check_tokens(TokenScope(provider, f"t{n}", "addr"), 100)).allowed
