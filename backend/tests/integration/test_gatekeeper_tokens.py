"""AI token budgets with a mock provider only: no LLM is called."""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import AsyncIterator

import pytest

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.platform.gatekeeper import TokenLimits, TokenScope
from app.platform.gatekeeper.fallback import FallbackKind, apply_fallback
from tests.integration.gatekeeper_support import START, Clock, make_gatekeeper, unique_provider

pytestmark = pytest.mark.anyio
# The unique test providers count as real providers, so the real cap equals the daily cap.
LIMITS = TokenLimits(100, 250, 400, FallbackKind.DEGRADED_MESSAGE, 400, 100_000)


@pytest.fixture
async def redis(database_settings: Settings, live_redis: None) -> AsyncIterator[RedisStore]:
    store = RedisStore(database_settings)
    yield store
    await store.close()


async def mock_llm(gate_allowed: bool) -> str:
    assert gate_allowed, "the mock provider must not be called after a denial"
    return "mock answer"


async def test_request_budget_denies_an_oversized_estimate(redis: RedisStore) -> None:
    gate = make_gatekeeper(redis, {}, tokens=LIMITS)
    scope = TokenScope(unique_provider(), "session-a")
    denied = await gate.check_tokens(scope, 101)
    assert (denied.allowed, denied.reason) == (False, "token_budget_request")
    assert denied.fallback == "degraded_message"


async def test_session_budget_denies_and_settlement_frees_unused_tokens(redis: RedisStore) -> None:
    gate = make_gatekeeper(redis, {}, tokens=LIMITS)
    scope = TokenScope(unique_provider(), "session-a")
    assert (await gate.check_tokens(scope, 100)).allowed
    await gate.record_tokens(scope, 40, reserved=100)  # actual usage was 40
    assert (await gate.check_tokens(scope, 100)).allowed  # 40 + 100
    assert (await gate.check_tokens(scope, 100)).allowed  # 140 + 100
    denied = await gate.check_tokens(scope, 100)  # 240 + 100 > 250
    assert denied.reason == "token_budget_session"
    other = TokenScope(scope.provider, "session-b")
    assert (await gate.check_tokens(other, 100)).allowed  # sessions are independent


async def test_daily_budget_denies_across_sessions_and_rolls_over(redis: RedisStore) -> None:
    clock, provider = Clock(START), unique_provider()
    gate = make_gatekeeper(redis, {}, tokens=LIMITS, clock=clock)
    for session in ("a", "b", "c", "d"):
        assert (await gate.check_tokens(TokenScope(provider, session), 100)).allowed
    denied = await gate.check_tokens(TokenScope(provider, "e"), 1)
    assert denied.reason == "token_budget_day"
    assert denied.retry_after_seconds == pytest.approx(86400)
    clock.now += 86400
    assert (await gate.check_tokens(TokenScope(provider, "e"), 1)).allowed


async def test_releasing_a_reservation_restores_the_budget(redis: RedisStore) -> None:
    gate = make_gatekeeper(redis, {}, tokens=LIMITS)
    scope = TokenScope(unique_provider(), "s")
    assert (await gate.check_tokens(scope, 100)).allowed
    await gate.record_tokens(scope, 0, reserved=100)
    await gate.record_tokens(scope, 0, reserved=100)  # never below zero
    for _ in range(2):
        assert (await gate.check_tokens(scope, 100)).allowed


async def test_parallel_reservations_never_exceed_the_session_budget(redis: RedisStore) -> None:
    gate = make_gatekeeper(redis, {}, tokens=LIMITS)
    scope = TokenScope(unique_provider(), "s")
    decisions = await asyncio.gather(*(gate.check_tokens(scope, 100) for _ in range(20)))
    assert sum(d.allowed for d in decisions) == 2  # 250 // 100


