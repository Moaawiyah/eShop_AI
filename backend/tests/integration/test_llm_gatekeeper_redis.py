"""The LLM wrapper against the real Gatekeeper and Redis (ADR-0020 decisions 4, 8 and 11).

A fake provider that counts as a real (paid) one stands in for the adapter: the wrapper is
provider-agnostic, and no request leaves the machine. Each test uses a unique provider name
(and a unique UTC day for the mock) so the shared Redis counters never collide.
"""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest

from app.core.settings import Settings
from app.core.settings_gatekeeper import ProviderKind
from app.database.redis import RedisStore, redis_key
from app.integrations.llm.errors import (
    BudgetDenied,
    Charge,
    GenerationRefused,
    RateLimited,
    charged,
)
from app.integrations.llm.gatekept import GatekeptLlm
from app.integrations.llm.mock import MockLlm, ScriptedMockLlm, synthetic_usage
from app.integrations.llm.models import LlmMessage, LlmRequest, LlmScope, LlmUsage, RawCompletion
from app.integrations.llm.validation import estimate_input_tokens
from app.platform.gatekeeper import (
    Gatekeeper,
    GatekeeperConfig,
    PolicyRegistry,
    TokenLimits,
    TokenPrices,
)
from app.platform.gatekeeper.fallback import FallbackKind
from app.platform.gatekeeper.quota import spend_day_key
from tests.integration.gatekeeper_support import Clock, make_policy, unique_provider

pytestmark = pytest.mark.anyio
USER = (LlmMessage(role="user", content="a laptop for video editing under $1,500"),)
MAX_OUT = 100
PRICES = TokenPrices(20_000, 100_000)  # cents per million tokens
CALLS = 40
ACTUAL = LlmUsage(input_tokens=50, output_tokens=20)  # 70 tokens, 3 cents each


@pytest.fixture
async def redis(database_settings: Settings, live_redis: None) -> AsyncIterator[RedisStore]:
    store = RedisStore(database_settings)
    yield store
    await store.close()


class PaidFake(ScriptedMockLlm):
    """Counts as a real provider (any name but mock/llm), settles to fixed usage, can be held."""

    is_real = True

    def __init__(self, name: str) -> None:
        super().__init__([])
        self.name = name
        self.entered = 0
        self.running = 0
        self.peak = 0
        self.open = asyncio.Event()

    async def complete(self, request: LlmRequest) -> RawCompletion:
        self.calls.append(request)
        self.entered += 1
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            await self.open.wait()
        finally:
            self.running -= 1
        return RawCompletion("ok", ACTUAL)


def gatekeeper(
    redis: RedisStore, provider: str, *, tokens: TokenLimits, clock: Clock | None = None
) -> Gatekeeper:
    policy = make_policy(
        kind=ProviderKind.LLM,
        external=True,
        max_concurrency=CALLS + 5,
        requests_per_minute=1_000_000,
        requests_per_hour=1_000_000,
        requests_per_day=1_000_000,
    )
    config = GatekeeperConfig(
        registry=PolicyRegistry({provider: policy}),
        external_sources_enabled=False,  # the product-source flag must not matter for an LLM
        external_llm_enabled=True,
        slot_ttl_seconds=60,
        tokens=tokens,
        prices=PRICES,
    )
    return Gatekeeper(redis, config, clock=clock or Clock())


def limits(real_tokens: int, real_cents: int) -> TokenLimits:
    return TokenLimits(
        1_000,
        100_000,
        100_000,
        FallbackKind.DEGRADED_MESSAGE,
        min(real_tokens, 100_000),
        real_cents,
    )


async def read(redis: RedisStore, key: str) -> int:
    return int(await redis.client.get(key) or 0)


def day_key(provider: str, clock: Clock) -> str:
    return redis_key(
        "gk", "ai", provider, "day", datetime.fromtimestamp(clock(), UTC).strftime("%Y%m%d")
    )


async def call(llm: GatekeptLlm, session: str) -> object:
    try:
        return await llm.generate_text(
            "system", USER, max_output_tokens=MAX_OUT, timeout=10, scope=LlmScope(session)
        )
    except BudgetDenied as denied:
        return denied


@pytest.mark.parametrize("binding", ["tokens", "cents"])
async def test_parallel_calls_never_over_admit_and_the_totals_equal_the_actual_usage(
    redis: RedisStore, binding: str
) -> None:
    provider, clock = unique_provider(), Clock()
    estimate_in = estimate_input_tokens("system", USER, None)
    reserved_tokens = estimate_in + MAX_OUT
    reserved_cents = PRICES.ceiling_cents(reserved_tokens)  # the Gatekeeper's own floor
    fits = 7
    token_cap = reserved_tokens * fits + 5 if binding == "tokens" else 100_000
    cents_cap = reserved_cents * fits + 1 if binding == "cents" else 100_000
    gate = gatekeeper(redis, provider, tokens=limits(token_cap, cents_cap), clock=clock)
    fake = PaidFake(provider)
    llm = GatekeptLlm(fake, gate)

    tasks = [asyncio.create_task(call(llm, f"s{i}")) for i in range(CALLS)]
    while fake.entered + sum(t.done() for t in tasks) < CALLS:  # noqa: ASYNC110 - polling counters
        await asyncio.sleep(0.005)
    assert fake.entered == fits  # the cap fits fewer than CALLS, and no call over-admitted
    fake.open.set()
    outcomes = await asyncio.gather(*tasks)

    denied = [o for o in outcomes if isinstance(o, BudgetDenied)]
    assert len(denied) == CALLS - fits
    assert {d.reason for d in denied} == {
        "token_budget_day" if binding == "tokens" else "spend_budget_day"
    }
    assert len(fake.calls) == fits  # a denial made no provider call
    assert fake.peak == fits
    assert await read(redis, day_key(provider, clock)) == fits * ACTUAL.total
    assert await read(redis, spend_day_key(provider, clock())) == fits * PRICES.cost_cents(
        ACTUAL.input_total, ACTUAL.output_tokens
    )
    for _ in range(CALLS + 5):  # every concurrency slot was handed back
        assert (await gate.check(provider, "generate")).allowed


