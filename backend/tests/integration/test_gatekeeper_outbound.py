"""Gatekeeper outbound enforcement against a real Redis (SHOP-054, FR-PLAT-004)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest

from app.core.settings import Settings
from app.database.redis import RedisStore
from tests.integration.gatekeeper_support import (
    START,
    Clock,
    make_gatekeeper,
    make_policy,
    unique_provider,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
async def redis(database_settings: Settings, live_redis: None) -> AsyncIterator[RedisStore]:
    store = RedisStore(database_settings)
    yield store
    await store.close()


async def test_minute_quota_denies_with_retry_time_then_rolls_over(redis: RedisStore) -> None:
    name, clock = unique_provider(), Clock(START + 20)
    gate = make_gatekeeper(
        redis, {name: make_policy(requests_per_minute=2, max_concurrency=9)}, clock=clock
    )
    assert (await gate.check(name, "list")).allowed
    assert (await gate.check(name, "list")).allowed
    denied = await gate.check(name, "list")
    assert (denied.allowed, denied.reason) == (False, "quota_minute_exhausted")
    assert denied.retry_after_seconds == pytest.approx(40)
    assert denied.fallback == "skip"
    clock.now += 41  # next UTC minute: a new window
    assert (await gate.check(name, "list")).allowed


async def test_hour_and_day_quotas_deny_and_roll_over(redis: RedisStore) -> None:
    name, clock = unique_provider(), Clock(START + 3600 * 23 + 60 * 59)
    policy = make_policy(
        requests_per_minute=None, requests_per_hour=1, requests_per_day=2, max_concurrency=9
    )
    gate = make_gatekeeper(redis, {name: policy}, clock=clock)
    assert (await gate.check(name, "x")).allowed
    hour = await gate.check(name, "x")
    assert hour.reason == "quota_hour_exhausted"
    clock.now += 3600  # next day, next hour
    assert (await gate.check(name, "x")).allowed
    clock.now += 3600  # same day, second request of that day
    assert (await gate.check(name, "x")).allowed
    clock.now += 3600  # same day, third request
    day = await gate.check(name, "x")
    assert (day.reason, day.retry_after_seconds) == ("quota_day_exhausted", pytest.approx(75660))
    clock.now += 86400
    assert (await gate.check(name, "x")).allowed


async def test_spending_budget_denies_before_it_would_be_exceeded(redis: RedisStore) -> None:
    name, clock = unique_provider(), Clock(START)
    policy = make_policy(cost_per_request_cents=40, budget_cents_per_day=100, max_concurrency=9)
    gate = make_gatekeeper(redis, {name: policy}, clock=clock)
    assert (await gate.check(name, "x")).allowed  # 40
    assert (await gate.check(name, "x")).allowed  # 80
    denied = await gate.check(name, "x")  # 120 > 100
    assert (denied.allowed, denied.reason) == (False, "budget_day_exhausted")
    assert denied.retry_after_seconds == pytest.approx(86400)
    clock.now += 86400
    assert (await gate.check(name, "x")).allowed


async def test_monthly_budget_denies_until_next_month(redis: RedisStore) -> None:
    name, clock = unique_provider(), Clock(START)  # 2030-01-01
    policy = make_policy(cost_per_request_cents=60, budget_cents_per_month=100, max_concurrency=9)
    gate = make_gatekeeper(redis, {name: policy}, clock=clock)
    assert (await gate.check(name, "x")).allowed
    clock.now += 86400  # new day, same month
    denied = await gate.check(name, "x")
    assert denied.reason == "budget_month_exhausted"
    assert denied.retry_after_seconds == pytest.approx(30 * 86400)  # 30 days left in January
    clock.now = START + 31 * 86400
    assert (await gate.check(name, "x")).allowed


async def test_denied_call_consumes_nothing(redis: RedisStore) -> None:
    name = unique_provider()
    gate = make_gatekeeper(redis, {name: make_policy(requests_per_minute=1, max_concurrency=5)})
    assert (await gate.check(name, "x")).allowed
    for _ in range(3):
        assert not (await gate.check(name, "x")).allowed
    keys = [key async for key in redis.client.scan_iter(f"eshop:gk:out:{name}:req:m:*")]
    assert [await redis.client.get(key) for key in keys] == [b"1"]


async def test_concurrency_limit_denies_and_record_releases_the_slot(redis: RedisStore) -> None:
    name = unique_provider()
    gate = make_gatekeeper(redis, {name: make_policy(max_concurrency=2, requests_per_minute=None)})
    assert (await gate.check(name, "x")).allowed
    assert (await gate.check(name, "x")).allowed
    full = await gate.check(name, "x")
    assert (full.allowed, full.reason) == (False, "concurrency_limit_reached")
    assert full.retry_after_seconds is not None
    await gate.record(name, "x", 1, success=False)  # a failed call still frees its slot
    assert (await gate.check(name, "x")).allowed


async def test_record_with_a_slot_token_frees_the_callers_own_slot(redis: RedisStore) -> None:
    name = unique_provider()
    gate = make_gatekeeper(redis, {name: make_policy(max_concurrency=2, requests_per_minute=None)})
    first, second = await gate.check(name, "x"), await gate.check(name, "x")
    assert first.slot is not None
    assert second.slot is not None
    assert first.slot != second.slot
    # the second (newest) caller finishes: the oldest slot must stay taken
    await gate.record(name, "x", 1, success=True, slot=second.slot)
    assert (await gate.check(name, "x")).allowed
    assert not (await gate.check(name, "x")).allowed  # first's slot is still held
    await gate.record(name, "x", 1, success=True, slot=first.slot)
    assert (await gate.check(name, "x")).allowed
    await gate.record(name, "x", 1, success=True, slot="unknown")  # unknown token: no effect
    assert not (await gate.check(name, "x")).allowed


async def test_crashed_slots_expire_after_the_ttl(redis: RedisStore) -> None:
    name, clock = unique_provider(), Clock()
    policy = make_policy(max_concurrency=1, requests_per_minute=None)
    gate = make_gatekeeper(redis, {name: policy}, clock=clock, slot_ttl=10)
    assert (await gate.check(name, "x")).allowed  # never recorded: the caller crashed
    assert not (await gate.check(name, "x")).allowed
    clock.now += 11
    assert (await gate.check(name, "x")).allowed


async def test_parallel_checks_never_exceed_the_quota(redis: RedisStore) -> None:
    name = unique_provider()
    policy = make_policy(requests_per_minute=7, max_concurrency=100)
    gate = make_gatekeeper(redis, {name: policy})
    decisions = await asyncio.gather(*(gate.check(name, "x") for _ in range(40)))
    assert sum(d.allowed for d in decisions) == 7


async def test_parallel_checks_respect_the_concurrency_limit(redis: RedisStore) -> None:
    name = unique_provider()
    gate = make_gatekeeper(redis, {name: make_policy(max_concurrency=3, requests_per_minute=None)})
    decisions = await asyncio.gather(*(gate.check(name, "x") for _ in range(30)))
    assert sum(d.allowed for d in decisions) == 3


async def test_cost_units_count_against_the_quota(redis: RedisStore) -> None:
    name = unique_provider()
    gate = make_gatekeeper(redis, {name: make_policy(requests_per_minute=5, max_concurrency=9)})
    assert (await gate.check(name, "x", cost=3)).allowed
    assert not (await gate.check(name, "x", cost=3)).allowed
    assert (await gate.check(name, "x", cost=2)).allowed
    assert (await gate.check(name, "x", cost=0)).reason == "invalid_cost"


async def test_counters_live_under_the_acl_prefix(redis: RedisStore) -> None:
    name = unique_provider()
    gate = make_gatekeeper(redis, {name: make_policy()})
    assert (await gate.check(name, "x")).allowed
    keys = [key.decode() async for key in redis.client.scan_iter(f"*{name}*")]
    assert keys
    assert all(key.startswith("eshop:gk:") for key in keys)


async def test_parallel_checks_never_exceed_the_daily_spending_budget(redis: RedisStore) -> None:
    name = unique_provider()
    policy = make_policy(
        cost_per_request_cents=40,
        budget_cents_per_day=200,
        max_concurrency=100,
        requests_per_minute=None,
        requests_per_hour=None,
        requests_per_day=None,
    )
    gate = make_gatekeeper(redis, {name: policy})
    decisions = await asyncio.gather(*(gate.check(name, "x") for _ in range(40)))
    assert sum(d.allowed for d in decisions) == 5  # 5 x 40 cents = the 200 cent budget