async def test_denied_token_budget_applies_the_fallback_without_calling_the_provider(
    redis: RedisStore,
) -> None:
    gate = make_gatekeeper(redis, {}, tokens=LIMITS)
    scope = TokenScope(unique_provider(), "s")
    calls = 0

    async def answer(estimate: int) -> str:
        nonlocal calls
        decision = await gate.check_tokens(scope, estimate)
        if decision.allowed:
            calls += 1
            return await mock_llm(True)
        return await apply_fallback(decision.fallback, {FallbackKind.DEGRADED_MESSAGE: _degraded})

    assert await answer(100) == "mock answer"
    assert await answer(500) == "The assistant is unavailable right now."
    assert calls == 1


async def _degraded() -> str:
    return "The assistant is unavailable right now."


async def test_real_provider_daily_cap_is_lower_than_the_normal_daily_budget(
    redis: RedisStore,
) -> None:
    limits = TokenLimits(100, 250, 400, FallbackKind.DEGRADED_MESSAGE, 150, 100_000)
    gate = make_gatekeeper(redis, {}, tokens=limits)
    scope = TokenScope(unique_provider(), "s1")
    assert (await gate.check_tokens(scope, 100)).allowed
    denied = await gate.check_tokens(TokenScope(scope.provider, "s2"), 100)  # 200 > 150
    assert (denied.allowed, denied.reason) == (False, "token_budget_day")
    await gate.record_tokens(scope, 10, reserved=100)  # actual usage frees the rest
    assert (await gate.check_tokens(TokenScope(scope.provider, "s2"), 100)).allowed


async def test_mock_provider_ignores_the_real_provider_cap(redis: RedisStore) -> None:
    limits = TokenLimits(100, 250, 400, FallbackKind.DEGRADED_MESSAGE, 0, 0)
    clock = Clock(START + secrets.randbelow(10**5) * 86400)  # a fresh day: shared counter
    gate = make_gatekeeper(redis, {}, tokens=limits, clock=clock)
    tag = secrets.token_hex(4)  # session counters are not day-scoped: keep them unique
    for session in "abcd":  # 400 tokens, the normal daily budget
        assert (await gate.check_tokens(TokenScope("mock", f"{tag}{session}"), 100)).allowed
    denied = await gate.check_tokens(TokenScope("mock", f"{tag}e"), 1)
    assert denied.reason == "token_budget_day"


async def test_parallel_reservations_never_exceed_the_daily_budget_across_sessions(
    redis: RedisStore,
) -> None:
    gate = make_gatekeeper(redis, {}, tokens=LIMITS)
    provider = unique_provider()
    decisions = await asyncio.gather(
        *(gate.check_tokens(TokenScope(provider, f"s{i}"), 100) for i in range(60))
    )
    assert sum(d.allowed for d in decisions) == 4  # 400 // 100
    assert {d.reason for d in decisions if not d.allowed} == {"token_budget_day"}


async def test_parallel_reservations_never_exceed_the_real_provider_cap(
    redis: RedisStore,
) -> None:
    limits = TokenLimits(100, 250, 400, FallbackKind.DEGRADED_MESSAGE, 150, 100_000)
    gate = make_gatekeeper(redis, {}, tokens=limits)
    provider = unique_provider()
    decisions = await asyncio.gather(
        *(gate.check_tokens(TokenScope(provider, f"s{i}"), 50) for i in range(60))
    )
    assert sum(d.allowed for d in decisions) == 3  # 150 // 50, below the daily budget


async def test_parallel_mixed_estimates_never_overshoot_the_budget(redis: RedisStore) -> None:
    gate = make_gatekeeper(redis, {}, tokens=LIMITS)
    provider = unique_provider()
    estimates = [30, 70, 100, 10, 55] * 12
    decisions = await asyncio.gather(
        *(gate.check_tokens(TokenScope(provider, f"s{i}"), e) for i, e in enumerate(estimates))
    )
    admitted = sum(e for e, d in zip(estimates, decisions, strict=True) if d.allowed)
    assert admitted <= 400
