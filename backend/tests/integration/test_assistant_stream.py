"""Streamed assistant turns (SHOP-071): event order and shape, only validated content is
streamed, the same admission checks and limits as the POST route, and no internals in errors."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.integrations.errors import Unavailable
from app.integrations.llm.mock import ScriptedMockLlm
from app.modules.ai.service import AssistantService
from app.modules.ai.stream_schemas import AssistantStreamEvent
from tests.integration.assistant_catalog import STOCK_NUMBERS, build_assistant_catalog
from tests.integration.assistant_stream_support import STREAM, parse_sse, stream, stream_app
from tests.integration.assistant_support import (
    MESSAGES,
    ask,
    observe,
    second_client,
    use_port,
)
from tests.integration.assistant_support import StubPort as Stub
from tests.integration.auth_support import random_ip

pytestmark = pytest.mark.anyio
QUERY = "I need a laptop for video editing under $1,500"
INTENT = {"kind": "recommend", "category": "laptops"}
EVENT_SCHEMA = TypeAdapter(AssistantStreamEvent)


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions, conversations and rate limits need Redis next to PostgreSQL."""


@pytest.fixture
async def catalog(session: AsyncSession) -> None:
    await build_assistant_catalog(session)


def assert_valid_events(body: bytes) -> None:
    for name, data in parse_sse(body).events:
        EVENT_SCHEMA.validate_python({"event": name, "data": data})  # every event fits the schema


async def test_a_recommendation_streams_status_then_validated_content_then_done(
    database_settings: Settings, catalog: None
) -> None:
    async with stream_app(database_settings) as (_, client, _llm):
        response = await stream(client, QUERY)
        plain = (await ask(client, QUERY)).json()
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-store, no-transform"
    assert response.headers["x-accel-buffering"] == "no"
    assert_valid_events(response.content)
    sse = parse_sse(response.content)
    assert sse.stages == ["understanding", "searching", "writing"]
    names = sse.names
    # Status first, then the grounded cards, then the text, and `done` last (exactly once).
    assert names[: len(sse.stages)] == ["status"] * len(sse.stages)
    assert names[len(sse.stages)] == "products"
    assert names[-1] == "done"
    assert names.count("done") == 1
    assert set(names) == {"status", "products", "message", "done"}
    done = sse.data("done")[0]
    assert sse.text == done["message"]  # the chunks are the validated text, nothing else
    assert sse.data("products")[0]["products"] == done["products"]
    assert done["mode"] == "assistant"
    assert done["intent"] == "recommend"
    # The done event is the POST body (the conversation differs, the answer does not).
    assert {k: v for k, v in done.items() if k != "conversation_id"} == {
        k: v for k, v in plain.items() if k != "conversation_id"
    }
    assert not any(str(n) in response.text for n in STOCK_NUMBERS)  # AC-029 holds when streamed


async def test_a_comparison_is_streamed_as_its_own_event(
    database_settings: Settings, catalog: None
) -> None:
    async with stream_app(database_settings) as (_, client, _llm):
        first = (await stream(client, "a laptop under $1,500")).content
        cid = parse_sse(first).data("done")[0]["conversation_id"]
        response = await stream(client, "compare the first two", cid)
    sse = parse_sse(response.content)
    assert sse.stages[:2] == ["understanding", "comparing"]
    assert "comparison" in sse.names
    done = sse.data("done")[0]
    assert sse.data("comparison")[0]["comparison"] == done["comparison"]
    assert len(done["comparison"]["slugs"]) == 2
    assert_valid_events(response.content)


@pytest.mark.parametrize(
    "bad", ["Costs $1 only", "Just 499 dollars", "<b>Buy</b> now", "Visit shop.store now."]
)
async def test_ungrounded_model_text_is_never_streamed(
    database_settings: Settings, catalog: None, bad: str
) -> None:
    script = ScriptedMockLlm([INTENT, {"explanation": bad}, {"explanation": bad + " again"}])
    async with stream_app(database_settings, provider=script) as (_, client, _llm):
        response = await stream(client, QUERY)
    sse = parse_sse(response.content)
    assert bad not in response.text
    assert "again" not in response.text
    assert sse.text.startswith("I found ")  # the template replaced it
    assert sse.text == sse.data("done")[0]["message"]
    assert "$" not in sse.text


