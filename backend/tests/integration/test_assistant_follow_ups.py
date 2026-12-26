"""Follow-ups, budgets, brands and specifications on the real demo seed (findings m6-01 to
m6-04, m6-08): a follow-up keeps what was said, and every requirement is applied or reported."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.modules.catalog.seeding import CatalogSeeder
from tests.integration.assistant_support import ask, assistant_app

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions, conversations and rate limits need Redis."""


@pytest.fixture
async def seeded(session: AsyncSession) -> None:
    await CatalogSeeder(session).seed()


async def turns(settings: Settings, *messages: str) -> list[dict[str, Any]]:
    replies: list[dict[str, Any]] = []
    async with assistant_app(settings) as (_, client, _llm):
        for message in messages:
            previous = replies[-1]["conversation_id"] if replies else None
            replies.append((await ask(client, message, previous)).json())
    return replies


def facts(engine: Engine, body: dict[str, Any], key: str) -> list[Any]:
    """The value of one specification for every product of the reply, from the database."""
    query = text(
        "SELECT coalesce(s.value_text, s.value_numeric::text, s.value_bool::text) "
        "FROM products p JOIN product_specs s ON s.product_id = p.id "
        "JOIN category_attributes a ON a.id = s.attribute_id WHERE p.slug = :slug AND a.key = :key"
    )
    with engine.connect() as conn:
        return [
            conn.execute(query, {"slug": p["slug"], "key": key}).scalar_one()
            for p in body["products"]
        ]


def categories(body: dict[str, Any]) -> set[str]:
    return {p["category_slug"] for p in body["products"]}


LAPTOPS = {"gaming-laptops", "ultrabooks"}


@pytest.mark.parametrize(
    ("follow_up", "key", "least"),
    [
        ("with at least 16GB RAM", "ram_gb", 16),
        ("with 32 GB RAM", "ram_gb", 32),
        ("at least 1 TB storage", "storage_gb", 1000),
    ],
)
async def test_a_follow_up_keeps_category_and_budget(
    database_settings: Settings,
    seeded: None,
    clean_tables: Engine,
    follow_up: str,
    key: str,
    least: int,
) -> None:
    _, body = await turns(database_settings, "laptop under $1,500", follow_up)
    assert body["budget_cents"] == 150_000
    assert body["products"]
    assert categories(body) <= LAPTOPS
    assert body["notice"] is None
    assert all(p["price_cents"] <= 150_000 for p in body["products"])
    assert all(float(v) >= least for v in facts(clean_tables, body, key))


async def test_a_display_the_category_cannot_filter_is_reported(
    database_settings: Settings, seeded: None
) -> None:
    for follow_up in ("4K display", "with a better display"):
        _, body = await turns(database_settings, "laptop under $1,500", follow_up)
        assert categories(body) <= LAPTOPS
        assert body["budget_cents"] == 150_000
        assert "could not apply" in body["notice"]
        assert "match your request" not in body["message"]


@pytest.mark.parametrize("message", ["laptop cheaper than $900", "laptop cheaper than 900"])
async def test_cheaper_than_an_amount_is_a_budget(
    database_settings: Settings, seeded: None, message: str
) -> None:
    (body,) = await turns(database_settings, message)
    assert body["budget_cents"] == 90_000
    assert body["products"]
    assert all(p["price_cents"] <= 90_000 for p in body["products"])


async def test_another_product_keeps_the_budget_but_not_the_specifications(
    database_settings: Settings, seeded: None
) -> None:
    _, body = await turns(database_settings, "a laptop with 32 GB RAM under $1,500", "headphones")
    assert body["budget_cents"] == 150_000
    assert categories(body) <= {"over-ear-headphones", "earbuds"}
    assert body["notice"] is None


async def test_brands_are_included_excluded_and_kept(
    database_settings: Settings, seeded: None
) -> None:
    only, kept = await turns(database_settings, "a Vexel laptop", "under $2,000")
    assert {p["brand"] for p in only["products"] + kept["products"]} == {"Vexel"}
    (without,) = await turns(database_settings, "a laptop, but not a Vexel")
    assert without["products"]
    assert "Vexel" not in {p["brand"] for p in without["products"]}


