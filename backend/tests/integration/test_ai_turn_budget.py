"""The aggregate per-turn token budget (SHOP-082): every provider call of one turn reserves
against the same Redis counter inside the Gatekeeper's atomic reservation, so a turn can
never exceed `AI_TOKENS_PER_TURN`, streamed or not, whatever the number of retries."""

from __future__ import annotations

import asyncio
import hashlib
import secrets
from collections.abc import AsyncIterator
from dataclasses import replace

import pytest
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.core.settings_gatekeeper import ProviderKind
from app.database.redis import RedisStore, redis_key
from app.integrations.llm.errors import BudgetDenied
from app.integrations.llm.gatekept import GatekeptLlm
from app.integrations.llm.mock import ScriptedMockLlm
from app.integrations.llm.models import LlmRequest, LlmScope, LlmUsage, RawCompletion
from app.integrations.llm.validation import estimate_input_tokens
from app.platform.gatekeeper import (
    Gatekeeper,
    GatekeeperConfig,
    PolicyRegistry,
    TokenLimits,
    TokenPrices,
)
from app.platform.gatekeeper.budget import TokenScope
from app.platform.gatekeeper.fallback import FallbackKind
from tests.integration.assistant_catalog import build_assistant_catalog
from tests.integration.assistant_support import ask, assistant_app, observe
from tests.integration.gatekeeper_support import Clock, make_policy, unique_provider
from tests.integration.test_llm_gatekeeper_redis import ACTUAL, MAX_OUT, USER, PaidFake

pytestmark = pytest.mark.anyio
PRICES = TokenPrices(20_000, 100_000)
RESERVED = estimate_input_tokens("system", USER, None) + MAX_OUT


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """The counters live in Redis."""


@pytest.fixture
async def redis(database_settings: Settings) -> AsyncIterator[RedisStore]:
    store = RedisStore(database_settings)
    yield store
    await store.close()


def limits(per_turn: int, *, real_tokens: int = 1_000_000) -> TokenLimits:
    return TokenLimits(
        10_000, 1_000_000, 10_000_000, FallbackKind.DEGRADED_MESSAGE,
        real_tokens, 1_000_000, per_turn=per_turn,
    )  # fmt: skip


def gate(redis: RedisStore, provider: str, per_turn: int, clock: Clock | None = None) -> Gatekeeper:
    policy = make_policy(
        kind=ProviderKind.LLM,
        external=True,
        max_concurrency=50,
        requests_per_minute=1_000_000,
        requests_per_hour=1_000_000,
        requests_per_day=1_000_000,
    )
    config = GatekeeperConfig(
        registry=PolicyRegistry({provider: policy}),
        external_sources_enabled=False,
        external_llm_enabled=True,
        slot_ttl_seconds=60,
        tokens=limits(per_turn),
        prices=PRICES,
    )
    return Gatekeeper(redis, config, clock=clock or Clock())


def turn_key(provider: str, turn_id: str) -> str:
    digest = hashlib.sha256(turn_id.encode()).hexdigest()[:32]
    return redis_key("gk", "ai", provider, "turn", digest)


async def booked(redis: RedisStore, provider: str, turn_id: str) -> int:
    return int(await redis.client.get(turn_key(provider, turn_id)) or 0)


def new_turn() -> str:
    return secrets.token_hex(12)


async def call(llm: GatekeptLlm, turn_id: str) -> object:
    scope = LlmScope(f"s{secrets.token_hex(3)}", turn_id=turn_id)
    try:
        return await llm.generate_text(
            "system", USER, max_output_tokens=MAX_OUT, timeout=10, scope=scope
        )
    except BudgetDenied as denied:
        return denied


async def test_the_turn_counter_is_atomic_and_scoped_to_one_turn(redis: RedisStore) -> None:
    provider = "mock"
    day = Clock(Clock().now + secrets.randbelow(10_000) * 86_400)  # a UTC day of its own
    gatekeeper = gate(redis, unique_provider(), per_turn=2_500, clock=day)
    turn, other = new_turn(), new_turn()
    scope = TokenScope(provider, "s", None, turn)
    reservations = await asyncio.gather(
        *(gatekeeper.reserve_tokens(scope, 1_000) for _ in range(12))
    )
    allowed = [r for r in reservations if r.decision.allowed]
    denied = [r for r in reservations if not r.decision.allowed]
    assert (len(allowed), len(denied)) == (2, 10)  # 2 x 1,000 fit in 2,500; the rest cannot
    assert {d.decision.reason for d in denied} == {"token_budget_turn"}
    assert await booked(redis, provider, turn) == 2_000  # denials consumed nothing
    assert (
        await gatekeeper.reserve_tokens(TokenScope(provider, "s", None, other), 1_000)
    ).decision.allowed
    await allowed[0].settle(300)  # actual usage frees the unused part of the reservation
    assert await booked(redis, provider, turn) == 1_300
    assert (await gatekeeper.reserve_tokens(scope, 1_000)).decision.allowed
    assert not (await gatekeeper.reserve_tokens(scope, 1_000)).decision.allowed
    assert 0 < await redis.client.ttl(turn_key(provider, turn)) <= 900


