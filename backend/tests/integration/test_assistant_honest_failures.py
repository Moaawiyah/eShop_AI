"""A comparison never substitutes a product, and a failed catalog search is never reported as
"no match" (findings m6-05, V3-new-01, arch-05; NFR-REL-003, FR-AI-007)."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.integrations.mcp.errors import ToolOutputError, ToolTimeoutError
from app.integrations.mcp.registry import ToolRegistry
from app.modules.ai.reference import CatalogFacts
from app.modules.catalog import CatalogService
from app.modules.catalog.listing import ProductListing
from app.modules.catalog.models import Product
from tests.integration.assistant_catalog import build_assistant_catalog
from tests.integration.assistant_support import MESSAGES, ask, assistant_app, observe
from tests.integration.conftest import RedisDown

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _catalog(live_redis: None, session: AsyncSession) -> None:
    await build_assistant_catalog(session)


def said(body: dict[str, Any]) -> str:
    return f"{body['message']} {body['notice'] or ''}"


def compared(body: dict[str, Any]) -> list[str]:
    return body["comparison"]["slugs"] if body["comparison"] else []


async def reply_to(settings: Settings, message: str, **overrides: Any) -> dict[str, Any]:
    async with assistant_app(settings, **overrides) as (_, client, _llm):
        response = await ask(client, message)
    assert response.status_code == 200
    return dict(response.json())


@pytest.mark.parametrize(
    ("missing", "message"),
    [
        ("Dell XPS 15", "Compare the Vexel Strider with the Dell XPS 15"),
        ("dell xps", "compare vexel strider vs dell xps"),
        ("Old Model", "Compare the Vexel Strider and the Old Model"),  # archived
        ("Draft Model", "Compare the Draft Model and the Vexel Strider"),
        ("Lumora Aero 4", "Compare Lumora Aero 4 with Vexel Strider"),  # near a real name
    ],
)
async def test_a_product_that_is_not_there_is_named_and_never_replaced(
    database_settings: Settings, missing: str, message: str
) -> None:
    body = await reply_to(database_settings, message)
    assert f'"{missing}"' in said(body)
    assert "could not find" in said(body)
    assert body["comparison"] is None
    assert body["products"] == []
    assert "Vexel Strider" in said(body)
    assert "nothing to compare" in said(body)
    for other in ("Lumora Aero,", "Lumora Pro", "Vexel Air", "Vexel Brick"):
        assert other not in said(body)


async def test_what_remains_is_compared(database_settings: Settings) -> None:
    body = await reply_to(
        database_settings, "Compare the Vexel Strider, the Zorblatt 9000 and the Lumora Aero"
    )
    assert compared(body) == ["vexel-strider", "lumora-aero"]
    assert '"Zorblatt 9000"' in said(body)


async def test_nothing_found_says_that_nothing_can_be_compared(
    database_settings: Settings,
) -> None:
    body = await reply_to(database_settings, "Compare the Dell XPS 15 and the Zorblatt 9000")
    assert body["comparison"] is None
    assert body["products"] == []
    assert '"Dell XPS 15"' in said(body)
    assert '"Zorblatt 9000"' in said(body)
    assert "nothing to compare" in said(body)


async def test_a_name_that_fits_several_products_is_not_guessed(
    database_settings: Settings,
) -> None:
    body = await reply_to(database_settings, "Compare Vexel and Lumora Aero")
    assert body["comparison"] is None
    assert "More than one product matches" in said(body)


async def test_an_out_of_stock_product_is_named_as_unavailable(
    database_settings: Settings,
) -> None:
    body = await reply_to(database_settings, "Compare the Vexel Brick and the Vexel Strider")
    assert compared(body) == ["vexel-brick", "vexel-strider"]
    assert "Vexel Brick is currently out of stock" in said(body)


@pytest.mark.parametrize(
    "message",
    [
        "Compare the Vexel Strider and the Lumora Aero, which has the better battery?",
        "Compare Vexel Strider vs Lumora Aero for video editing please",
        "what is the difference between the Vexel Strider and the Lumora Aero laptop",
        "Compare the Vexel Strider and Lumora Aero, thanks",
    ],
)
async def test_ordinary_words_around_the_names_are_not_reported_missing(
    database_settings: Settings, message: str
) -> None:
    body = await reply_to(database_settings, message)
    assert compared(body) == ["vexel-strider", "lumora-aero"], said(body)
    assert "could not find" not in said(body)


async def test_a_shown_product_archived_since_is_named(
    database_settings: Settings, session: AsyncSession
) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        first = (await ask(client, "laptops under $1,300")).json()
        gone = first["products"][0]
        await session.execute(
            update(Product).where(Product.slug == gone["slug"]).values(status="archived")
        )
        await session.commit()
        body = (await ask(client, "compare the first three", first["conversation_id"])).json()
    assert f'"{gone["name"]}"' in said(body)
    assert "no longer available" in said(body)
    assert compared(body) == [p["slug"] for p in first["products"][1:3]]


# --- failed searches ---

QUESTIONS = [
    "laptops under $1,200",
    "Do you have Vexel headphones?",
    "Compare the Vexel Strider and the Lumora Aero",
    "a laptop under $1,500 with more than 8 GB RAM",
]


def assert_reported_as_failed(body: dict[str, Any], reason: str) -> None:
    assert body["mode"] == "keyword_fallback", said(body)
    assert body["fallback_reason"] == reason
    assert "search failed" in said(body)
    for claim in ("could not find", "no matching", "need at least two"):
        assert claim not in said(body)
    assert body["products"] == []


@pytest.mark.parametrize(
    ("error", "reason"),
    [(ToolTimeoutError, "timeout"), (ToolOutputError, "provider_unavailable")],
)
@pytest.mark.parametrize("message", QUESTIONS)
async def test_a_failed_search_is_reported_and_a_retry_works(
    database_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    error: type[Exception],
    reason: str,
    message: str,
) -> None:
    original = ToolRegistry._run

    async def failing(self: ToolRegistry, spec: Any, arguments: Any) -> Any:
        if spec.name in ("search_products", "compare_products", "get_product"):
            raise error
        return await original(self, spec, arguments)

    async with assistant_app(database_settings) as (app, client, _llm):
        metas = observe(app)
        monkeypatch.setattr(ToolRegistry, "_run", failing)
        body = (await ask(client, message)).json()
        monkeypatch.setattr(ToolRegistry, "_run", original)
        again = (await ask(client, message, body["conversation_id"])).json()
    assert_reported_as_failed(body, reason)
    assert metas[0].error_class in ("catalog_timeout", "catalog_unavailable")
    assert again["mode"] != "keyword_fallback", said(again)


async def test_a_really_slow_search_times_out_and_is_reported(
    database_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def slow(*_args: Any, **_kwargs: Any) -> Any:
        await asyncio.sleep(30)

    original = ToolRegistry._run

    async def quick(self: ToolRegistry, spec: Any, arguments: Any) -> Any:
        return await original(self, replace(spec, timeout_seconds=0.2), arguments)

    monkeypatch.setattr(ProductListing, "run", slow)
    monkeypatch.setattr(CatalogFacts, "brands", _no_brands)
    monkeypatch.setattr(ToolRegistry, "_run", quick)
    body = await reply_to(database_settings, "laptops under $1,200")
    assert_reported_as_failed(body, "timeout")


async def _no_brands(_self: object) -> list[tuple[str, str]]:
    return []


@pytest.mark.parametrize("overrides", [{"feature_ai_assistant": False}, {}])
async def test_the_keyword_fallback_never_turns_a_failed_search_into_no_match(
    database_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
    overrides: dict[str, Any],
) -> None:
    async def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("database detail")

    async with assistant_app(database_settings, **overrides) as (app, client, _llm):
        token = (await client.get("/api/v1/auth/csrf")).json()["csrf_token"]
        if not overrides:  # Redis partially down: the other keyword-only path
            monkeypatch.setattr(app.state.rate_limiter, "hit", redis_down)
        monkeypatch.setattr(ProductListing, "run", broken)
        sent = await client.post(
            MESSAGES, json={"message": "vexel laptop"}, headers={"X-CSRF-Token": token}
        )
        body = sent.json()
    assert "search failed" in said(body)
    assert "could not find" not in said(body)
    assert "database detail" not in said(body)


async def test_a_broken_attribute_lookup_is_logged_not_ignored(
    database_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("database detail")

    monkeypatch.setattr(CatalogService, "category", broken)
    body = await reply_to(database_settings, "a laptop with at least 16 GB RAM")
    assert body["mode"] == "keyword_fallback"
    assert "Assistant turn failed (RuntimeError)" in caplog.text
    assert "database detail" not in caplog.text


async def test_a_message_with_only_a_price_asks_what_to_look_for(
    database_settings: Settings,
) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        first = (await ask(client, "under $1,000")).json()
        then = (await ask(client, "laptops", first["conversation_id"])).json()
    assert "could not find" not in said(first)
    assert "What kind of product" in first["message"]
    assert first["mode"] == "assistant"
    assert first["products"] == []
    assert then["budget_cents"] == 100_000
    assert then["products"]
    assert all(p["price_cents"] <= 100_000 for p in then["products"])


@pytest.mark.parametrize(
    "message", ["my budget is 900 dollars", "something good please", "$500 max"]
)
async def test_nothing_to_search_for_is_never_no_match(
    database_settings: Settings, message: str
) -> None:
    body = await reply_to(database_settings, message)
    assert "What kind of product" in body["message"], said(body)


async def test_a_full_redis_outage_is_a_503_and_browsing_stays_up(
    database_settings: Settings, monkeypatch: pytest.MonkeyPatch, redis_down: RedisDown
) -> None:
    async with assistant_app(database_settings) as (app, client, _llm):
        assert (await ask(client, "vexel laptop")).status_code == 200
        token = (await client.get("/api/v1/auth/csrf")).json()["csrf_token"]
        monkeypatch.setattr(app.state.redis.client, "execute_command", redis_down)
        refused = await client.post(
            MESSAGES, json={"message": "vexel laptop"}, headers={"X-CSRF-Token": token}
        )
        browsing = await client.get("/api/v1/products")
    assert refused.status_code == 503
    assert refused.headers["Retry-After"]
    assert browsing.status_code == 200


@pytest.mark.parametrize(
    "message",
    [
        "compare vexel strider and lumora aero thx",
        "compare vexel strider and lumora aero today",
        "Compare the Vexel Strider and the Lumora Aero before I buy",
        "Compare the Vexel Strider and the Lumora Aero as well, no rush",
        "Compare the Vexel Strider and the Lumora Aero. How heavy are they?",
        "ok now compare vexel strider and lumora aero",
        "also, i wanna compare vexel strider and lumora aero",
        "let's compare vexel strider and lumora aero. What do you think?",
    ],
)
async def test_talk_around_two_names_changes_nothing(
    database_settings: Settings, message: str
) -> None:
    body = await reply_to(database_settings, message)
    assert sorted(compared(body)) == ["lumora-aero", "vexel-strider"]
    assert "could not find" not in said(body)


async def test_names_that_were_not_read_are_said_to_be_left_out(
    database_settings: Settings,
) -> None:
    many = ", ".join(f"Zorblatt {n}00x" for n in range(20))
    body = await reply_to(database_settings, f"compare vexel strider, lumora aero, {many}")
    assert "did not read every name" in said(body)


async def test_a_mail_signature_is_not_reported_as_a_missing_product(
    database_settings: Settings,
) -> None:
    body = await reply_to(
        database_settings, "compare vexel strider and lumora aero. Sent from my iPhone"
    )
    assert sorted(compared(body)) == ["lumora-aero", "vexel-strider"]
    assert "could not find" not in said(body)


async def test_the_names_are_read_again_when_the_catalog_changes(
    database_settings: Settings, session: AsyncSession
) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        first = (await ask(client, "compare vexel strider and lumora aero")).json()
        await session.execute(
            update(Product).where(Product.slug == "lumora-aero").values(name="Lumora Halcyon")
        )
        await session.commit()
        second = (await ask(client, "compare vexel strider and lumora halcyon")).json()
    assert sorted(compared(first)) == ["lumora-aero", "vexel-strider"]
    assert "could not find" not in said(second)
    assert sorted(compared(second)) == ["lumora-aero", "vexel-strider"]


async def test_the_reply_names_what_was_compared_and_what_was_not_understood(
    database_settings: Settings,
) -> None:
    body = await reply_to(database_settings, "compare vexel strider, steam deck and lumora aero")
    assert sorted(compared(body)) == ["lumora-aero", "vexel-strider"]
    assert "Vexel Strider" in body["message"]
    assert "Lumora Aero" in body["message"]
    assert '"steam deck"' in said(body)
    near = await reply_to(database_settings, "compare vexel strider and lumora aero carbon")
    assert '"carbon"' in said(near)
