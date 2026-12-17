"""External MCP caller, rate limiter and audit metadata (SHOP-073)."""

from __future__ import annotations

import logging

import pytest
from mcp import Client

from app.integrations.mcp import (
    Caller,
    CallerKind,
    CallRateLimiter,
    InsufficientScopeError,
    Outcome,
    Scope,
    ToolRateLimitedError,
)
from app.integrations.mcp.server import build_mcp_server
from tests.integrations.mcp_support import ASSISTANT, registry

pytestmark = pytest.mark.anyio


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_external_caller_holds_the_public_scope_only() -> None:
    caller = Caller.external_mcp()
    assert caller.kind is CallerKind.EXTERNAL_MCP
    assert caller.scopes == frozenset({Scope.PUBLIC})
    assert not caller.grants(Scope.CUSTOMER)
    with pytest.raises(ValueError, match="Scopes exceed"):
        Caller(CallerKind.EXTERNAL_MCP, frozenset({Scope.PUBLIC, Scope.STAFF}))


def test_rate_limiter_allows_the_budget_then_refills() -> None:
    clock = FakeClock()
    limiter = CallRateLimiter(3, clock)
    for _ in range(3):
        limiter.consume()
    with pytest.raises(ToolRateLimitedError):
        limiter.consume()
    clock.now += 20.0  # 3 per minute: one token every 20 seconds
    limiter.consume()
    with pytest.raises(ToolRateLimitedError):
        limiter.consume()
    clock.now += 3600.0  # never above the capacity
    for _ in range(3):
        limiter.consume()
    with pytest.raises(ToolRateLimitedError):
        limiter.consume()


def test_rate_limiter_rejects_a_non_positive_rate() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        CallRateLimiter(0)


async def test_external_caller_cannot_use_a_staff_tool_and_denial_is_audited() -> None:
    reg = registry()
    with pytest.raises(InsufficientScopeError):
        await reg.call(ASSISTANT, Caller.external_mcp(), "staff_echo", {"text": "x"})
    [record] = reg.audit.records
    assert record.caller_kind is CallerKind.EXTERNAL_MCP
    assert record.outcome is Outcome.DENIED_SCOPE
    assert record.denied


async def test_server_returns_a_typed_rate_limit_error_and_audits_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reg = registry()
    server = build_mcp_server(
        reg, assistant=ASSISTANT, caller=Caller.external_mcp(), call_budget=CallRateLimiter(2)
    )
    with caplog.at_level(logging.INFO, logger="app.integrations.mcp.audit"):
        async with Client(server) as client:
            first = await client.call_tool("echo_text", {"text": "SECRET-QUERY"})
            await client.call_tool("echo_text", {"text": "again"})
            limited = await client.call_tool("echo_text", {"text": "third"})
    assert not first.is_error
    assert limited.is_error
    assert limited.content[0].text.startswith("rate_limited")
    outcomes = [r.outcome for r in reg.audit.records]
    assert outcomes == [Outcome.OK, Outcome.OK, Outcome.RATE_LIMITED]
    assert all(r.latency_ms is not None and r.latency_ms >= 0 for r in reg.audit.records[:2])
    logged = [r for r in caplog.records if r.getMessage() == "mcp_tool_call"]
    assert [r.outcome for r in logged] == ["ok", "ok", "rate_limited"]  # type: ignore[attr-defined]
    assert all(r.caller_kind == "external_mcp" for r in logged)  # type: ignore[attr-defined]
    text = " ".join(str(r.__dict__) for r in logged)
    assert "SECRET-QUERY" not in text  # metadata only: no arguments, no results
    assert "hihi" not in text


def test_burst_is_capped_whatever_the_per_minute_rate() -> None:
    clock = FakeClock()
    limiter = CallRateLimiter(600, clock)  # 10 per second sustained, but at most 10 at once
    for _ in range(10):
        limiter.consume()
    with pytest.raises(ToolRateLimitedError):
        limiter.consume()
    clock.now += 0.1  # one token refills
    limiter.consume()


async def test_unexpected_failures_become_a_safe_tool_failed_error() -> None:
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def broken_scope():  # type: ignore[no-untyped-def]
        raise RuntimeError("postgresql://user:pw@host/db is down")
        yield  # pragma: no cover

    server = build_mcp_server(
        registry(), assistant=ASSISTANT, caller=Caller.external_mcp(), call_scope=broken_scope
    )
    async with Client(server) as client:
        result = await client.call_tool("echo_text", {"text": "x"})
    assert result.is_error
    assert result.content[0].text.startswith("tool_failed")  # type: ignore[union-attr]
    assert "postgresql" not in result.content[0].text  # type: ignore[union-attr]


async def test_concurrent_calls_are_capped() -> None:
    import asyncio

    from app.integrations.mcp import ToolRegistry, ToolSpec
    from tests.integrations.mcp_support import EchoInput, EchoOutput

    running = peak = 0

    async def slow(args: EchoInput) -> EchoOutput:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.05)
        running -= 1
        return EchoOutput(text=args.text)

    reg = ToolRegistry()
    reg.register(
        ToolSpec(
            name="slow_echo",
            description="Slow.",
            input_model=EchoInput,
            output_model=EchoOutput,
            handler=slow,
        )
    )
    reg.allow(ASSISTANT, {"slow_echo"})
    server = build_mcp_server(
        reg, assistant=ASSISTANT, caller=Caller.external_mcp(), max_concurrent_calls=2
    )
    async with Client(server) as client:
        results = await asyncio.gather(
            *(client.call_tool("slow_echo", {"text": str(i)}) for i in range(6))
        )
    assert all(not r.is_error for r in results)
    assert peak == 2