async def test_a_scope_without_a_turn_has_no_turn_cap(redis: RedisStore) -> None:
    day = Clock(Clock().now + secrets.randbelow(10_000) * 86_400)
    gatekeeper = gate(redis, unique_provider(), per_turn=1_000, clock=day)
    scope = TokenScope("mock", "s")
    results = [await gatekeeper.reserve_tokens(scope, 900) for _ in range(3)]
    assert all(r.decision.allowed for r in results)


async def test_six_parallel_calls_of_one_turn_cannot_exceed_the_turn_budget(
    redis: RedisStore,
) -> None:
    """The most provider calls a turn can make (intent, explanation, regeneration, each with a
    structured retry) all in flight at once: only what fits the budget reaches the provider."""
    provider = unique_provider()
    fits = 2
    gatekeeper = gate(redis, provider, per_turn=RESERVED * fits + 50)
    fake = PaidFake(provider)
    llm = GatekeptLlm(fake, gatekeeper)
    turn = new_turn()
    tasks = [asyncio.create_task(call(llm, turn)) for _ in range(6)]
    while fake.entered + sum(t.done() for t in tasks) < 6:  # noqa: ASYNC110 - polling counters
        await asyncio.sleep(0.005)
    assert fake.entered == fits
    assert await booked(redis, provider, turn) == RESERVED * fits  # never above the cap
    fake.open.set()
    outcomes = await asyncio.gather(*tasks)
    denied = [o for o in outcomes if isinstance(o, BudgetDenied)]
    assert len(denied) == 6 - fits
    assert {d.reason for d in denied} == {"token_budget_turn"}
    assert len(fake.calls) == fits  # a turn denial makes no provider request
    assert await booked(redis, provider, turn) == fits * ACTUAL.total  # settled to the usage


async def test_sequential_calls_are_charged_their_settled_usage_against_the_turn(
    redis: RedisStore,
) -> None:
    provider = unique_provider()
    gatekeeper = gate(redis, provider, per_turn=RESERVED + 100)
    fake = PaidFake(provider)
    fake.open.set()
    llm, turn = GatekeptLlm(fake, gatekeeper), new_turn()
    first, second, third = [await call(llm, turn) for _ in range(3)]
    assert not isinstance(first, BudgetDenied)
    assert not isinstance(second, BudgetDenied)  # 70 settled + a fresh reservation still fits
    assert isinstance(third, BudgetDenied)  # 140 settled + a fresh reservation does not
    assert await booked(redis, provider, turn) == 2 * ACTUAL.total
    other = new_turn()  # the next turn starts from zero
    assert not isinstance(await call(llm, other), BudgetDenied)


class Reply(BaseModel):
    value: int


async def test_a_structured_retry_reserves_anew_against_the_turn(redis: RedisStore) -> None:
    provider = unique_provider()
    gatekeeper = gate(redis, provider, per_turn=10_000)
    script = ScriptedMockLlm(["not json", '{"value": 1}'])
    script.name, script.is_real = provider, True  # type: ignore[misc]
    llm, turn = GatekeptLlm(script, gatekeeper), new_turn()
    result = await llm.generate_structured(
        Reply,
        "system",
        USER,
        max_output_tokens=MAX_OUT,
        timeout=5,
        scope=LlmScope("s", turn_id=turn),
    )
    assert result.value.value == 1
    assert len(script.calls) == 2
    assert await booked(redis, provider, turn) == result.usage.total  # both attempts, settled


