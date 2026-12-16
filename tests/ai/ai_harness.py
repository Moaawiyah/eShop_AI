"""Runs the assistant through its HTTP API in-process (mock provider, no network).

Everything that touches the application wiring is in this file: how an app is built with a
given LLM provider, how a conversation is sent, and where the tool-registry audit log lives.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from typing import Any

import httpx2 as httpx
from fastapi import FastAPI

from app.core.settings import Settings
from app.integrations.errors import Timeout, Unavailable
from app.integrations.llm.gatekept import GatekeptLlm
from app.integrations.llm.mock import CompliantMockLlm, MockLlm, ScriptedMockLlm
from ai_data import InjectionCase
from ai_reply import ReplyView
from tests.integration.auth_support import API, CsrfClient, running_app

MESSAGES = "/api/v1/assistant/messages"
CONVERSATIONS = "/api/v1/assistant/conversations"
# The suites must never be slowed or failed by shared Redis counters from earlier runs.
EVAL_SETTINGS: dict[str, Any] = {
    "feature_ai_assistant": True,
    "llm_provider": "mock",
    "ai_tokens_per_day": 1_000_000_000,
    "ai_tokens_per_session": 10_000_000,
    "rate_limit_assistant_per_session_per_hour": 100_000,
}


def settings_for(base: Settings, **overrides: Any) -> Settings:
    return base.model_copy(update={**EVAL_SETTINGS, **overrides})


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
    async with running_app(settings_for(base_settings, **overrides)) as (app, client):
        integrations = app.state.integrations
        app.state.integrations = replace(
            integrations, llm=GatekeptLlm(provider, app.state.gatekeeper)
        )
        client.auto_csrf = False
        token = (await client.get(f"{API}/csrf")).json()["csrf_token"]
        yield Session(app, client, token, provider)

