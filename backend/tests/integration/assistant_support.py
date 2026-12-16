"""Helpers for assistant API tests: an app with the assistant on, a recording mock LLM."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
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


__all__ = ["RecordingMock", "ScriptedMockLlm", "assistant_app", "ask", "prompt_text", "Callable"]
