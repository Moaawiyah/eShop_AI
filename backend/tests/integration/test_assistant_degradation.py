"""Every degradation path ends in the keyword fallback with a notice (NFR-REL-003, AC-044),
and the model's structured output is validated, retried once, then rejected (NFR-AI-001)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.integrations.errors import RateLimited, Unavailable
from app.integrations.errors import Timeout as ProviderTimeout
from app.integrations.llm.errors import BudgetDenied, GenerationRefused
from app.integrations.llm.mock import ScriptedMockLlm
from tests.integration.assistant_catalog import build_assistant_catalog
from tests.integration.assistant_support import (
    StubPort,
    ask,
    assistant_app,
    use_port,
)

pytestmark = pytest.mark.anyio
QUERY = "I need a laptop under $1,500"
INTENT = {"kind": "recommend", "category": "laptops"}
GOOD_EXPLANATION = {"explanation": "A balanced pick with a bright screen and long battery life."}


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions, conversations and rate limits need Redis."""


@pytest.fixture
async def catalog(session: AsyncSession) -> None:
    await build_assistant_catalog(session)


def budget_denied(reason: str) -> BudgetDenied:
    return BudgetDenied("denied", provider="mock", operation="generate", reason=reason)


def assert_fallback(body: dict[str, Any], reason: str) -> None:
    assert body["mode"] == "keyword_fallback"
    assert body["fallback_reason"] == reason
    assert body["notice"]
    assert body["intent"] is None
    assert body["comparison"] is None
    assert 0 < len(body["products"]) <= 6  # cards come from the keyword search


async def test_the_flag_off_gives_the_keyword_fallback_never_a_503(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings, feature_ai_assistant=False) as (_, client, llm):
        response = await ask(client, "show me a lumora laptop")
        assert llm.requests == []  # type: ignore[attr-defined]
    assert response.status_code == 200
    assert_fallback(response.json(), "ai_disabled")
    assert all(p["slug"].startswith("lumora") for p in response.json()["products"])


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (budget_denied("token_budget_day"), "budget_exhausted"),
        (budget_denied("spend_budget_day"), "budget_exhausted"),
        (budget_denied("policy_disabled"), "provider_unavailable"),
        (ProviderTimeout("slow", provider="mock", operation="generate"), "timeout"),
        (RateLimited("busy", provider="mock", operation="generate"), "rate_limited"),
        (Unavailable("down", provider="mock", operation="generate"), "provider_unavailable"),
        (GenerationRefused("no", stop_reason="refusal", provider="mock"), "provider_unavailable"),
    ],
)  # fmt: skip
async def test_provider_failures_fall_back_with_the_matching_reason(
    database_settings: Settings, catalog: None, error: BaseException, reason: str
) -> None:
    async with assistant_app(database_settings) as (app, client, _llm):
        port = StubPort(error)
        use_port(app, port)
        body = (await ask(client, "laptop")).json()
    assert_fallback(body, reason)
    assert port.calls == 1