async def test_an_unknown_brand_is_said_to_be_unknown(
    database_settings: Settings, seeded: None
) -> None:
    (body,) = await turns(database_settings, "Sony headphones under $200")
    assert "do not have the brand Sony" in body["notice"]
    assert "match your request" not in body["message"]


@pytest.mark.parametrize(
    ("message", "named"),
    [
        ("laptop with a fingerprint reader", "fingerprint reader"),
        ("keyboard with brown switches", "brown switches"),
    ],
)
async def test_an_unsupported_specification_is_named(
    database_settings: Settings, seeded: None, message: str, named: str
) -> None:
    (body,) = await turns(database_settings, message)
    assert named in body["notice"]
    assert "match your request" not in body["message"]


@pytest.mark.parametrize(
    "message",
    [
        "a TV under $300 but at least $600",
        "an OLED monitor with an IPS panel",
        "a Vexel laptop but not Vexel",
        "speakers under 100 euros",
        "a laptop, I can spend a few hundred",
    ],
)
async def test_a_contradiction_or_unreadable_budget_gets_a_question(
    database_settings: Settings, seeded: None, message: str
) -> None:
    (body,) = await turns(database_settings, message)
    assert body["products"] == []
    assert body["budget_cents"] is None
    assert body["mode"] == "assistant"
    assert body["message"].endswith("?")


async def test_the_answer_to_a_budget_question_keeps_the_request(
    database_settings: Settings, seeded: None
) -> None:
    _, body = await turns(database_settings, "speakers under 100 euros", "$120 then")
    assert categories(body) == {"speakers"}
    assert body["budget_cents"] == 12_000


async def test_the_cheapest_mouse_comes_first(
    database_settings: Settings, seeded: None, clean_tables: Engine
) -> None:
    (body,) = await turns(database_settings, "cheapest wireless mouse")
    with clean_tables.connect() as conn:
        lowest = conn.execute(
            text(
                "SELECT min(p.price_cents) FROM products p JOIN categories c ON c.id = "
                "p.category_id JOIN product_specs s ON s.product_id = p.id JOIN "
                "category_attributes a ON a.id = s.attribute_id JOIN inventory_items i ON "
                "i.product_id = p.id WHERE c.slug = 'mice' AND p.status = 'active' AND "
                "a.key = 'wireless' AND s.value_bool AND i.on_hand > 0"
            )
        ).scalar_one()
    assert body["products"][0]["price_cents"] == lowest


async def test_the_answer_to_the_brand_question_is_remembered(
    database_settings: Settings, seeded: None
) -> None:
    asked, answered, later = await turns(
        database_settings,
        "I doubt Vexel would do for a laptop",
        "leave it out",
        "under $1,500",
    )
    assert asked["message"].startswith("Should I leave out Vexel?")
    assert asked["products"] == []
    for body in (answered, later):
        assert body["products"]
        assert not any("vexel" in p["slug"] for p in body["products"])


async def test_a_minimum_price_is_not_carried_to_another_product(
    database_settings: Settings, seeded: None
) -> None:
    _, body = await turns(database_settings, "laptop over $1,000", "show me headphones")
    assert body["products"]
    assert "minimum price of $1,000" in body["notice"]


async def test_the_most_or_least_question_is_answered_in_two_turns(
    database_settings: Settings, seeded: None
) -> None:
    asked, answered = await turns(database_settings, "a laptop, over $900? no thanks", "the most")
    assert "from that amount, or at any price" in asked["message"]
    assert (asked["products"], asked["budget_cents"], asked["min_budget_cents"]) == ([], None, None)
    assert answered["budget_cents"] == 90_000
    assert answered["products"]
    assert max(p["price_cents"] for p in answered["products"]) <= 90_000


async def test_an_applied_minimum_is_reported_as_data_not_prose(
    database_settings: Settings, seeded: None
) -> None:
    (body,) = await turns(database_settings, "a laptop over $900")
    assert (body["min_budget_cents"], body["budget_cents"]) == (90_000, None)
    assert "$900" not in body["message"]  # only card prices are written in the text (AC-041)
    assert min(p["price_cents"] for p in body["products"]) >= 90_000
