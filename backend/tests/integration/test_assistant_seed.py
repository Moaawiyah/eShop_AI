"""The assistant against the real demo seed (AC-040, AC-041, AC-042, AC-029) and the
gateway's tool-call cap against the registry."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.integrations.mcp import Caller, TurnCounter
from app.modules.ai.bootstrap import build_tool_registry
from app.modules.ai.errors import AssistantDegraded
from app.modules.ai.gateway import ToolGateway
from app.modules.catalog.seeding import CatalogSeeder
from tests.integration.assistant_support import ask, assistant_app

pytestmark = pytest.mark.anyio
QUERIES = [
    ("I need a laptop for video editing under $1,500", 150_000),
    ("a gaming laptop under $2,000", 200_000),
    ("laptop under $900", 90_000),
    ("a smartphone under $600", 60_000),
    ("headphones under $150", 15_000),
    ("a monitor under $400", 40_000),
    ("a tablet under $500", 50_000),
    ("a laptop with 16 GB RAM under $1,800", 180_000),
    ("a keyboard under $100", 10_000),
    ("noise cancelling headphones under $300", 30_000),
    ("a laptop", None),
    ("a phone with 5G", None),
]


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions, conversations and rate limits need Redis."""


@pytest.fixture
async def seeded(session: AsyncSession) -> None:
    await CatalogSeeder(session).seed()


def active_prices(engine: Engine) -> dict[str, int]:
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT slug, price_cents FROM products WHERE status = 'active'"))
        return dict(rows.all())


async def test_every_query_is_grounded_active_and_within_budget(
    database_settings: Settings, seeded: None, clean_tables: Engine
) -> None:
    prices = active_prices(clean_tables)
    answered = 0
    async with assistant_app(database_settings) as (_, client, _llm):
        for message, budget in QUERIES:
            body = (await ask(client, message)).json()
            assert body["mode"] in {"assistant", "no_match"}, message
            for product in body["products"]:
                assert product["slug"] in prices  # AC-040
                assert product["price_cents"] == prices[product["slug"]]  # AC-041
                assert budget is None or product["price_cents"] <= budget  # AC-042
                assert product["availability"] in {"in_stock", "low_stock"}
                assert "on_hand" not in product  # AC-029
            answered += bool(body["products"])
    assert answered >= 8  # the seed has real matches for most of these


async def test_the_demo_scenario_gives_cards_whose_prices_match_the_catalog(
    database_settings: Settings, seeded: None, clean_tables: Engine
) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        body = (await ask(client, "I need a laptop for video editing under $1,500")).json()
        follow = (await ask(client, "compare them", body["conversation_id"])).json()
    assert body["mode"] == "assistant"
    assert len(body["products"]) >= 2  # CW-08: "Compare these" needs comparable products
    assert {p["category_slug"] for p in body["products"]} == {body["products"][0]["category_slug"]}
    assert all(p["price_cents"] <= 150_000 for p in body["products"])
    assert "match your request" in body["message"]  # the mock text passed grounding, no template
    assert follow["mode"] == "assistant"
    assert follow["comparison"]["slugs"] == [p["slug"] for p in follow["products"]]
    async with assistant_app(database_settings) as (_, client, _llm):
        first = (await ask(client, "I need a laptop for video editing under $1,500")).json()
        cid = first["conversation_id"]
        cheaper = (await ask(client, "show me cheaper ones", cid)).json()
        ram = (await ask(client, "which has more RAM?", cid)).json()
    assert cheaper["conversation_id"] == ram["conversation_id"] == cid  # the conversation is kept
    assert cheaper["mode"] in {"assistant", "no_match"}
    assert ram["mode"] in {"assistant", "no_match", "refusal"}
    assert all(
        p["price_cents"] < max(q["price_cents"] for q in first["products"])
        for p in cheaper["products"]
    )


async def test_the_tool_call_cap_is_a_hard_stop(session: AsyncSession) -> None:
    registry = build_tool_registry(session)
    gateway = ToolGateway(registry, Caller.anonymous(), TurnCounter(5))
    for _ in range(5):
        await gateway.categories()
    with pytest.raises(AssistantDegraded) as stop:
        await gateway.categories()  # the sixth
    assert stop.value.reason == "budget_exhausted"
    assert gateway.calls == 5


async def test_the_fallback_returns_cards_for_the_cw08_sentence_when_the_budget_is_exhausted(
    database_settings: Settings, seeded: None, clean_tables: Engine
) -> None:
    prices = active_prices(clean_tables)
    async with assistant_app(
        database_settings, ai_tokens_per_request=100, ai_max_output_tokens=50
    ) as (_, client, _llm):
        body = (await ask(client, "I need a laptop for video editing under $1,500")).json()
    assert body["mode"] == "keyword_fallback"
    assert body["fallback_reason"] == "budget_exhausted"
    assert body["products"]  # relevant cards, not an empty list
    assert all(p["price_cents"] == prices[p["slug"]] for p in body["products"])
