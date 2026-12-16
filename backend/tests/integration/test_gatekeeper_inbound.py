"""The inbound facade shares the existing rate limiter's rules and counters (ADR-0014)."""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator

import pytest

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.platform.gatekeeper import InboundLimits
from app.platform.rate_limit import RateLimiter, RateRules

pytestmark = pytest.mark.anyio


@pytest.fixture
async def redis(database_settings: Settings, live_redis: None) -> AsyncIterator[RedisStore]:
    store = RedisStore(database_settings)
    yield store
    await store.close()


def test_describe_lists_every_configured_inbound_limit(database_settings: Settings) -> None:
    rules = RateRules.from_settings(database_settings)
    view = InboundLimits(RateLimiter.__new__(RateLimiter), rules).describe()
    assert view["signin_ip"] == {
        "limit": rules.signin_ip.limit,
        "window_seconds": 60,
        "backoff_max_seconds": database_settings.rate_limit_backoff_max_seconds,
    }
    assert set(view) >= {"registration", "search", "mfa_user", "session_write", "assistant"}


async def test_hits_count_through_the_shared_limiter(
    redis: RedisStore, database_settings: Settings
) -> None:
    rules = RateRules.from_settings(
        database_settings.model_copy(update={"rate_limit_search_per_minute": 2})
    )
    inbound = InboundLimits(RateLimiter(redis), rules)
    who = f"id-{secrets.token_hex(6)}"
    assert (await inbound.hit("search", who)).allowed
    assert (await inbound.hit("search", who)).allowed
    denied = await inbound.hit("search", who)
    assert (denied.allowed, denied.retry_after_seconds >= 1) == (False, True)


def test_unknown_rule_names_are_rejected(database_settings: Settings) -> None:
    inbound = InboundLimits(
        RateLimiter.__new__(RateLimiter), RateRules.from_settings(database_settings)
    )
    with pytest.raises(KeyError):
        inbound.rule("nonexistent")


async def test_assistant_rule_limits_per_session_per_hour(
    redis: RedisStore, database_settings: Settings
) -> None:
    rules = RateRules.from_settings(
        database_settings.model_copy(update={"rate_limit_assistant_per_session_per_hour": 2})
    )
    inbound = InboundLimits(RateLimiter(redis), rules)
    session, other = (f"conv-{secrets.token_hex(6)}" for _ in range(2))
    assert (await inbound.hit("assistant", session)).allowed
    assert (await inbound.hit("assistant", session)).allowed
    denied = await inbound.hit("assistant", session)
    assert (denied.allowed, 1 <= denied.retry_after_seconds <= 3600) == (False, True)
    assert (await inbound.hit("assistant", other)).allowed  # sessions are independent
