"""Fail-closed accounting on the real adapter and a counting transport.

After a request reached the provider the budget is charged (reported usage, else the reserved
estimate); only calls that provably never left (denial, SSRF block, connect failure, HTTP error
envelope) release. Each case checks the request count and the held token and cents totals.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import httpx2
import pytest

from app.integrations.errors import (
    InvalidRequest,
    InvalidResponse,
    ResponseTooLarge,
    SsrfBlocked,
    Timeout,
    Unavailable,
)
from app.integrations.llm.errors import (
    BudgetDenied,
    GenerationRefused,
    InvalidModelOutput,
    RateLimited,
)
from app.integrations.llm.models import LlmScope
from app.integrations.llm.validation import estimate_input_tokens
from tests.integrations.llm.support import (
    USER,
    FakeGate,
    Reply,
    Wire,
    fixture_json,
    gatekept,
    make_provider,
    reply_with,
    text_reply,
)

pytestmark = pytest.mark.anyio
MAX_OUT = 100
FIXTURE_USAGE = 180  # 120 input + 45 output + 10 cache creation + 5 cache read


def estimate() -> int:
    return estimate_input_tokens("system", USER, None) + MAX_OUT


async def run(wire: Wire, gate: FakeGate, *, timeout: float = 5) -> None:  # noqa: ASYNC109
    await gatekept(make_provider(wire), gate).generate_text(
        "system", USER, max_output_tokens=MAX_OUT, timeout=timeout, scope=LlmScope("s")
    )


def held(gate: FakeGate) -> tuple[int, int]:
    return gate.held_tokens, gate.held_cents


async def test_success_is_settled_to_the_reported_usage() -> None:
    wire, gate = Wire(reply_with("messages_text_only.json")), FakeGate()
    await run(wire, gate)
    assert len(wire.requests) == 1
    assert held(gate) == (FIXTURE_USAGE, gate.cost_cents(135, 45))


@pytest.mark.parametrize("fixture", ["messages_refusal.json", "messages_max_tokens.json"])
async def test_refusal_and_truncation_are_charged_their_reported_usage(fixture: str) -> None:
    wire, gate = Wire(reply_with(fixture)), FakeGate()
    with pytest.raises(GenerationRefused):
        await run(wire, gate)
    assert len(wire.requests) == 1
    assert held(gate) == (FIXTURE_USAGE, gate.cost_cents(135, 45))
    assert gate.names() == ["check", "reserve", "settle", "record"]


async def test_each_invalid_output_attempt_is_charged_its_usage() -> None:
    wire, gate = Wire(reply_with("messages_malformed_json.json")), FakeGate()
    with pytest.raises(InvalidModelOutput) as raised:
        await gatekept(make_provider(wire), gate).generate_structured(
            Reply, "s", USER, max_output_tokens=MAX_OUT, timeout=5, scope=LlmScope("s")
        )
    assert len(wire.requests) == 2
    assert gate.held_tokens == 2 * FIXTURE_USAGE
    assert raised.value.usage is not None
    assert raised.value.usage.total == 2 * FIXTURE_USAGE


@pytest.mark.parametrize("kind", ["declared", "non_json"])
async def test_a_bad_2xx_body_is_charged_the_estimate(kind: str) -> None:
    if kind == "declared":
        wire = Wire(reply_with("messages_success.json"))
        provider_args = {"max_response_bytes": 50}
    else:
        wire = Wire(lambda request: httpx2.Response(200, content=b"<html>proxy</html>"))
        provider_args = {}
    gate = FakeGate()
    llm = gatekept(make_provider(wire, **provider_args), gate)
    with pytest.raises((ResponseTooLarge, InvalidResponse)):
        await llm.generate_text(
            "system", USER, max_output_tokens=MAX_OUT, timeout=5, scope=LlmScope("s")
        )
    assert len(wire.requests) == 1
    assert gate.held_tokens == estimate()
    assert gate.held_cents == gate.events[1][4]


async def test_a_timeout_after_the_send_is_charged_the_estimate() -> None:
    def hang(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow", request=request)

    wire, gate = Wire(hang), FakeGate()
    with pytest.raises(Timeout):
        await run(wire, gate)
    assert len(wire.requests) == 1
    assert gate.held_tokens == estimate()


async def test_an_asyncio_timeout_while_waiting_is_charged_the_estimate() -> None:
    gate = FakeGate()

    class Hang(httpx2.AsyncBaseTransport):
        calls = 0

        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            Hang.calls += 1
            await asyncio.sleep(30)
            raise AssertionError("unreachable")

    provider = make_provider(Wire(reply_with("messages_success.json")), inner_transport=Hang())
    with pytest.raises(Timeout):
        await gatekept(provider, gate).generate_text(
            "system", USER, max_output_tokens=MAX_OUT, timeout=0.05, scope=LlmScope("s")
        )
    assert Hang.calls == 1
    assert gate.held_tokens == estimate()


async def test_cancellation_after_the_send_is_charged_the_estimate_and_frees_the_slot() -> None:
    gate, sent = FakeGate(), asyncio.Event()

    class Hang(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            sent.set()
            await asyncio.sleep(30)
            raise AssertionError("unreachable")

    provider = make_provider(Wire(reply_with("messages_success.json")), inner_transport=Hang())
    task = asyncio.create_task(
        gatekept(provider, gate).generate_text(
            "system", USER, max_output_tokens=MAX_OUT, timeout=30, scope=LlmScope("s")
        )
    )
    await asyncio.wait_for(sent.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert gate.held_tokens == estimate()
    assert gate.names() == ["check", "reserve", "settle", "record"]


@pytest.mark.parametrize(
    ("name", "status", "expected"),
    [("error_429.json", 429, RateLimited), ("error_400.json", 400, InvalidRequest)],
)
async def test_an_http_error_envelope_released_everything(
    name: str, status: int, expected: type[Exception]
) -> None:
    wire, gate = Wire(reply_with(name, status)), FakeGate()
    with pytest.raises(expected):
        await run(wire, gate)
    assert len(wire.requests) == 1
    assert held(gate) == (0, 0)
    assert gate.names() == ["check", "reserve", "release", "record"]


async def test_a_failed_connect_released_everything() -> None:
    def refused(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    wire, gate = Wire(refused), FakeGate()
    with pytest.raises(Unavailable):
        await run(wire, gate)
    assert held(gate) == (0, 0)


async def test_an_ssrf_block_released_everything() -> None:
    def blocked(request: httpx2.Request) -> httpx2.Response:
        raise SsrfBlocked("blocked", reason="blocked_address")

    wire, gate = Wire(blocked), FakeGate()
    with pytest.raises(SsrfBlocked):
        await run(wire, gate)
    assert held(gate) == (0, 0)


async def test_a_denial_and_a_pre_dispatch_failure_make_no_request_and_hold_nothing() -> None:
    from app.platform.outbound_policy import Decision

    wire = Wire(text_reply("x"))
    gate = FakeGate(reserve=Decision.deny("spend_budget_day"))
    with pytest.raises(BudgetDenied):
        await run(wire, gate)
    llm = gatekept(make_provider(wire), gate := FakeGate())
    with pytest.raises(InvalidRequest):
        await llm.generate_text("s", (), max_output_tokens=10, timeout=5, scope=LlmScope("s"))
    assert wire.requests == []
    assert held(gate) == (0, 0)


def zero_usage_reply(fixture: str, **usage: int) -> Callable[[httpx2.Request], httpx2.Response]:
    body = fixture_json(fixture)
    body["usage"] = {**body["usage"], **usage}
    return lambda request: httpx2.Response(200, json=body)


ZERO_USAGE = [
    {"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0},
    {"output_tokens": 0},
    {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    },
]


@pytest.mark.parametrize("usage", ZERO_USAGE)
async def test_a_normal_answer_reporting_zero_usage_keeps_the_whole_reservation(
    usage: dict[str, int],
) -> None:
    wire, gate = Wire(zero_usage_reply("messages_text_only.json", **usage)), FakeGate()
    await run(wire, gate)
    assert len(wire.requests) == 1
    assert gate.names() == ["check", "reserve", "settle", "record"]
    assert held(gate) == (estimate(), gate.events[1][4])  # the reserved estimate, not a refund
    assert gate.events[2][1] == estimate() > 0


@pytest.mark.parametrize("usage", ZERO_USAGE)
async def test_a_refusal_reporting_zero_usage_keeps_the_whole_reservation(
    usage: dict[str, int],
) -> None:
    wire, gate = Wire(zero_usage_reply("messages_refusal.json", **usage)), FakeGate()
    with pytest.raises(GenerationRefused):
        await run(wire, gate)
    assert held(gate) == (estimate(), gate.events[1][4])


async def test_zero_usage_on_every_structured_attempt_is_charged_each_time() -> None:
    usage = ZERO_USAGE[2]
    wire, gate = Wire(zero_usage_reply("messages_malformed_json.json", **usage)), FakeGate()
    with pytest.raises(InvalidModelOutput):
        await gatekept(make_provider(wire), gate).generate_structured(
            Reply, "s", USER, max_output_tokens=MAX_OUT, timeout=5, scope=LlmScope("s")
        )
    assert len(wire.requests) == 2
    assert gate.held_tokens > 0
    assert [e[0] for e in gate.events].count("release") == 0


async def test_reported_usage_is_still_used_when_both_sides_are_positive() -> None:
    wire, gate = Wire(reply_with("messages_text_only.json")), FakeGate()
    await run(wire, gate)
    assert held(gate)[0] == FIXTURE_USAGE < estimate() * 2
