"""Atomic token and cents reservations for real providers (ADR-0020, SHOP-065)."""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import AsyncIterator

import pytest

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.platform.gatekeeper import Gatekeeper, TokenLimits, TokenPrices, TokenScope
from app.platform.gatekeeper.fallback import FallbackKind
from tests.integration.gatekeeper_support import (
    START,
    Clock,
    make_gatekeeper,
    make_policy,
    unique_provider,
)

pytestmark = pytest.mark.anyio
# request 100, session 1000, day 1000 tokens; real cap 400 tokens and 50 cents a day.
LIMITS = TokenLimits(100, 1000, 1000, FallbackKind.DEGRADED_MESSAGE, 400, 50)


@pytest.fixture
async def redis(database_settings: Settings, live_redis: None) -> AsyncIterator[RedisStore]:
    store = RedisStore(database_settings)
    yield store
    await store.close()


def gate_for(redis: RedisStore) -> Gatekeeper:
    return make_gatekeeper(redis, {}, tokens=LIMITS)


async def test_parallel_reservations_never_exceed_the_cents_cap(redis: RedisStore) -> None:
    gate, provider = gate_for(redis), unique_provider()
    decisions = await asyncio.gather(
        *(gate.check_tokens(TokenScope(provider, f"s{i}"), 10, cents=7) for i in range(60))
    )
    assert sum(d.allowed for d in decisions) == 7  # 7 x 7 = 49 <= 50 cents < 56
    assert {d.reason for d in decisions if not d.allowed} == {"spend_budget_day"}


async def test_parallel_reservations_never_exceed_the_token_cap_with_cents_to_spare(
    redis: RedisStore,
) -> None:
    gate, provider = gate_for(redis), unique_provider()
    decisions = await asyncio.gather(
        *(gate.check_tokens(TokenScope(provider, f"s{i}"), 100, cents=1) for i in range(60))
    )
    assert sum(d.allowed for d in decisions) == 4  # 400 token cap, 4 cents spent
    assert {d.reason for d in decisions if not d.allowed} == {"token_budget_day"}


async def test_a_denial_on_either_budget_consumes_neither(redis: RedisStore) -> None:
    gate, provider = gate_for(redis), unique_provider()
    scope = TokenScope(provider, "s")
    assert (await gate.check_tokens(scope, 100, cents=45)).allowed
    assert (await gate.check_tokens(scope, 10, cents=10)).reason == "spend_budget_day"
    assert (await gate.check_tokens(scope, 10, cents=5)).allowed  # tokens untouched by denial
    await gate.record_tokens(scope, 0, reserved=100, reserved_cents=45)  # free the big call
    # 10 tokens and 5 cents are held. Had the denied call kept its 10 tokens, the last 90
    # below would not fit the 400-token cap.
    for session, size in (("t", 100), ("u", 100), ("v", 100), ("w", 90)):
        assert (await gate.check_tokens(TokenScope(provider, session), size, cents=0)).allowed
    assert (await gate.check_tokens(TokenScope(provider, "x"), 1)).reason == "token_budget_day"


async def test_settlement_charges_the_actual_tokens_and_cents(redis: RedisStore) -> None:
    gate, provider = gate_for(redis), unique_provider()
    scope = TokenScope(provider, "s")
    assert (await gate.check_tokens(scope, 100, cents=40)).allowed
    await gate.record_tokens(scope, 20, reserved=100, actual_cents=3, reserved_cents=40)
    # 3 of 50 cents and 20 of 400 tokens are used: 47 cents and 380 tokens remain.
    assert (await gate.check_tokens(TokenScope(provider, "t"), 100, cents=47)).allowed
    assert (await gate.check_tokens(TokenScope(provider, "u"), 100, cents=1)).reason == (
        "spend_budget_day"
    )


async def test_the_policy_daily_budget_lowers_the_cents_cap(redis: RedisStore) -> None:
    provider = unique_provider()
    gate = make_gatekeeper(redis, {provider: make_policy(budget_cents_per_day=10)}, tokens=LIMITS)
    assert (await gate.check_tokens(TokenScope(provider, "s"), 10, cents=10)).allowed
    assert (await gate.check_tokens(TokenScope(provider, "t"), 10, cents=1)).reason == (
        "spend_budget_day"
    )


