"""Helpers for the LLM tests: schema, fake Gatekeeper, counting mock transports."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, Literal

import httpx2
from pydantic import BaseModel, ConfigDict, SecretStr

from app.integrations.llm.anthropic_adapter import AnthropicProvider
from app.integrations.llm.gatekept import GatekeptLlm
from app.integrations.llm.models import LlmMessage, LlmScope
from app.integrations.llm.port import LlmProvider
from app.platform.gatekeeper.budget import TokenScope
from app.platform.outbound_policy import Decision
from tests.fixtures import fixture_bytes

FAKE_KEY = "sk-ant-FAKE-KEY-for-tests-0000"  # not a credential
SCOPE = LlmScope("session-1")
USER = (LlmMessage(role="user", content="a laptop for video editing under $1,500"),)


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: Literal["recommend", "compare", "explain_spec", "refuse"]
    budget_cents: int | None = None
    category: str | None = None
    explanation: str = ""


def fixture_json(name: str) -> dict[str, Any]:
    return json.loads(fixture_bytes("llm", name))  # type: ignore[no-any-return]


class Reservation:
    """What the real `TokenReservation` guard does, recorded in the fake's event log."""

    def __init__(self, gate: FakeGate, decision: Decision, tokens: int, cents: int) -> None:
        self.decision, self._gate, self._tokens, self._cents = decision, gate, tokens, cents
        self._done = not decision.allowed

    async def settle(self, actual_tokens: int, actual_cents: int = 0) -> None:
        if not self._done:
            self._done = True
            self._gate.events.append(("settle", actual_tokens, actual_cents))
            self._gate.held_tokens -= self._tokens - actual_tokens
            self._gate.held_cents -= self._cents - actual_cents

    async def release(self) -> None:
        if not self._done:
            self._done = True
            self._gate.events.append(("release", self._tokens, self._cents))
            self._gate.held_tokens -= self._tokens
            self._gate.held_cents -= self._cents

    async def __aenter__(self) -> Reservation:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.release()


class FakeGate:
    """In-memory stand-in for the Gatekeeper with the same call surface (`LlmGate`)."""

    def __init__(
        self,
        *,
        check: Decision | None = None,
        reserve: Decision | None = None,
        cents_per_token_micro: int = 1000,
    ) -> None:
        self.check_decision = check or Decision.allow("slot-1")
        self.reserve_decision = reserve or Decision.allow()
        self.events: list[tuple[Any, ...]] = []
        self.held_tokens = 0
        self.held_cents = 0
        self._price = cents_per_token_micro

    def cost_cents(self, input_tokens: int, output_tokens: int) -> int:
        return -(-(input_tokens + output_tokens) * self._price // 1_000_000)

    def reserved_cents(self, scope: TokenScope, estimated: int, cents: int = 0) -> int | None:
        return cents

    async def check(self, provider: str, operation: str, cost: int = 1) -> Decision:
        self.events.append(("check", provider, operation))
        return self.check_decision

    async def record(
        self, provider: str, operation: str, cost: int, *, success: bool, slot: str | None = None
    ) -> None:
        self.events.append(("record", provider, success, slot))

    async def reserve_tokens(
        self, scope: TokenScope, estimated: int, *, cents: int = 0
    ) -> Reservation:
        self.events.append(("reserve", scope.provider, scope.session_id, estimated, cents))
        if self.reserve_decision.allowed:
            self.held_tokens += estimated
            self.held_cents += cents
        return Reservation(self, self.reserve_decision, estimated, cents)

    def names(self) -> list[str]:
        return [str(event[0]) for event in self.events]


class Wire:
    """A counting `httpx2.MockTransport`: every request that reaches the wire is recorded."""

    def __init__(self, handler: Callable[[httpx2.Request], httpx2.Response]) -> None:
        self.requests: list[httpx2.Request] = []
        self._handler = handler
        self.transport = httpx2.MockTransport(self._handle)

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self._handler(request)

    def body(self, index: int = 0) -> dict[str, Any]:
        return json.loads(self.requests[index].content)  # type: ignore[no-any-return]


def reply_with(
    name: str, status: int = 200, headers: dict[str, str] | None = None
) -> Callable[[httpx2.Request], httpx2.Response]:
    content = fixture_bytes("llm", name)
    return lambda request: httpx2.Response(
        status, content=content, headers={"content-type": "application/json", **(headers or {})}
    )


def text_reply(text: str) -> Callable[[httpx2.Request], httpx2.Response]:
    body = fixture_json("messages_success.json")
    body["content"][0]["text"] = text
    return lambda request: httpx2.Response(200, json=body)


def make_provider(wire: Wire, **overrides: Any) -> AnthropicProvider:
    options: dict[str, Any] = {
        "api_key": SecretStr(FAKE_KEY),
        "model": "claude-opus-5-5",
        "effort": "low",
        "user_agent": "eShopAI/test",
        "inner_transport": wire.transport,
        "environ": {},
    }
    options.update(overrides)
    return AnthropicProvider(**options)


def gatekept(provider: LlmProvider, gate: FakeGate | None = None) -> GatekeptLlm:
    return GatekeptLlm(provider, gate or FakeGate())
