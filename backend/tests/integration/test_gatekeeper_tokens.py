"""AI token budgets (interface for M6) with a mock provider only: no LLM is called."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.platform.gatekeeper import TokenLimits, TokenScope
from app.platform.gatekeeper.fallback import FallbackKind, apply_fallback
from tests.integration.gatekeeper_support import START, Clock, make_gatekeeper, unique_provider

pytestmark = pytest.mark.anyio
LIMITS = TokenLimits(100, 250, 400, FallbackKind.DEGRADED_MESSAGE)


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