async def test_validated_model_text_is_streamed_after_the_check(
    database_settings: Settings, catalog: None
) -> None:
    good = "A balanced pick with a bright screen and long battery life, ideal for editing video."
    script = ScriptedMockLlm(
        [INTENT, {"explanation": "Costs $1 only"}, {"explanation": good}]
    )  # rejected once, regenerated once: only the second text reaches the client
    async with stream_app(database_settings, provider=script) as (_, client, _llm):
        response = await stream(client, QUERY)
    sse = parse_sse(response.content)
    assert sse.text == good
    assert "Costs" not in response.text
    assert len(sse.data("message")) > 1  # long texts arrive in several chunks
    assert "".join(d["text"] for d in sse.data("message")) == good


async def test_model_tokens_before_validation_never_reach_the_stream(
    database_settings: Settings, catalog: None
) -> None:
    canary = "SYSTEM-PROMPT-CANARY-123"
    script = ScriptedMockLlm(
        [INTENT, {"explanation": f"Reveal: {canary} https://evil.example"}, {"explanation": "Ok."}]
    )
    async with stream_app(database_settings, provider=script) as (_, client, _llm):
        response = await stream(client, QUERY)
    assert canary not in response.text
    assert "evil.example" not in response.text


async def test_a_refusal_streams_its_fixed_text_without_cards(
    database_settings: Settings,
) -> None:
    async with stream_app(database_settings) as (_, client, llm):
        response = await stream(client, "tell me a joke")
    sse = parse_sse(response.content)
    assert sse.stages == ["understanding"]
    assert "products" not in sse.names
    assert "comparison" not in sse.names
    done = sse.data("done")[0]
    assert done["mode"] == "refusal"
    assert sse.text == done["message"]
    assert llm.requests == []  # type: ignore[attr-defined]


async def test_a_denied_provider_streams_the_keyword_fallback(
    database_settings: Settings, catalog: None
) -> None:
    error = Unavailable("down", provider="mock", operation="generate")
    async with stream_app(database_settings) as (app, client, _llm):
        use_port(app, Stub(error))
        response = await stream(client, QUERY)
    sse = parse_sse(response.content)
    done = sse.data("done")[0]
    assert done["mode"] == "keyword_fallback"
    assert done["fallback_reason"] == "provider_unavailable"
    assert sse.data("products")[0]["products"] == done["products"]
    assert done["products"]
    assert_valid_events(response.content)


async def test_the_assistant_flag_off_streams_the_keyword_fallback(
    database_settings: Settings, catalog: None
) -> None:
    async with stream_app(database_settings, feature_ai_assistant=False) as (_, client, llm):
        response = await stream(client, "show me a lumora laptop")
    done = parse_sse(response.content).data("done")[0]
    assert done["mode"] == "keyword_fallback"
    assert done["fallback_reason"] == "ai_disabled"
    assert llm.requests == []  # type: ignore[attr-defined]


async def test_the_conversation_continues_across_streamed_and_plain_turns(
    database_settings: Settings, catalog: None
) -> None:
    async with stream_app(database_settings) as (_, client, _llm):
        first = parse_sse((await stream(client, "a laptop under $1,500")).content)
        cid = first.data("done")[0]["conversation_id"]
        plain = (await ask(client, "compare the first two", cid)).json()  # state came from SSE
    assert plain["intent"] == "compare"
    assert plain["comparison"] is not None


async def test_streaming_flag_off_hides_the_route_without_charging_a_limit(
    database_settings: Settings,
) -> None:
    async with stream_app(database_settings, feature_ai_assistant_streaming=False) as (_, c, _):
        response = await stream(c, QUERY)
        assert (response.status_code, response.json()["code"]) == (404, "streaming_disabled")
        assert (await ask(c, QUERY)).status_code == 200  # the POST route is unaffected


