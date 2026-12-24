"""A refused attempt is never counted, so there is nothing to give back later (ADR-0014)."""

from __future__ import annotations

import asyncio
import secrets

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.platform.rate_limit import RateLimiter, RateRule, RateRules
from tests.integration.auth_support import running_app, sign_in

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(clean_tables: Engine, live_redis: None) -> None:
    """Accounts need PostgreSQL, counters need Redis."""


async def count(redis: RedisStore, rule: RateRule, identifier: str) -> int:
    return int(await redis.client.get(RateLimiter._keys(rule, identifier)[0]) or 0)


def rule(limit: int) -> RateRule:
    return RateRule(f"test-{secrets.token_hex(4)}", limit, 60)


async def test_a_refused_hit_is_not_counted(database_settings: Settings) -> None:
    redis, plain = RedisStore(database_settings), rule(3)
    try:
        allowed = [(await RateLimiter(redis).hit(plain, "a")).allowed for _ in range(10)]
        assert allowed == [True] * 3 + [False] * 7
        assert await count(redis, plain, "a") == 3
    finally:
        await redis.close()


async def test_windows_charged_together_are_all_or_nothing_under_concurrency(
    database_settings: Settings,
) -> None:
    redis, short, long = RedisStore(database_settings), rule(5), rule(30)
    try:
        limiter = RateLimiter(redis)
        checks = [(short, "a"), (long, "a")]
        results = await asyncio.gather(*(limiter.hit_all(checks) for _ in range(50)))
        assert sum(all(d.allowed for d in decisions) for decisions in results) == 5
        assert (await count(redis, short, "a"), await count(redis, long, "a")) == (5, 5)
        refused = [d.allowed for d in await limiter.hit_all(checks)]
        assert refused == [False, True]  # only the full window refuses, neither is charged
    finally:
        await redis.close()


async def test_concurrent_refused_sign_ins_charge_and_refund_nothing(
    database_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refund after the fact could land in the next window and remove a real charge."""
    settings = database_settings.model_copy(
        update={"rate_limit_signin_per_minute": 100, "rate_limit_signin_account_per_hour": 3}
    )
    rules, email = RateRules.from_settings(settings), f"{secrets.token_hex(6)}@example.com"
    refunds: list[RateRule] = []

    async def record(_: RateLimiter, refunded: RateRule, identifier: str) -> None:
        refunds.append(refunded)

    async def attempt() -> int:
        async with running_app(settings) as (_, client):
            return (await sign_in(client, email, "wrong password!")).status_code

    monkeypatch.setattr(RateLimiter, "refund", record)
    codes = await asyncio.gather(*(attempt() for _ in range(12)))
    assert sorted(codes) == [401] * 3 + [429] * 9
    assert refunds == []
    redis = RedisStore(settings)
    try:
        assert await count(redis, rules.signin_account, email) == 3
        assert await count(redis, rules.signin_account_hourly, email) == 3
    finally:
        await redis.close()
