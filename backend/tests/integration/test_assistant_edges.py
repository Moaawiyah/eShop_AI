"""Edge paths: keyword search without a category, catalog failures, store failures."""

from __future__ import annotations

import logging

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.integrations.mcp import ToolFailedError
from app.modules.ai.gateway import ToolGateway
from app.modules.ai.hooks import conversation_eraser
from tests.integration.assistant_catalog import build_assistant_catalog
from tests.integration.assistant_support import CONVERSATIONS, ask, assistant_app

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions, conversations and rate limits need Redis."""


@pytest.fixture
async def catalog(session: AsyncSession) -> None:
    await build_assistant_catalog(session)


async def test_without_a_category_the_words_are_a_keyword_search(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        found = (await ask(client, "something from lumora")).json()
        nothing = (await ask(client, "something from zzzqqq")).json()
    assert found["mode"] == "assistant"
    assert {p["slug"].split("-")[0] for p in found["products"]} == {"lumora"}
    assert nothing["mode"] == "no_match"


async def failing_search(*_args: object, **_kwargs: object) -> None:
    raise ToolFailedError("tool_failed", "The tool could not complete the request.")


async def test_a_broken_catalog_degrades_instead_of_claiming_no_match(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ToolGateway, "search", failing_search)
    async with assistant_app(database_settings) as (_, client, _llm):
        body = (await ask(client, "a laptop under $1,000")).json()
    assert body["mode"] == "keyword_fallback"
    assert body["fallback_reason"] == "provider_unavailable"
    assert body["products"] == []  # even the fallback search failed, and still answered


async def test_an_expected_catalog_refusal_is_just_no_match(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refused(*_args: object, **_kwargs: object) -> None:
        raise ToolFailedError("invalid_filter", "Unknown filter.")

    monkeypatch.setattr(ToolGateway, "search", refused)
    async with assistant_app(database_settings) as (_, client, _llm):
        body = (await ask(client, "a laptop with 16 GB RAM")).json()
    assert body["mode"] == "no_match"


async def test_an_unexpected_error_in_the_fallback_search_still_answers(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("bug")

    monkeypatch.setattr(ToolGateway, "search", boom)
    async with assistant_app(database_settings, feature_ai_assistant=False) as (_, client, _llm):
        response = await ask(client, "lumora laptop")
    assert response.status_code == 200
    assert response.json()["mode"] == "keyword_fallback"


async def test_store_failures_do_not_break_reset_or_saving(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down(*_args: object, **_kwargs: object) -> None:
        raise RedisConnectionError("down")

    async with assistant_app(database_settings) as (app, client, _llm):
        cid = (await ask(client, "a laptop under $1,000")).json()["conversation_id"]
        store = app.state.assistant.conversations
        monkeypatch.setattr(store, "delete", down)
        assert (await client.delete(f"{CONVERSATIONS}/{cid}")).status_code == 503
        monkeypatch.setattr(store, "commit", down)
        answered = await ask(client, "a laptop under $1,000", cid)  # saving fails: still answers
    assert answered.status_code == 200
    assert answered.json()["mode"] == "assistant"


async def test_the_sign_out_hook_never_raises(caplog: pytest.LogCaptureFixture) -> None:
    class Broken:
        async def delete_all(self, _session: str) -> int:
            raise RedisConnectionError("down")

    with caplog.at_level(logging.WARNING):
        await conversation_eraser(Broken())("hash")  # type: ignore[arg-type]
    assert "cleanup failed" in caplog.text


async def test_an_overlong_comparison_phrase_list_is_noted(
    database_settings: Settings, catalog: None
) -> None:
    names = "Vexel Strider, Lumora Pro, Vexel Air, Lumora Aero, Nova Slate and Vexel Buds"
    async with assistant_app(database_settings) as (_, client, _llm):
        body = (await ask(client, f"compare {names}")).json()
    assert len(body["comparison"]["slugs"]) == 4
    assert "up to 4" in body["notice"]
