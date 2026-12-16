"""Gatekeeper decisions that need no Redis, and fail-closed behaviour when Redis is down."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.settings import Settings
from app.core.settings_gatekeeper import FallbackKind, ProviderKind, ProviderPolicy
from app.database.redis import RedisStore
from app.platform.gatekeeper import (
    FallbackUnavailableError,
    Gatekeeper,
    GatekeeperConfig,
    PolicyRegistry,
    TokenLimits,
    TokenPrices,
    TokenScope,
    apply_fallback,
)
from tests.integration.gatekeeper_support import make_gatekeeper, make_policy

pytestmark = pytest.mark.anyio


class BrokenClient:
    """A Redis client whose every script fails like an unreachable server."""

    def register_script(self, script: str) -> Callable[..., Any]:
        async def run(**_: Any) -> int:
            raise RedisConnectionError("down")

        return run


def broken_store() -> RedisStore:
    store = object.__new__(RedisStore)
    store.client = cast(Any, BrokenClient())
    return store


async def test_unknown_provider_is_denied() -> None:
    gate = make_gatekeeper(broken_store(), {})
    decision = await gate.check("nobody", "list")
    assert (decision.allowed, decision.reason) == (False, "provider_unknown")
    assert decision.fallback == "skip"


async def test_disabled_provider_is_denied_with_its_fallback() -> None:
    policy = make_policy(enabled=False, fallback=FallbackKind.CACHED)
    gate = make_gatekeeper(broken_store(), {"acme": policy})
    decision = await gate.check("ACME", "list")
    assert (decision.reason, decision.fallback) == ("provider_disabled", "cached")


async def test_external_flag_off_denies_external_providers_but_not_mock_ones() -> None:
    providers = {"acme": make_policy(), "local": make_policy(external=False)}
    gate = make_gatekeeper(broken_store(), providers, external=False)
    assert (await gate.check("acme", "list")).reason == "external_sources_disabled"
    assert (await gate.check("unknown", "list")).reason == "external_sources_disabled"
    # The mock provider passes the flag and reaches the (broken) limiter, failing closed.
    assert (await gate.check("local", "list")).reason == "gatekeeper_unavailable"


async def test_operation_not_in_the_allow_list_is_denied() -> None:
    gate = make_gatekeeper(broken_store(), {"acme": make_policy(allowed_operations=("Search",))})
    assert (await gate.check("acme", "delete")).reason == "operation_not_allowed"


async def test_redis_down_fails_closed_for_outbound_calls() -> None:
    gate = make_gatekeeper(broken_store(), {"acme": make_policy()})
    decision = await gate.check("acme", "list")
    assert (decision.allowed, decision.reason) == (False, "gatekeeper_unavailable")
    assert decision.retry_after_seconds is not None
    await gate.record("acme", "list", 1, success=True)  # releasing never raises


async def test_redis_down_fails_closed_for_ai_tokens() -> None:
    gate = make_gatekeeper(broken_store(), {})
    decision = await gate.check_tokens(TokenScope("llm", "s"), 10)
    assert (decision.allowed, decision.reason) == (False, "gatekeeper_unavailable")
    assert decision.fallback == "degraded_message"
    await gate.record_tokens(TokenScope("llm", "s"), 5, reserved=10)


async def test_denials_are_logged_as_security_events_without_request_data(
    caplog: pytest.LogCaptureFixture,
) -> None:
    gate = make_gatekeeper(broken_store(), {})
    with caplog.at_level("WARNING", logger="app.security"):
        await gate.check("nobody", "list")
    record = next(r for r in caplog.records if r.getMessage() == "gatekeeper_denied")
    assert (record.__dict__["provider"], record.__dict__["reason"]) == (
        "nobody",
        "provider_unknown",
    )


async def test_fallback_handler_runs_for_the_matching_hint() -> None:
    async def cached() -> str:
        return "from cache"

    async def skipped() -> str:
        return "skipped"

    handlers = {FallbackKind.CACHED: cached, FallbackKind.SKIP: skipped}
    assert await apply_fallback("cached", handlers) == "from cache"
    assert await apply_fallback(FallbackKind.SKIP, handlers) == "skipped"


@pytest.mark.parametrize("hint", [None, "mock", "unheard-of"])
async def test_missing_or_unknown_fallback_is_reported(hint: str | None) -> None:
    async def cached() -> str:
        return "from cache"

    with pytest.raises(FallbackUnavailableError):
        await apply_fallback(hint, {FallbackKind.CACHED: cached})


def test_registry_needs_both_policy_and_provider_list(
    make_settings: Callable[..., Settings],
) -> None:
    providers = {"acme": {"enabled": True}, "beta": {"enabled": True}, "gamma": {}}
    settings = make_settings(
        gatekeeper_providers=providers, integration_enabled_providers="acme,gamma"
    )
    registry = PolicyRegistry.from_settings(settings)
    flags = {name: policy.enabled for name, policy in registry.providers.items()}
    assert flags == {"acme": True, "beta": False, "gamma": False}
    assert isinstance(
        Gatekeeper(broken_store(), GatekeeperConfig.from_settings(settings)), Gatekeeper
    )


def llm_policy(**values: object) -> ProviderPolicy:
    return make_policy(kind=ProviderKind.LLM, **values)


async def test_llm_provider_needs_its_own_flag_not_the_product_source_flag() -> None:
    providers = {"anthropic": llm_policy()}
    gate = make_gatekeeper(broken_store(), providers, external=True, external_llm=False)
    decision = await gate.check("anthropic", "generate")
    assert (decision.allowed, decision.reason) == (False, "external_llm_disabled")


async def test_llm_flag_alone_passes_the_flag_check_and_reaches_the_limiter() -> None:
    providers = {"anthropic": llm_policy()}
    gate = make_gatekeeper(broken_store(), providers, external=False, external_llm=True)
    # Past the flag check; the (broken) limiter then fails closed.
    assert (await gate.check("anthropic", "generate")).reason == "gatekeeper_unavailable"


async def test_llm_flag_does_not_enable_product_sources_or_unknown_providers() -> None:
    providers = {"acme": make_policy()}
    gate = make_gatekeeper(broken_store(), providers, external=False, external_llm=True)
    assert (await gate.check("acme", "list")).reason == "external_sources_disabled"
    assert (await gate.check("nobody", "list")).reason == "external_sources_disabled"


async def test_disabled_and_unlisted_llm_provider_stays_denied_with_the_flag_on() -> None:
    gate = make_gatekeeper(
        broken_store(), {"anthropic": llm_policy(enabled=False)}, external_llm=True
    )
    assert (await gate.check("anthropic", "generate")).reason == "provider_disabled"
    assert (await gate.check("other", "generate")).reason == "provider_unknown"


async def test_local_llm_policy_with_external_false_needs_no_llm_flag() -> None:
    providers = {"local-llm": llm_policy(external=False)}
    gate = make_gatekeeper(broken_store(), providers, external=False, external_llm=False)
    assert (await gate.check("local-llm", "generate")).reason == "gatekeeper_unavailable"


async def test_real_provider_with_a_zero_daily_budget_is_denied_without_redis() -> None:
    gate = make_gatekeeper(
        broken_store(), {}, tokens=TokenLimits(100, 300, 1000, FallbackKind.DEGRADED_MESSAGE)
    )
    for provider in ("anthropic", "Anthropic "):
        decision = await gate.check_tokens(TokenScope(provider, "s"), 10)
        assert (decision.allowed, decision.reason) == (False, "token_budget_real_provider_off")
        assert decision.retry_after_seconds is None
        assert decision.fallback == "degraded_message"


async def test_real_provider_with_a_budget_and_the_mock_still_fail_closed_without_redis() -> None:
    limits = TokenLimits(100, 300, 1000, FallbackKind.DEGRADED_MESSAGE, 500, 900)
    gate = make_gatekeeper(broken_store(), {}, tokens=limits)
    for provider in ("anthropic", "mock"):
        decision = await gate.check_tokens(TokenScope(provider, "s"), 10)
        assert decision.reason == "gatekeeper_unavailable"


def test_config_defaults_deny_real_providers_and_the_llm_flag() -> None:
    limits = TokenLimits(1, 2, 3, FallbackKind.SKIP)
    config = GatekeeperConfig(PolicyRegistry({}), False, 60, limits)
    assert (limits.real_provider_per_day, config.external_llm_enabled) == (0, False)
    assert (limits.real_provider_cents_per_day, config.prices.output_cents_per_mtok) == (0, 0)


async def test_real_provider_with_tokens_but_no_spending_cap_is_denied_without_redis() -> None:
    limits = TokenLimits(100, 300, 1000, FallbackKind.DEGRADED_MESSAGE, 500, 0)
    gate = make_gatekeeper(broken_store(), {}, tokens=limits)
    decision = await gate.check_tokens(TokenScope("anthropic", "s"), 10, cents=1)
    assert (decision.allowed, decision.reason) == (False, "spend_budget_real_provider_off")
    assert decision.retry_after_seconds is None


def test_token_prices_round_up_to_whole_cents_and_never_go_negative() -> None:
    prices = TokenPrices(input_cents_per_mtok=500, output_cents_per_mtok=2500)
    assert prices.cost_cents(0, 0) == 0
    assert prices.cost_cents(1, 0) == 1  # a fraction of a cent reserves one cent
    assert prices.cost_cents(2000, 800) == 3  # 1.0 + 2.0 cents
    assert prices.cost_cents(1_000_000, 1_000_000) == 3000
    assert prices.cost_cents(-5, -5) == 0
    assert TokenPrices().cost_cents(10_000, 10_000) == 0


def test_the_gatekeeper_prices_calls_from_its_configuration() -> None:
    config = GatekeeperConfig(
        PolicyRegistry({}),
        False,
        60,
        TokenLimits(1, 2, 3, FallbackKind.SKIP),
        TokenPrices(500, 2500),
    )
    assert Gatekeeper(broken_store(), config).cost_cents(4000, 800) == 4


async def test_zero_prices_deny_a_real_provider_without_redis() -> None:
    limits = TokenLimits(100, 300, 1000, FallbackKind.DEGRADED_MESSAGE, 500, 900)
    gate = make_gatekeeper(broken_store(), {}, tokens=limits, prices=TokenPrices())
    assert gate.reserved_cents(TokenScope("anthropic"), 10) is None
    assert gate.reserved_cents(TokenScope("mock"), 10, cents=5) == 0
    decision = await gate.check_tokens(TokenScope("anthropic", "s"), 10)
    assert (decision.allowed, decision.reason) == (False, "spend_price_unknown")
    reservation = await gate.reserve_tokens(TokenScope("anthropic", "s"), 10)
    assert not reservation.decision.allowed