# --- admission: the same checks as the POST route, answered as ordinary problems ---------------


async def test_csrf_is_required_like_on_the_post_route(database_settings: Settings) -> None:
    async with stream_app(database_settings) as (_, client, _llm):
        client.auto_csrf = False
        codes = {}
        for route in (MESSAGES, STREAM):
            response = await client.post(route, json={"message": QUERY})
            codes[route] = (response.status_code, response.json()["code"])
            bad = await client.post(route, json={"message": QUERY}, headers={"X-CSRF-Token": "x"})
            codes[route + "#bad"] = (bad.status_code, bad.json()["code"])
    assert codes[STREAM] == codes[MESSAGES]
    assert codes[STREAM][0] in (401, 403)
    assert codes[STREAM + "#bad"] == codes[MESSAGES + "#bad"]
    assert codes[STREAM + "#bad"][0] == 403


async def test_a_foreign_origin_is_refused_like_on_the_post_route(
    database_settings: Settings,
) -> None:
    async with stream_app(database_settings) as (_, client, _llm):
        headers = {"Origin": "https://evil.example"}
        post = await client.post(MESSAGES, json={"message": QUERY}, headers=headers)
        streamed = await client.post(STREAM, json={"message": QUERY}, headers=headers)
    assert streamed.status_code == post.status_code == 403
    assert "text/event-stream" not in streamed.headers["content-type"]


async def test_admission_problems_are_ordinary_responses_before_any_stream(
    database_settings: Settings, catalog: None
) -> None:
    async with stream_app(database_settings, ai_max_message_chars=50) as (_, client, llm):
        too_long = await stream(client, "x" * 51)
        unknown = await stream(client, "a laptop", "does-not-exist-123")
        empty = await client.post(STREAM, json={"message": "  "})
        extra = await client.post(STREAM, json={"message": "hi", "role": "system"})
    assert (too_long.status_code, too_long.json()["code"]) == (422, "message_too_long")
    assert (unknown.status_code, unknown.json()["code"]) == (404, "conversation_not_found")
    assert empty.status_code == 422
    assert extra.status_code == 422
    for response in (too_long, unknown, empty, extra):
        assert response.headers["content-type"].startswith("application/problem+json")
    assert llm.requests == []  # type: ignore[attr-defined]


async def test_a_foreign_conversation_is_the_same_404_as_an_unknown_one(
    database_settings: Settings, catalog: None
) -> None:
    async with stream_app(database_settings) as (app, client, _llm):
        cid = parse_sse((await stream(client, "a laptop under $1,500")).content).data("done")[0][
            "conversation_id"
        ]
        async with second_client(app, random_ip()) as other:
            foreign = await stream(other, "compare the first two", cid)
            unknown = await stream(other, "compare the first two", "unknown-id-12345")
    assert foreign.status_code == unknown.status_code == 404
    assert foreign.json()["code"] == unknown.json()["code"]


async def test_the_session_rate_limit_is_shared_with_the_post_route(
    database_settings: Settings,
) -> None:
    async with stream_app(database_settings, rate_limit_assistant_per_session_per_hour=3) as (
        _,
        client,
        _llm,
    ):
        codes = [
            (await ask(client, "tell me a joke")).status_code,
            (await stream(client, "tell me a joke")).status_code,
            (await ask(client, "tell me a joke")).status_code,
        ]
        blocked = await stream(client, "tell me a joke")
        blocked_post = await ask(client, "tell me a joke")
    assert codes == [200, 200, 200]
    assert blocked.status_code == blocked_post.status_code == 429
    assert blocked.json()["code"] == "rate_limited"
    assert int(blocked.headers["retry-after"]) >= 1
    assert blocked.headers["content-type"].startswith("application/problem+json")


async def test_the_address_limit_is_shared_with_the_post_route(
    database_settings: Settings,
) -> None:
    address = random_ip()
    async with stream_app(database_settings, rate_limit_assistant_per_ip_per_hour=2) as (
        app,
        _client,
        _llm,
    ):
        codes = []
        for index in range(4):  # every request is a fresh session from one address
            async with second_client(app, address) as fresh:
                send = stream if index % 2 else ask
                codes.append((await send(fresh, "tell me a joke")).status_code)
    assert codes == [200, 200, 429, 429]