async def test_a_retry_that_no_longer_fits_the_turn_is_denied_without_a_provider_call(
    redis: RedisStore,
) -> None:
    provider = unique_provider()
    first_reserved = estimate_input_tokens("system", USER, Reply) + MAX_OUT
    gatekeeper = gate(redis, provider, per_turn=first_reserved + 10)
    script = ScriptedMockLlm(["not json", '{"value": 1}'])
    script.name, script.is_real = provider, True  # type: ignore[misc]
    llm, turn = GatekeptLlm(script, gatekeeper), new_turn()
    with pytest.raises(BudgetDenied) as caught:
        await llm.generate_structured(
            Reply, "system", USER, max_output_tokens=MAX_OUT, timeout=5,
            scope=LlmScope("s", turn_id=turn),
        )  # fmt: skip
    assert caught.value.reason == "token_budget_turn"
    assert len(script.calls) == 1  # the first attempt was charged; the retry never left
    assert await booked(redis, provider, turn) > 0


async def test_a_cancelled_call_stays_charged_to_the_turn_at_its_estimate(
    redis: RedisStore,
) -> None:
    provider = unique_provider()
    gatekeeper = gate(redis, provider, per_turn=RESERVED + 10)
    fake = PaidFake(provider)
    llm, turn = GatekeptLlm(fake, gatekeeper), new_turn()
    task = asyncio.create_task(call(llm, turn))
    while not fake.entered:  # noqa: ASYNC110 - polling a counter
        await asyncio.sleep(0.005)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await booked(redis, provider, turn) == RESERVED  # sent, so charged in full
    fake.open.set()
    assert isinstance(await call(llm, turn), BudgetDenied)  # and the turn cannot reuse it
    assert len(fake.calls) == 1


async def test_a_timed_out_call_stays_charged_to_the_turn_at_its_estimate(
    redis: RedisStore,
) -> None:
    from app.integrations.errors import Timeout

    provider = unique_provider()
    gatekeeper = gate(redis, provider, per_turn=RESERVED * 3)
    fake = PaidFake(provider)  # never opened: it outlives the timeout
    llm, turn = GatekeptLlm(fake, gatekeeper), new_turn()
    scope = LlmScope("s", turn_id=turn)
    with pytest.raises(Timeout):
        await llm.generate_text(
            "system", USER, max_output_tokens=MAX_OUT, timeout=0.05, scope=scope
        )
    assert await booked(redis, provider, turn) == RESERVED


class ZeroUsage(PaidFake):
    async def complete(self, request: LlmRequest) -> RawCompletion:
        self.calls.append(request)
        return RawCompletion("ok", LlmUsage())


async def test_a_response_reporting_zero_usage_is_charged_the_whole_reservation(
    redis: RedisStore,
) -> None:
    provider = unique_provider()
    gatekeeper = gate(redis, provider, per_turn=RESERVED * 3)
    llm, turn = GatekeptLlm(ZeroUsage(provider), gatekeeper), new_turn()
    assert not isinstance(await call(llm, turn), BudgetDenied)
    assert await booked(redis, provider, turn) == RESERVED  # never refunded


# --- through the assistant ------------------------------------------------------------------


@pytest.fixture
async def catalog(session: AsyncSession) -> None:
    await build_assistant_catalog(session)


async def mock_turn_keys(redis: RedisStore) -> set[str]:
    return {k.decode() async for k in redis.client.scan_iter("eshop:gk:ai:mock:turn:*")}


async def test_a_normal_turn_books_its_calls_on_one_short_lived_turn_counter(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (app, client, _llm):
        metas = observe(app)
        before = await mock_turn_keys(app.state.redis)
        body = (await ask(client, "I need a laptop under $1,500")).json()
        keys = await mock_turn_keys(app.state.redis) - before
        (key,) = keys  # one counter for the whole turn, however many provider calls
        value = int(await app.state.redis.client.get(key))
        ttl = await app.state.redis.client.ttl(key)
    assert body["mode"] == "assistant"
    assert metas[0].llm_calls == 2
    assert value == metas[0].usage.total  # both calls, settled to their usage
    assert 0 < value <= 12_000
    assert 0 < ttl <= 900


async def test_a_turn_denied_by_the_turn_budget_degrades_without_a_provider_call(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (app, client, llm):
        tokens = app.state.gatekeeper._tokens
        tokens.limits = replace(tokens.limits, per_turn=1)  # nothing fits
        body = (await ask(client, "I need a laptop under $1,500")).json()
        assert llm.requests == []  # type: ignore[attr-defined]
    assert body["mode"] == "keyword_fallback"
    assert body["fallback_reason"] == "budget_exhausted"