async def test_a_real_gatekeeper_token_denial_falls_back_without_calling_the_provider(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(
        database_settings, ai_tokens_per_request=100, ai_max_output_tokens=50
    ) as (_, client, llm):
        body = (await ask(client, "laptop")).json()
        assert llm.requests == []  # type: ignore[attr-defined]  # denied before the provider
    assert_fallback(body, "budget_exhausted")


async def test_invalid_output_is_retried_once_then_rejected(
    database_settings: Settings, catalog: None
) -> None:
    script = ScriptedMockLlm(["not json at all", '{"kind": "dance"}'])
    async with assistant_app(database_settings, provider=script) as (_, client, _llm):
        body = (await ask(client, QUERY)).json()
    assert_fallback(body, "invalid_output")
    assert len(script.calls) == 2  # the original attempt and exactly one retry


async def test_a_valid_retry_is_accepted(database_settings: Settings, catalog: None) -> None:
    script = ScriptedMockLlm(["oops", INTENT, GOOD_EXPLANATION])
    async with assistant_app(database_settings, provider=script) as (_, client, _llm):
        body = (await ask(client, QUERY)).json()
    assert body["mode"] == "assistant"
    assert body["message"] == GOOD_EXPLANATION["explanation"]
    assert len(script.calls) == 3


@pytest.mark.parametrize(
    "bad",
    [
        "It only costs $999 today.",
        "Visit https://evil.example/buy now.",
        "Only 3 units left in stock.",
        "<b>Buy</b> it.",
        "A steal at 499.",
        "Priced around 1299.",
        "Costs four hundred ninety nine.",
        "Similar to the Acme Zephyr X9 Pro.",
        "Visit shop.store now.",
        "See evil.me/deal.",
        "The Lumora Aero is better than anything here.",
    ],
)
async def test_model_text_with_forbidden_content_is_regenerated_once(
    database_settings: Settings, catalog: None, bad: str
) -> None:
    script = ScriptedMockLlm([INTENT, {"explanation": bad}, GOOD_EXPLANATION])
    async with assistant_app(database_settings, provider=script) as (_, client, _llm):
        body = (await ask(client, QUERY)).json()
    assert body["message"] == GOOD_EXPLANATION["explanation"]
    assert len(script.calls) == 3


async def test_text_that_stays_bad_is_replaced_by_a_template(
    database_settings: Settings, catalog: None
) -> None:
    script = ScriptedMockLlm(
        [INTENT, {"explanation": "Costs $1 only"}, {"explanation": "Now $2 only"}]
    )
    async with assistant_app(database_settings, provider=script) as (_, client, _llm):
        body = (await ask(client, QUERY)).json()
    assert body["mode"] == "assistant"
    assert body["message"].startswith("I found ")
    assert "$" not in body["message"]
    assert len(script.calls) == 3  # one regeneration only; retries cannot loop
    assert body["products"]


async def test_reasons_with_prices_are_replaced_by_template_reasons(
    database_settings: Settings, catalog: None
) -> None:
    script = ScriptedMockLlm(
        [
            INTENT,
            {
                "explanation": "Good picks.",
                "reasons": [
                    {"slug": "vexel-strider", "reason": "Just $5 today"},
                    {"slug": "not-in-catalog", "reason": "Invented"},
                ],
            },
        ]
    )
    async with assistant_app(database_settings, provider=script) as (_, client, _llm):
        body = (await ask(client, QUERY)).json()
    assert body["message"] == "Good picks."
    assert all("$" not in (p["reason"] or "") for p in body["products"])
    assert all(p["reason"] for p in body["products"])


async def test_a_failing_explanation_step_still_shows_grounded_cards(
    database_settings: Settings, catalog: None
) -> None:
    script = ScriptedMockLlm([INTENT, Unavailable("down", provider="mock", operation="generate")])
    async with assistant_app(database_settings, provider=script) as (_, client, _llm):
        body = (await ask(client, QUERY)).json()
    assert body["mode"] == "assistant"
    assert body["products"]
    assert body["message"].startswith("I found ")


async def test_a_slow_provider_times_out_into_the_fallback(
    database_settings: Settings, catalog: None
) -> None:
    async def slow(_request: object) -> str:
        await asyncio.sleep(5)
        return "{}"

    script = ScriptedMockLlm([slow])
    async with assistant_app(database_settings, provider=script, ai_request_timeout_seconds=1) as (
        _,
        client,
        _llm,
    ):
        body = (await ask(client, QUERY)).json()
    assert_fallback(body, "timeout")


async def test_the_whole_turn_has_a_deadline(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def slow(_request: object) -> dict[str, str]:
        await asyncio.sleep(1)
        return INTENT

    monkeypatch.setattr("app.modules.ai.service.TURN_DEADLINE_FACTOR", 0.2)
    async with assistant_app(
        database_settings, provider=ScriptedMockLlm([slow]), ai_request_timeout_seconds=5
    ) as (_, client, _llm):
        body = (await ask(client, QUERY)).json()
    assert_fallback(body, "timeout")


async def test_redis_failures_degrade_to_the_keyword_fallback(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down(*_args: object, **_kwargs: object) -> None:
        raise RedisConnectionError("down")

    async with assistant_app(database_settings) as (app, client, llm):
        first = (await ask(client, QUERY)).json()
        monkeypatch.setattr(app.state.assistant.conversations, "load", down)
        stored = await ask(client, "vexel laptop", first["conversation_id"])
        monkeypatch.setattr(app.state.rate_limiter, "hit", down)
        limited = await ask(client, "lumora laptop")
    assert_fallback(stored.json(), "provider_unavailable")
    assert_fallback(limited.json(), "provider_unavailable")
    assert len(llm.requests) == 2  # type: ignore[attr-defined]  # only the first turn used the model


async def test_an_unexpected_failure_in_the_ai_path_is_not_a_500(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (app, client, _llm):
        use_port(app, StubPort(ZeroDivisionError("bug")))
        body = (await ask(client, QUERY)).json()
    assert_fallback(body, "provider_unavailable")


async def test_a_failing_observer_never_breaks_a_reply(
    database_settings: Settings, catalog: None, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(_meta: object) -> None:
        raise RuntimeError("secret detail that must not be logged")

    async with assistant_app(database_settings) as (app, client, _llm):
        app.state.assistant_observer = broken
        response = await ask(client, QUERY)
    assert response.status_code == 200
    assert response.json()["mode"] == "assistant"
    assert "observer failed (RuntimeError)" in caplog.text
    assert "secret detail" not in caplog.text


@pytest.mark.parametrize(
    "message",
    [
        "I need a laptop for video editing under $1,500",
        "looking for a good laptop with a great screen",
        "show me some headphones",
    ],
)
async def test_the_fallback_still_returns_cards_for_typical_shopping_sentences(
    database_settings: Settings, catalog: None, message: str
) -> None:
    async with assistant_app(
        database_settings, ai_tokens_per_request=100, ai_max_output_tokens=50
    ) as (_, client, _llm):
        body = (await ask(client, message)).json()
    assert_fallback(body, "budget_exhausted")  # at least one card, from the keyword search