async def test_the_mock_provider_spends_no_cents(redis: RedisStore) -> None:
    gate = make_gatekeeper(redis, {}, tokens=TokenLimits(100, 1000, 1000, FallbackKind.SKIP))
    tag = secrets.token_hex(4)
    for i in range(3):  # the mock has no cents cap: the cents argument is ignored
        assert (await gate.check_tokens(TokenScope("mock", f"{tag}{i}"), 1, cents=999)).allowed


async def test_the_reservation_guard_releases_after_an_error(redis: RedisStore) -> None:
    gate, provider = gate_for(redis), unique_provider()
    scope = TokenScope(provider, "s")

    async def failing_call() -> None:
        async with await gate.reserve_tokens(scope, 100, cents=50) as reservation:
            assert reservation.decision.allowed
            raise RuntimeError("provider failed")

    with pytest.raises(RuntimeError):
        await failing_call()
    async with await gate.reserve_tokens(scope, 100, cents=50) as again:
        assert again.decision.allowed  # the full budgets were handed back
        await again.settle(30, 2)
    assert (await gate.check_tokens(scope, 100, cents=48)).allowed
    assert not (await gate.check_tokens(scope, 100, cents=1)).allowed


async def test_the_reservation_guard_releases_after_cancellation(redis: RedisStore) -> None:
    gate, provider = gate_for(redis), unique_provider()
    scope = TokenScope(provider, "s")
    entered = asyncio.Event()

    async def call() -> None:
        async with await gate.reserve_tokens(scope, 100, cents=50):
            entered.set()
            await asyncio.sleep(60)  # the provider call

    task = asyncio.create_task(call())
    await asyncio.wait_for(entered.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    async with await gate.reserve_tokens(scope, 100, cents=50) as again:
        assert again.decision.allowed


async def test_a_denied_reservation_holds_nothing_and_settle_is_a_no_op(
    redis: RedisStore,
) -> None:
    gate, provider = gate_for(redis), unique_provider()
    scope = TokenScope(provider, "s")
    assert (await gate.check_tokens(scope, 100, cents=50)).allowed
    async with await gate.reserve_tokens(scope, 100, cents=1) as denied:
        assert not denied.decision.allowed
        await denied.settle(0, 0)  # must not credit anything back
    assert (await gate.check_tokens(TokenScope(provider, "t"), 10, cents=1)).reason == (
        "spend_budget_day"
    )


async def test_settling_twice_counts_once(redis: RedisStore) -> None:
    gate, provider = gate_for(redis), unique_provider()
    scope = TokenScope(provider, "s")
    async with await gate.reserve_tokens(scope, 100, cents=50) as reservation:
        await reservation.settle(100, 50)
        await reservation.settle(0, 0)
    assert not (await gate.check_tokens(scope, 10, cents=1)).allowed


async def test_token_priced_estimate_feeds_the_reservation(redis: RedisStore) -> None:
    prices = TokenPrices(500, 2500)
    cents = prices.cost_cents(2000, 800)  # 3 cents
    gate, provider = gate_for(redis), unique_provider()
    decisions = await asyncio.gather(
        *(gate.check_tokens(TokenScope(provider, f"s{i}"), 10, cents=cents) for i in range(40))
    )
    assert sum(d.allowed for d in decisions) == 16  # 16 x 3 = 48 <= 50


async def test_omitting_cents_for_a_real_provider_still_reserves_the_priced_cost(
    redis: RedisStore,
) -> None:
    prices = TokenPrices(input_cents_per_mtok=500_000, output_cents_per_mtok=1_000_000)
    gate = make_gatekeeper(redis, {}, tokens=LIMITS, prices=prices)
    provider = unique_provider()
    assert gate.reserved_cents(TokenScope(provider), 10, 0) == 10  # 10 tokens x 1 cent
    decisions = await asyncio.gather(  # cents omitted: each still holds 10 of the 50 cents
        *(gate.check_tokens(TokenScope(provider, f"s{i}"), 10) for i in range(30))
    )
    assert sum(d.allowed for d in decisions) == 5
    assert {d.reason for d in decisions if not d.allowed} == {"spend_budget_day"}


async def test_a_call_whose_priced_cost_exceeds_the_cap_is_denied(redis: RedisStore) -> None:
    prices = TokenPrices(input_cents_per_mtok=1_000_000, output_cents_per_mtok=1_000_000)
    gate = make_gatekeeper(redis, {}, tokens=LIMITS, prices=prices)
    denied = await gate.check_tokens(TokenScope(unique_provider(), "s"), 51)  # 51 > 50 cents
    assert (denied.allowed, denied.reason) == (False, "spend_budget_day")


async def test_a_caller_cannot_lower_the_priced_cost_by_passing_less(redis: RedisStore) -> None:
    prices = TokenPrices(input_cents_per_mtok=1_000_000, output_cents_per_mtok=1_000_000)
    gate = make_gatekeeper(redis, {}, tokens=LIMITS, prices=prices)
    scope = TokenScope(unique_provider(), "s")
    assert gate.reserved_cents(scope, 30, cents=5) == 30
    assert gate.reserved_cents(scope, 30, cents=40) == 40  # a higher estimate is honoured
    async with await gate.reserve_tokens(scope, 30, cents=1) as reservation:
        assert reservation.decision.allowed
        await reservation.settle(30, 30)
    assert not (await gate.check_tokens(scope, 21)).allowed  # 30 + 21 > 50


async def test_the_reservation_guard_releases_the_effective_cents(redis: RedisStore) -> None:
    prices = TokenPrices(input_cents_per_mtok=1_000_000, output_cents_per_mtok=1_000_000)
    gate = make_gatekeeper(redis, {}, tokens=LIMITS, prices=prices)
    scope = TokenScope(unique_provider(), "s")
    async with await gate.reserve_tokens(scope, 50):  # cents omitted: 50 reserved
        pass  # left without settling: released
    assert (await gate.check_tokens(scope, 50)).allowed  # the full cap is free again


async def test_zero_prices_deny_a_real_provider_but_not_the_mock(redis: RedisStore) -> None:
    gate = make_gatekeeper(redis, {}, tokens=LIMITS, prices=TokenPrices())
    for prices in (TokenPrices(), TokenPrices(500, 0), TokenPrices(0, 500)):
        gate = make_gatekeeper(redis, {}, tokens=LIMITS, prices=prices)
        denied = await gate.check_tokens(TokenScope(unique_provider(), "s"), 10, cents=1)
        assert (denied.allowed, denied.reason) == (False, "spend_price_unknown")
        assert denied.retry_after_seconds is None
    tag = secrets.token_hex(4)
    assert (await gate.check_tokens(TokenScope("mock", f"{tag}a"), 10)).allowed


def monthly_gate(
    redis: RedisStore, provider: str, month_cap: int, clock: Clock | None = None
) -> Gatekeeper:
    policy = make_policy(budget_cents_per_month=month_cap)
    return make_gatekeeper(redis, {provider: policy}, tokens=LIMITS, clock=clock)


async def test_the_monthly_cap_denies_a_token_priced_reservation(redis: RedisStore) -> None:
    provider = unique_provider()
    gate = monthly_gate(redis, provider, 20)
    assert (await gate.check_tokens(TokenScope(provider, "a"), 10, cents=15)).allowed
    denied = await gate.check_tokens(TokenScope(provider, "b"), 10, cents=6)  # 21 > 20
    assert (denied.allowed, denied.reason) == (False, "spend_budget_month")
    assert denied.retry_after_seconds is not None
    assert denied.retry_after_seconds > 86400 * 27  # to the start of next month, not tomorrow
    assert (await gate.check_tokens(TokenScope(provider, "c"), 10, cents=5)).allowed  # exactly 20


async def test_a_flat_cost_check_and_token_reservations_share_the_monthly_counter(
    redis: RedisStore,
) -> None:
    provider = unique_provider()
    policy = make_policy(cost_per_request_cents=12, budget_cents_per_month=20, max_concurrency=9)
    gate = make_gatekeeper(redis, {provider: policy}, tokens=LIMITS)
    assert (await gate.check(provider, "generate")).allowed  # 12 of 20 cents this month
    denied = await gate.check_tokens(TokenScope(provider, "s"), 10, cents=9)
    assert denied.reason == "spend_budget_month"
    assert (await gate.check_tokens(TokenScope(provider, "s"), 10, cents=8)).allowed
    assert (await gate.check(provider, "generate")).reason == "budget_month_exhausted"


async def test_settlement_and_release_adjust_the_monthly_counter(redis: RedisStore) -> None:
    provider = unique_provider()
    gate = monthly_gate(redis, provider, 20)
    scope = TokenScope(provider, "s")
    assert (await gate.check_tokens(scope, 10, cents=18)).allowed
    assert (await gate.check_tokens(scope, 10, cents=5)).reason == "spend_budget_month"
    await gate.record_tokens(scope, 10, reserved=10, actual_cents=4, reserved_cents=18)  # settle
    assert (await gate.check_tokens(scope, 10, cents=16)).allowed  # 4 + 16 = 20
    assert (await gate.check_tokens(scope, 10, cents=1)).reason == "spend_budget_month"
    await gate.record_tokens(scope, 0, reserved=10, actual_cents=0, reserved_cents=16)  # release
    assert (await gate.check_tokens(scope, 10, cents=16)).allowed  # freed again


async def test_the_guard_releases_the_monthly_counter_after_an_error(redis: RedisStore) -> None:
    provider = unique_provider()
    gate = monthly_gate(redis, provider, 20)
    scope = TokenScope(provider, "s")

    async def failing_call() -> None:
        async with await gate.reserve_tokens(scope, 10, cents=20):
            raise RuntimeError("provider failed")

    with pytest.raises(RuntimeError):
        await failing_call()
    assert (await gate.check_tokens(scope, 10, cents=20)).allowed


async def test_parallel_reservations_never_exceed_the_monthly_cap(redis: RedisStore) -> None:
    provider = unique_provider()
    gate = monthly_gate(redis, provider, 23)  # below the 50 cent daily cap
    decisions = await asyncio.gather(
        *(gate.check_tokens(TokenScope(provider, f"s{i}"), 10, cents=4) for i in range(60))
    )
    assert sum(d.allowed for d in decisions) == 5  # 5 x 4 = 20 <= 23 < 24
    assert {d.reason for d in decisions if not d.allowed} == {"spend_budget_month"}


async def test_the_day_boundary_keeps_the_month_and_the_month_boundary_resets_it(
    redis: RedisStore,
) -> None:
    provider, clock = unique_provider(), Clock(START)  # 2030-01-01 00:00 UTC
    gate = monthly_gate(redis, provider, 30, clock)
    assert (await gate.check_tokens(TokenScope(provider, "a"), 10, cents=30)).allowed
    assert (await gate.check_tokens(TokenScope(provider, "b"), 10, cents=1)).reason == (
        "spend_budget_month"
    )
    clock.now += 86400  # Jan 2: the daily counters are fresh, the month is not
    assert (await gate.check_tokens(TokenScope(provider, "c"), 10, cents=1)).reason == (
        "spend_budget_month"
    )
    clock.now += 30 * 86400  # Feb 1
    assert (await gate.check_tokens(TokenScope(provider, "d"), 10, cents=30)).allowed


async def test_a_month_cap_on_another_provider_is_not_shared(redis: RedisStore) -> None:
    first, second = unique_provider(), unique_provider()
    gate = make_gatekeeper(
        redis,
        {first: make_policy(budget_cents_per_month=5), second: make_policy()},
        tokens=LIMITS,
    )
    assert (await gate.check_tokens(TokenScope(first, "a"), 10, cents=5)).allowed
    assert (await gate.check_tokens(TokenScope(second, "a"), 10, cents=20)).allowed