async def test_cancellation_keeps_the_estimate_charged_and_frees_the_slot(
    redis: RedisStore,
) -> None:
    provider, clock = unique_provider(), Clock()
    gate = gatekeeper(redis, provider, tokens=limits(10_000, 10_000), clock=clock)
    fake = PaidFake(provider)
    task = asyncio.create_task(call(GatekeptLlm(fake, gate), "s"))
    while not fake.entered:  # noqa: ASYNC110 - polling a counter
        await asyncio.sleep(0.005)
    held_tokens = await read(redis, day_key(provider, clock))
    held_cents = await read(redis, spend_day_key(provider, clock()))
    assert held_tokens > 0
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    # the request may already have been billed: the reservation is settled to the estimate
    assert await read(redis, day_key(provider, clock)) == held_tokens
    assert await read(redis, spend_day_key(provider, clock())) == held_cents > 0
    for _ in range(CALLS + 5):  # but every concurrency slot was handed back
        assert (await gate.check(provider, "generate")).allowed


async def test_failures_are_charged_or_released_in_redis_as_classified(
    redis: RedisStore,
) -> None:
    provider, clock = unique_provider(), Clock()
    gate = gatekeeper(redis, provider, tokens=limits(10_000, 10_000), clock=clock)

    async def fail(error: BaseException) -> None:
        scripted = ScriptedMockLlm([error])
        scripted.name, scripted.is_real = provider, True  # type: ignore[misc]
        with pytest.raises(type(error)):
            await GatekeptLlm(scripted, gate).generate_text(
                "system", USER, max_output_tokens=MAX_OUT, timeout=5, scope=LlmScope("s")
            )

    await fail(charged(RateLimited("429"), Charge.RELEASE))  # never reached the provider
    assert await read(redis, day_key(provider, clock)) == 0
    assert await read(redis, spend_day_key(provider, clock())) == 0

    refusal = GenerationRefused("refused", stop_reason="refusal", usage=ACTUAL)
    await fail(refusal)  # a response arrived: its usage is charged
    assert await read(redis, day_key(provider, clock)) == ACTUAL.total
    assert await read(redis, spend_day_key(provider, clock())) == PRICES.cost_cents(
        ACTUAL.input_total, ACTUAL.output_tokens
    )

    before = await read(redis, day_key(provider, clock))
    await fail(RuntimeError("connection lost after send"))  # unknown: the estimate stays
    estimate = estimate_input_tokens("system", USER, None) + MAX_OUT
    assert await read(redis, day_key(provider, clock)) == before + estimate
    for _ in range(CALLS + 5):
        assert (await gate.check(provider, "generate")).allowed


async def test_the_default_real_provider_budget_of_zero_denies_before_any_call(
    redis: RedisStore,
) -> None:
    provider = unique_provider()
    gate = gatekeeper(redis, provider, tokens=limits(0, 0))
    fake = PaidFake(provider)
    outcome = await call(GatekeptLlm(fake, gate), "s")
    assert isinstance(outcome, BudgetDenied)
    assert outcome.reason == "token_budget_real_provider_off"
    assert fake.calls == []
    assert fake.entered == 0


async def test_the_mock_goes_through_the_normal_token_budgets_deterministically(
    redis: RedisStore,
) -> None:
    clock = Clock(Clock().now + secrets.randbelow(10_000) * 86_400)  # a day of its own
    estimate = estimate_input_tokens("system", USER, None) + MAX_OUT
    tokens = TokenLimits(1_000, 100_000, 3 * estimate, FallbackKind.DEGRADED_MESSAGE)
    provider = MockLlm()
    gate = gatekeeper(redis, unique_provider(), tokens=tokens, clock=clock)
    llm = GatekeptLlm(provider, gate)
    request = LlmRequest("system", USER, MAX_OUT, 10)
    per_call = synthetic_usage(request, (await provider.complete(request)).text).total
    admitted = (2 * estimate) // per_call + 1  # call k fits while (k - 1) * used + estimate <= day
    outcomes = [await call(llm, "s") for _ in range(admitted + 3)]
    assert [isinstance(o, BudgetDenied) for o in outcomes] == [False] * admitted + [True] * 3
    assert await read(redis, day_key("mock", clock)) == admitted * per_call
