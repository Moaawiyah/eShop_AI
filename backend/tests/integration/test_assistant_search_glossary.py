"""The assistant's category resolution with the search glossary (SHOP-077, ADR-0023 (a))."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from tests.integration.assistant_catalog import ACTIVE, build_assistant_catalog
from tests.integration.assistant_support import ask, assistant_app

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions, conversations and rate limits need Redis."""


@pytest.fixture(autouse=True)
async def catalog(session: AsyncSession) -> None:
    await build_assistant_catalog(session)


def categories(body: dict[str, object]) -> set[str]:
    products = body["products"]
    assert isinstance(products, list)
    return {ACTIVE[p["slug"]].category for p in products}


async def test_an_aliased_request_is_answered_with_the_category_inside_the_budget(
    database_settings: Settings,
) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        body = (await ask(client, "I am looking for a notebook under $1,000")).json()
    assert body["mode"] == "assistant"
    assert categories(body) == {"laptops"}
    assert all(p["price_cents"] <= 100_000 for p in body["products"])  # the budget stays hard


async def test_the_head_noun_beats_a_category_word_in_the_context(
    database_settings: Settings,
) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        body = (await ask(client, "headphones to use with my laptop")).json()
    assert body["mode"] == "assistant"
    assert categories(body) == {"headphones"}


async def test_an_unknown_alias_target_is_harmless(database_settings: Settings) -> None:
    """ "cellphone" maps to a category this catalog does not have: a plain no-match answer."""
    async with assistant_app(database_settings) as (_, client, _llm):
        body = (await ask(client, "a cellphone for my mother")).json()
    assert body["mode"] == "no_match"
    assert body["products"] == []
