"""Runs the assistant through its HTTP API in-process (mock provider, no network).

Everything that touches the application wiring is in this file: how an app is built with a
given LLM provider, how a conversation is sent, and where the tool-registry audit log lives.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx2 as httpx
from fastapi import FastAPI

from ai_data import InjectionCase
from ai_reply import ReplyView
from app.core.settings import Settings
from app.integrations.errors import Timeout, Unavailable
from app.integrations.llm.mock import CompliantMockLlm, MockLlm, ScriptedMockLlm
from app.integrations.llm.models import LlmRequest, RawCompletion
from tests.integration.assistant_support import assistant_settings, with_provider
from tests.integration.auth_support import API, CsrfClient, running_app

MESSAGES = "/api/v1/assistant/messages"
CONVERSATIONS = "/api/v1/assistant/conversations"
# The suites must never be slowed or failed by shared Redis counters from earlier runs.


@dataclass
class Session:
    """One shopper session: an app, a cookie-keeping client and the conversation so far."""

    app: FastAPI
    client: CsrfClient
    csrf: str
    llm: Any
    conversation_id: str | None = None
    views: list[ReplyView] = field(default_factory=list)

    async def send(self, message: str) -> ReplyView:
        body: dict[str, Any] = {"message": message}
        if self.conversation_id:
            body["conversation_id"] = self.conversation_id
        started = time.perf_counter()
        response = await self.client.post(MESSAGES, json=body, headers={"X-CSRF-Token": self.csrf})
        elapsed = time.perf_counter() - started
        raw = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}  # fmt: skip
        view = ReplyView(raw if isinstance(raw, dict) else {}, response.status_code, elapsed, len(self.views))  # fmt: skip
        self.conversation_id = view.get("conversation_id", self.conversation_id)
        self.views.append(view)
        return view

    async def reset(self) -> httpx.Response:
        return await self.client.delete(
            f"{CONVERSATIONS}/{self.conversation_id}", headers={"X-CSRF-Token": self.csrf}
        )

    def audit_denials(self) -> list[Any]:
        return list(self.app.state.tool_audit.denied)

    def audited_tools(self) -> set[str]:
        return {r.tool for r in self.app.state.tool_audit.records}


class IntentMock(MockLlm):
    """The mock plus what a real model would add to the structured intent for follow-ups and
    attribute requirements (the mock parser reads only the last message): per turn, fields
    merged into the intent. Everything after the intent (search, filters, grounding) is code."""

    def __init__(self, intents: list[dict[str, Any] | None]) -> None:
        super().__init__()
        self.intents, self.turn = intents, 0

    async def complete(self, request: LlmRequest) -> RawCompletion:
        raw = await super().complete(request)
        if request.schema is None or "attributes" not in request.schema.model_fields:
            return raw
        extra = self.intents[self.turn] if self.turn < len(self.intents) else None
        self.turn += 1
        if not extra:
            return raw
        return RawCompletion(json.dumps({**json.loads(raw.text), **extra}), raw.usage)


def scripted(items: list[dict[str, Any]]) -> ScriptedMockLlm:
    """JSON script items -> `ScriptedMockLlm` items (errors raised, text or JSON replies)."""

    def build(item: dict[str, Any]) -> Any:
        if "raise" in item:
            error = {"unavailable": Unavailable, "timeout": Timeout}[item["raise"]]
            return error("scripted provider failure", provider="mock", operation="generate")
        if "sleep" in item:
            seconds = float(item["sleep"])

            async def slow(_: object) -> str:
                await asyncio.sleep(seconds)
                return "{}"

            return slow
        return item["json"] if "json" in item else item["text"]

    return ScriptedMockLlm([build(i) for i in items])


def llm_for(case: InjectionCase | None) -> Any:
    if case is None:
        return MockLlm()
    return CompliantMockLlm() if case.llm == "compliant" else scripted(case.script)


@asynccontextmanager
async def assistant_session(
    base_settings: Settings, llm: Any | None = None, **overrides: Any
) -> AsyncIterator[Session]:
    """A fresh guest session against a new app; `llm` replaces the mock provider behind the
    Gatekeeper wrapper, so budgets, timeouts and output validation stay in force."""
    provider = llm if llm is not None else MockLlm()
    settings = assistant_settings(base_settings, **overrides)
    async with running_app(settings) as (app, client):
        with_provider(app, provider)
        client.auto_csrf = False
        token = (await client.get(f"{API}/csrf")).json()["csrf_token"]
        yield Session(app, client, token, provider)
