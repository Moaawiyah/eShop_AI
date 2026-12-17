"""Helpers for assistant API tests: an app with the assistant on, a recording mock LLM."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any

import httpx2 as httpx
from fastapi import FastAPI

from app.core.settings import Settings
from app.integrations.llm.gatekept import GatekeptLlm
from app.integrations.llm.mock import MockLlm, ScriptedMockLlm
from app.integrations.llm.models import LlmRequest
from app.integrations.llm.port import LlmProvider
from app.modules.ai.requester import Requester
from tests.integration.auth_support import CsrfClient, FakeClock, running_app

MESSAGES = "/api/v1/assistant/messages"
CONVERSATIONS = "/api/v1/assistant/conversations"


class RecordingMock(MockLlm):
    """The deterministic mock that also records every request it receives (prompts)."""

    def __init__(self) -> None:
        super().__init__()
        self.requests: list[LlmRequest] = []

    async def complete(self, request: LlmRequest):  # type: ignore[no-untyped-def]
        self.requests.append(request)
        return await super().complete(request)


def prompt_text(requests: list[LlmRequest]) -> str:
    """Every system and message text sent to the provider, as one string."""
    return "\n".join(
        [r.system for r in requests] + [m.content for r in requests for m in r.messages]
    )


def with_provider(app: FastAPI, provider: LlmProvider) -> LlmProvider:
    """Route the app's assistant through `provider` behind the real Gatekeeper wrapper."""
    integrations = app.state.integrations
    app.state.integrations = replace(integrations, llm=GatekeptLlm(provider, app.state.gatekeeper))
    return provider


def assistant_settings(base: Settings, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "feature_ai_assistant": True,
        "rate_limit_assistant_per_session_per_hour": 100_000,
        "rate_limit_assistant_per_ip_per_hour": 1_000_000,
        "rate_limit_assistant_global_per_minute": 1_000_000,
        # The Redis day counter outlives a test run and every test's model calls add to it.
        "ai_tokens_per_session": 5_000_000,
        "ai_tokens_per_day": 50_000_000,
    }
    values.update(overrides)
    return base.model_copy(update=values)


@asynccontextmanager
async def assistant_app(
    base: Settings,
    *,
    provider: LlmProvider | None = None,
    clock: FakeClock | None = None,
    **overrides: Any,
) -> AsyncIterator[tuple[FastAPI, CsrfClient, LlmProvider]]:
    """An app with the assistant enabled; `provider` defaults to a recording mock."""
    async with running_app(assistant_settings(base, **overrides), clock) as (app, client):
        used = with_provider(app, provider or RecordingMock())
        yield app, client, used


async def ask(
    client: httpx.AsyncClient, message: str, conversation_id: str | None = None
) -> httpx.Response:
    body: dict[str, Any] = {"message": message}
    if conversation_id is not None:
        body["conversation_id"] = conversation_id
    return await client.post(MESSAGES, json=body)


class StubPort:
    """An `LlmPort` that always raises `error` (a denied, unavailable or broken provider)."""

    provider = "mock"
    model = "stub"

    def __init__(self, error: BaseException) -> None:
        self.error = error
        self.calls = 0

    async def generate_structured(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        raise self.error

    generate_text = generate_structured

    async def aclose(self) -> None:
        return None


def use_port(app: FastAPI, port: Any) -> None:
    app.state.integrations = replace(app.state.integrations, llm=port)


def observe(app: FastAPI) -> list[Any]:
    """Collect the `TurnMeta` of every turn (metadata only)."""
    metas: list[Any] = []
    app.state.assistant_observer = metas.append
    return metas


def requester_of(app: FastAPI, session: str, ip: str, user_id: int | None = None) -> Requester:
    """The `Requester` the app derives for this session hash and address (keyed by its salt)."""
    return Requester.of(session, ip, user_id, app.state.assistant.hasher)


def second_client(app: FastAPI, ip: str = "10.9.8.7") -> CsrfClient:
    """Another browser: its own cookie jar (so its own session) from address `ip`."""
    transport = httpx.ASGITransport(app=app, client=(ip, 4321))
    return CsrfClient(transport=transport, base_url="http://test")


__all__ = [
    "MESSAGES",
    "RecordingMock",
    "ScriptedMockLlm",
    "StubPort",
    "ask",
    "assistant_app",
    "observe",
    "prompt_text",
    "requester_of",
    "second_client",
    "use_port",
]
