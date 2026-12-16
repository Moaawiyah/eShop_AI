"""The Gatekeeper wrapper: ordering, denial = zero requests, settle, release, cancel, timeout."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.integrations.errors import Timeout
from app.integrations.llm.errors import BudgetDenied, GenerationRefused, RateLimited
from app.integrations.llm.gatekept import GatekeptLlm
from app.integrations.llm.mock import MockLlm, ScriptedMockLlm, synthetic_usage
from app.integrations.llm.models import LlmRequest, LlmScope
from app.integrations.llm.port import LlmProvider
from app.integrations.llm.validation import estimate_input_tokens
from app.platform.outbound_policy import Decision
from tests.integrations.llm.support import (
    SCOPE,
    USER,
    FakeGate,
    Reply,
    Wire,
    gatekept,
    make_provider,
    reply_with,
)

pytestmark = pytest.mark.anyio
VALID = '{"intent": "recommend"}'


class RealisticFake(ScriptedMockLlm):
    """A scripted provider that counts as a real (paid) one for the wrapper."""

    name = "anthropic"
    is_real = True


async def text(
    llm: GatekeptLlm,
    *,
    timeout: float = 5,  # noqa: ASYNC109 - handed to the port
    max_out: int = 100,
    session: str = "s",
) -> Any:
    return await llm.generate_text(
        "system", USER, max_output_tokens=max_out, timeout=timeout, scope=LlmScope(session)
    )


async def test_a_real_provider_is_checked_then_reserved_then_called_then_settled() -> None:
    gate = FakeGate()
    provider = RealisticFake(["hello"])
    result = await text(gatekept(provider, gate))
    assert gate.names() == ["check", "reserve", "settle", "record"]
    assert gate.events[0] == ("check", "anthropic", "generate")
    assert gate.events[3] == ("record", "anthropic", True, "slot-1")
    expected = synthetic_usage(provider.calls[0], "hello").total
    assert gate.events[2][1] == expected == result.usage.total
    assert (gate.held_tokens, gate.held_cents) == (expected, gate.events[2][2])  # settled to actual


async def test_the_reservation_is_estimated_from_input_size_plus_the_output_cap() -> None:
    gate = FakeGate()
    await text(gatekept(RealisticFake(["x"]), gate), max_out=123)
    estimate = estimate_input_tokens("system", USER, None) + 123
    assert gate.events[1][:4] == ("reserve", "anthropic", "s", estimate)
    assert gate.events[1][4] == gate.cost_cents(estimate - 123, 123) > 0


async def test_the_mock_uses_token_budgets_only() -> None:
    gate = FakeGate()
    await text(gatekept(MockLlm(), gate))
    assert gate.names() == ["reserve", "settle"]  # no outbound check, no slot
    assert gate.events[0][1] == "mock"  # zero cents
    assert gate.events[0][4] == 0


async def test_a_denied_check_makes_zero_requests_and_reserves_nothing() -> None:
    wire = Wire(reply_with("messages_success.json"))
    gate = FakeGate(check=Decision.deny("provider_disabled", fallback="degraded_message"))
    with pytest.raises(BudgetDenied) as raised:
        await text(gatekept(make_provider(wire), gate))
    assert wire.requests == []
    assert gate.names() == ["check"]
    assert (raised.value.reason, raised.value.fallback) == ("provider_disabled", "degraded_message")


async def test_a_denied_reservation_makes_zero_requests_and_frees_the_slot() -> None:
    wire = Wire(reply_with("messages_success.json"))
    gate = FakeGate(reserve=Decision.deny("spend_budget_day", retry_after_seconds=60.0))
    with pytest.raises(BudgetDenied) as raised:
        await text(gatekept(make_provider(wire), gate))
    assert wire.requests == []
    assert gate.names() == ["check", "reserve", "record"]
    assert gate.events[-1] == ("record", "anthropic", False, "slot-1")
    assert (gate.held_tokens, gate.held_cents) == (0, 0)
    assert (raised.value.reason, raised.value.retry_after) == ("spend_budget_day", 60.0)


async def test_a_denied_mock_call_never_reaches_the_provider() -> None:
    provider = ScriptedMockLlm(["never"])
    with pytest.raises(BudgetDenied):
        await text(gatekept(provider, FakeGate(reserve=Decision.deny("token_budget_day"))))
    assert provider.calls == []


async def test_a_provider_error_releases_everything() -> None:
    gate = FakeGate()
    with pytest.raises(RateLimited):
        await text(gatekept(RealisticFake([RateLimited("429", retry_after=4)]), gate))
    assert gate.names() == ["check", "reserve", "release", "record"]
    assert gate.events[-1][2] is False
    assert (gate.held_tokens, gate.held_cents) == (0, 0)


async def test_a_refused_generation_is_released_not_charged() -> None:
    gate = FakeGate()
    refusal = GenerationRefused("refused", stop_reason="refusal")
    with pytest.raises(GenerationRefused):
        await text(gatekept(RealisticFake([refusal]), gate))
    assert (gate.held_tokens, gate.held_cents) == (0, 0)


async def test_the_timeout_is_enforced_per_call_and_releases() -> None:
    gate = FakeGate()

    async def hang(request: LlmRequest) -> str:
        await asyncio.sleep(30)
        return "late"

    with pytest.raises(Timeout):
        await text(gatekept(RealisticFake([hang]), gate), timeout=0.05)
    assert gate.names() == ["check", "reserve", "release", "record"]
    assert (gate.held_tokens, gate.held_cents) == (0, 0)


async def test_cancellation_propagates_and_releases_the_reservation_and_slot() -> None:
    gate = FakeGate()
    started = asyncio.Event()

    async def hang(request: LlmRequest) -> str:
        started.set()
        await asyncio.sleep(30)
        return "late"

    task = asyncio.create_task(text(gatekept(RealisticFake([hang]), gate)))
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert gate.names() == ["check", "reserve", "release", "record"]
    assert gate.events[-1][2] is False
    assert (gate.held_tokens, gate.held_cents) == (0, 0)


async def test_cancellation_while_the_reservation_is_in_flight_still_releases_it() -> None:
    gate = FakeGate()
    reached = asyncio.Event()
    proceed = asyncio.Event()
    original = gate.reserve_tokens

    async def slow_reserve(*args: Any, **kwargs: Any) -> Any:
        reached.set()
        await proceed.wait()
        return await original(*args, **kwargs)

    gate.reserve_tokens = slow_reserve  # type: ignore[method-assign]
    provider = RealisticFake(["never"])
    task = asyncio.create_task(text(gatekept(provider, gate)))
    await asyncio.wait_for(reached.wait(), 5)
    task.cancel()
    await asyncio.sleep(0)
    proceed.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert provider.calls == []
    assert (gate.held_tokens, gate.held_cents) == (0, 0)
    assert "release" in gate.names()
    assert gate.names()[-1] == "record"


async def test_a_failed_reservation_call_while_cancelled_leaves_nothing_held() -> None:
    gate = FakeGate()
    reached = asyncio.Event()

    async def broken_reserve(*args: Any, **kwargs: Any) -> Any:
        reached.set()
        await asyncio.sleep(0.05)
        raise RuntimeError("redis exploded")

    gate.reserve_tokens = broken_reserve  # type: ignore[method-assign]
    task = asyncio.create_task(text(gatekept(RealisticFake(["never"]), gate)))
    await asyncio.wait_for(reached.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert gate.names()[-1] == "record"


async def test_each_validation_attempt_is_budgeted_and_settled_separately() -> None:
    gate = FakeGate()
    provider = RealisticFake(["not json", VALID])
    result = await gatekept(provider, gate).generate_structured(
        Reply, "s", USER, max_output_tokens=100, timeout=5, scope=SCOPE
    )
    assert gate.names() == ["check", "reserve", "settle", "record"] * 2
    assert result.usage.total == sum(e[1] for e in gate.events if e[0] == "settle")


async def test_a_second_failure_after_an_invalid_first_reply_releases_the_second_attempt() -> None:
    gate = FakeGate()
    provider = RealisticFake(["not json", RateLimited("429")])
    with pytest.raises(RateLimited):
        await gatekept(provider, gate).generate_structured(
            Reply, "s", USER, max_output_tokens=100, timeout=5, scope=SCOPE
        )
    assert gate.names().count("settle") == 1
    assert gate.names().count("release") == 1


async def test_the_scope_carries_the_session_and_the_provider_name() -> None:
    gate = FakeGate()
    await text(gatekept(MockLlm(), gate), session="conversation-9")
    assert gate.events[0][1:3] == ("mock", "conversation-9")


def test_repr_exposes_provider_and_model_only() -> None:
    llm: LlmProvider = RealisticFake([])
    assert (
        repr(GatekeptLlm(llm, FakeGate()))
        == "GatekeptLlm(provider='anthropic', model='mock-scripted')"
    )