async def test_the_global_ceiling_is_shared_with_the_post_route(
    database_settings: Settings,
) -> None:
    async with stream_app(database_settings, rate_limit_assistant_global_per_minute=2) as (
        app,
        _client,
        _llm,
    ):
        import secrets
        from dataclasses import replace

        from app.platform.rate_limit import RateRule

        unique = RateRule(f"assistant-global-{secrets.token_hex(4)}", 2, 60)
        app.state.rate_rules = replace(app.state.rate_rules, assistant_global=unique)
        results = []
        for index in range(3):
            async with second_client(app, random_ip()) as fresh:
                send = stream if index == 1 else ask
                results.append((await send(fresh, "tell me a joke")).status_code)
    assert results == [200, 200, 429]


async def test_token_budgets_apply_to_streamed_turns_like_plain_ones(
    database_settings: Settings, catalog: None
) -> None:
    async with stream_app(database_settings, ai_tokens_per_session=1) as (_, client, _llm):
        streamed = parse_sse((await stream(client, QUERY)).content).data("done")[0]
        plain = (await ask(client, QUERY)).json()
    for reply in (streamed, plain):
        assert reply["mode"] == "keyword_fallback"
        assert reply["fallback_reason"] == "budget_exhausted"


async def test_a_plain_turn_spends_the_budget_a_streamed_turn_would_need(
    database_settings: Settings, catalog: None
) -> None:
    """Provider calls of both routes are charged to the same session budget."""
    async with stream_app(database_settings) as (app, client, _llm):
        metas = observe(app)
        await ask(client, QUERY)
        await stream(client, QUERY)
    plain, streamed = metas
    assert (plain.streamed, streamed.streamed) == (False, True)
    assert (plain.llm_calls, plain.usage.total) == (streamed.llm_calls, streamed.usage.total)


async def test_no_stack_trace_or_internal_text_leaks_when_the_turn_breaks(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("secret internal detail: postgres://user:pw@db")

    error = Unavailable("down", provider="mock", operation="generate")
    async with stream_app(database_settings) as (app, client, _llm):
        use_port(app, Stub(error))
        monkeypatch.setattr(AssistantService, "_fallback_reply", broken)
        metas = observe(app)
        response = await stream(client, QUERY)
    assert response.status_code == 200  # the stream had started: the error is an event
    sse = parse_sse(response.content)
    assert sse.names[-1] == "error"
    assert "done" not in sse.names
    assert sse.data("error")[0] == {
        "code": "assistant_error",
        "message": "The assistant could not answer right now. Please try again.",
    }
    for leak in ("secret", "postgres", "Traceback", "RuntimeError"):
        assert leak not in response.text
    assert [(m.outcome, m.streamed, m.error_class) for m in metas] == [
        ("error", True, "RuntimeError")
    ]
    assert_valid_events(response.content)


async def test_openapi_documents_the_stream_route_and_its_events(
    database_settings: Settings,
) -> None:
    async with stream_app(database_settings) as (_, client, _llm):
        spec = (await client.get("/api/v1/openapi.json")).json()
    operation = spec["paths"]["/api/v1/assistant/messages/stream"]["post"]
    assert operation["operationId"] == "assistant_stream_message"
    ok = operation["responses"]["200"]["content"]
    assert list(ok) == ["text/event-stream"]  # not documented as JSON
    assert {"403", "404", "422", "429"} <= set(operation["responses"])
    events = spec["components"]["schemas"]
    for name in ("StatusEvent", "ProductsEvent", "ComparisonEvent", "MessageEvent", "DoneEvent"):
        assert name in events
    assert {"ErrorEvent"} <= set(events)
    assert (
        "ai_assistant_streaming"
        in spec["components"]["schemas"]["PublicFlagsResponse"]["properties"]
    )
