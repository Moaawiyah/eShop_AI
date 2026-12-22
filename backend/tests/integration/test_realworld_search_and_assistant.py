"""Search and the assistant with genuine names (SHOP-128): type words, constraints, honesty."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from tests.integration.assistant_support import RecordingMock, ask, assistant_app
from tests.integration.auth_support import running_app
from tests.integration.realworld_support import (
    add_operator,
    headphones,
    load_catalog,
    monitor,
    realworld_settings,
    seed_taxonomy,
)
from tests.unit.realworld_records import fact, record

pytestmark = pytest.mark.anyio
API = "/api/v1"
STRIDER, STRIDER_PRO = "Vexel Strider 7", "Vexel Strider 7 Pro"


@pytest.fixture
def settings(database_settings: Settings) -> Settings:
    return realworld_settings(database_settings)


def _monitor(model: str, resolution: str, usb_c: bool) -> dict[str, Any]:
    specs = {
        "resolution": fact(resolution, f"{resolution} pixels"),
        "usb_c_power_delivery": fact(usb_c, "USB-C power delivery", note="Stated by this text"),
    }
    return monitor(model, specs=specs, description=f"A monitor with {resolution} pixels.")


@pytest.fixture
async def catalog(
    clean_tables: Engine, live_redis: None, settings: Settings, tmp_path: Path
) -> AsyncIterator[None]:
    """Names without their type, as makers write them."""
    database = Database(settings)
    try:
        await seed_taxonomy(database)
        add_operator(clean_tables)
        await load_catalog(
            database,
            settings,
            tmp_path,
            headphones(name=STRIDER),
            headphones("Strider 7 Pro", hours=45, name=STRIDER_PRO),
            record(
                "Clicker",
                name="Vexel Clicker",
                category="mice",
                specs={"wireless": fact(True, "Wireless", note="Stated by this text")},
                description="A wireless pointing device.",
            ),
            _monitor("Pane 27", "1920 x 1080", True),
            _monitor("Pane 32", "3840 x 2160", True),
            _monitor("Pane 43", "3840 x 2160", False),
        )
        async with database.session() as session, session.begin():
            await session.execute(text("UPDATE inventory_items SET on_hand = 50"))
        yield
    finally:
        await database.dispose()


async def test_a_type_word_finds_every_product_of_that_type(
    catalog: None, settings: Settings
) -> None:
    async with running_app(settings) as (_, client):

        async def names(words: str) -> set[str]:
            found = await client.get(f"{API}/search", params={"q": words})
            return {i["name"] for i in found.json()["items"]}

        assert await names("headphones") == {STRIDER, STRIDER_PRO}
        assert await names("mouse") == {"Vexel Clicker"}
        assert await names("noise cancelling headphones") == {STRIDER, STRIDER_PRO}
        # Products with every word are the whole answer; typos still find something.
        assert await names("4k monitor") == {"Arcwave Pane 32 Monitor", "Arcwave Pane 43 Monitor"}
        assert STRIDER in await names("hedphones")
        assert await names("mice") == {"Vexel Clicker"}
        assert await names("mointor") == await names("monitor") != set()
        found = await client.get(f"{API}/search", params={"q": "strider 7 pro"})
        assert found.json()["items"][0]["name"] == STRIDER_PRO
        found = await client.get(f"{API}/search", params={"q": "vexel strider 7"})
        assert [i["name"] for i in found.json()["items"]] == [STRIDER, STRIDER_PRO]


async def _replies(settings: Settings, *questions: str) -> list[dict[str, Any]]:
    async with assistant_app(settings, provider=RecordingMock()) as (_, client, _provider):
        await client.get(f"{API}/auth/csrf")
        return [(await ask(client, q)).json() for q in questions]


def _names(reply: dict[str, Any]) -> list[str]:
    return [p["name"] for p in reply["products"]]


async def test_the_assistant_applies_resolution_and_usb_c(
    catalog: None, settings: Settings
) -> None:
    reply, mouse = await _replies(
        settings, "Recommend a 4K monitor with USB-C", "Suggest a cheap wireless mouse"
    )
    assert _names(reply) == ["Arcwave Pane 32 Monitor"]
    assert _names(mouse) == ["Vexel Clicker"]


async def test_a_named_product_is_described_from_its_sourced_facts(
    catalog: None, settings: Settings
) -> None:
    battery, water = await _replies(
        settings,
        "What is the battery life of the Strider 7 Pro?",
        "Is the Vexel Strider 7 waterproof?",
    )
    assert _names(battery) == [STRIDER_PRO]
    assert "Battery life: 45 h" in battery["message"]
    assert _names(water)[0] == STRIDER
    assert "do not state: water resistance" in water["message"]
    assert "$" not in battery["message"] + water["message"]


async def test_a_named_product_over_the_budget_is_not_shown(
    catalog: None, settings: Settings
) -> None:
    (reply,) = await _replies(settings, "Do you have the Vexel Strider 7 Pro under $2?")
    assert reply["products"] == []
    assert "outside your price limit" in reply["message"]


async def test_a_missing_model_is_said_to_be_missing(catalog: None, settings: Settings) -> None:
    alone, typed, compared = await _replies(
        settings,
        "Do you have the Vexel Strider 7 Ultra?",
        "Do you sell the Vexel Strider 9 headphones?",
        "Compare the Vexel Strider 7 and the Vexel Strider 9",
    )
    assert (alone["mode"], alone["products"]) == ("no_match", [])
    assert "could not find that exact model" in alone["message"]
    assert "could not find that exact model" in typed["notice"]
    assert "could not find one of the products" in compared["notice"]
    assert "nothing to compare" in compared["message"]
    assert _names(compared) == [STRIDER]  # the one that exists is shown
    assert compared["comparison"] is None


async def test_products_of_different_types_are_compared(catalog: None, settings: Settings) -> None:
    (reply,) = await _replies(settings, "Compare the Vexel Strider 7 and the Arcwave Pane 32")
    assert _names(reply) == [STRIDER, "Arcwave Pane 32 Monitor"]
    assert reply["comparison"] is not None


async def test_questions_about_reviews_are_answered_honestly(
    catalog: None, settings: Settings
) -> None:
    for reply in await _replies(
        settings, "Which headphones have the best reviews?", "What do customers say about it?"
    ):
        assert reply["products"] == []
        assert "no customer reviews or ratings" in reply["message"]


async def test_the_cheapest_product_question_gets_products(
    catalog: None, settings: Settings
) -> None:
    (reply,) = await _replies(settings, "What are the cheapest headphones?")
    assert set(_names(reply)) == {STRIDER, STRIDER_PRO}
    assert "lowest price first" in reply["message"]


async def test_values_known_for_one_product_only_are_not_called_differences(
    catalog: None, settings: Settings
) -> None:
    same, mixed = await _replies(
        settings,
        "Which is better, the Vexel Strider 7 or the Strider 7 Pro?",
        "Compare the Vexel Strider 7 and the Arcwave Pane 32",
    )
    assert _names(same) == [STRIDER, STRIDER_PRO]
    assert "The recorded values differ in 1." in same["message"]
    assert "0 specifications are recorded for all of them" in mixed["message"]
    assert not any(row["differs"] for row in mixed["comparison"]["rows"])


async def test_limits_are_never_reversed(catalog: None, settings: Settings) -> None:
    excluded, dear, wired = await _replies(
        settings, "headphones not from Vexel", "headphones over $5000", "Suggest a wired mouse"
    )
    for reply in (excluded, dear, wired):
        assert (reply["mode"], reply["products"]) == ("no_match", [])


async def test_a_follow_up_about_it_keeps_the_product(catalog: None, settings: Settings) -> None:
    async with assistant_app(settings, provider=RecordingMock()) as (_, client, _provider):
        await client.get(f"{API}/auth/csrf")
        first = (await ask(client, "Tell me about the Strider 7 Pro")).json()
        reply = (await ask(client, "Is it waterproof?", first["conversation_id"])).json()
    assert _names(reply) == [STRIDER_PRO]
    assert "do not state: water resistance" in reply["message"]


async def test_cheaper_after_a_named_product_keeps_its_type(
    catalog: None, settings: Settings
) -> None:
    async with assistant_app(settings, provider=RecordingMock()) as (_, client, _provider):
        await client.get(f"{API}/auth/csrf")

        async def then(first: str, second: str) -> tuple[dict[str, Any], dict[str, Any]]:
            one = (await ask(client, first)).json()
            return one, (await ask(client, second, one["conversation_id"])).json()

        strider, cheaper = await then("Tell me about the Strider 7", "Show me cheaper ones")
        pane, cheaper_panes = await then("Tell me about the Pane 27", "Show me cheaper ones")
    assert (_names(strider), _names(cheaper)) == ([STRIDER], [STRIDER_PRO])
    assert _names(pane) == ["Arcwave Pane 27 Monitor"]
    assert set(_names(cheaper_panes)) == {"Arcwave Pane 32 Monitor", "Arcwave Pane 43 Monitor"}
    price = pane["products"][0]["price_cents"]
    assert all(p["price_cents"] < price for p in cheaper_panes["products"])


async def test_follow_ups_about_the_shown_products(catalog: None, settings: Settings) -> None:
    async with assistant_app(settings, provider=RecordingMock()) as (_, client, _provider):
        await client.get(f"{API}/auth/csrf")
        both = (await ask(client, "Compare the Strider 7 and the Pane 32")).json()
        cheapest = (await ask(client, "Which one is the cheapest?", both["conversation_id"])).json()
        one = (await ask(client, "Tell me about the Strider 7")).json()
        text = "Compare it with the Strider 7 Pro"
        compared = (await ask(client, text, one["conversation_id"])).json()
    low = min(both["products"], key=lambda p: p["price_cents"])
    assert _names(cheapest) == [low["name"]]
    assert _names(compared) == [STRIDER, STRIDER_PRO]


async def test_a_ruled_out_product_is_not_shown(catalog: None, settings: Settings) -> None:
    (reply,) = await _replies(settings, "headphones, but not the Strider 7")
    assert _names(reply) == [STRIDER_PRO]


async def test_an_exact_part_is_not_claimed_to_match(catalog: None, settings: Settings) -> None:
    (reply,) = await _replies(settings, "a monitor or console with an RTX 4070")
    assert reply["products"]
    assert "match your request" not in reply["message"]
    assert "cannot filter by the exact part" in reply["notice"]


async def test_the_reply_says_what_was_applied(catalog: None, settings: Settings) -> None:
    line, quiet, budget = await _replies(
        settings,
        "Which Strider has the best display?",
        "Suggest the quietest monitor",
        "I don't want to spend more than $5000 on headphones, not from Arcwave",
    )
    assert set(_names(line)) == {STRIDER, STRIDER_PRO}
    assert "I applied: Strider." in line["message"]
    assert "I applied: Monitors. Anything else in your question was not checked" in quiet["message"]
    assert "up to $5,000; not Arcwave" in budget["message"]


async def test_shop_services_are_not_invented(catalog: None, settings: Settings) -> None:
    (reply,) = await _replies(settings, "Do you deliver to Germany?")
    assert (reply["mode"], reply["products"]) == ("refusal", [])
    assert "orders are simulated" in reply["message"]


async def test_a_new_request_is_not_about_the_product_shown_before(
    catalog: None, settings: Settings
) -> None:
    async with assistant_app(settings, provider=RecordingMock()) as (_, client, _provider):
        await client.get(f"{API}/auth/csrf")
        one = (await ask(client, "Tell me about the Strider 7")).json()
        text = "Recommend a monitor, I need it for school"
        other = (await ask(client, text, one["conversation_id"])).json()
        text = "Compare the first one with the Pane 32"
        compared = (await ask(client, text, other["conversation_id"])).json()
    assert {p["category_slug"] for p in other["products"]} == {"monitors"}
    assert other["products"][0]["name"] in _names(compared)


@pytest.mark.parametrize(
    "text",
    [
        "Show me all monitors",
        "This is my first monitor, what do you recommend?",
        "I need a second monitor",
        "Can you find a monitor? I need it for school",
        "Do you have a monitor? I need it by Friday",
        "Do you sell monitors? It should be sharp",
    ],
)
async def test_ordinary_words_do_not_point_at_the_product_shown_before(
    catalog: None, settings: Settings, text: str
) -> None:
    async with assistant_app(settings, provider=RecordingMock()) as (_, client, _provider):
        await client.get(f"{API}/auth/csrf")
        one = (await ask(client, "Tell me about the Strider 7")).json()
        other = (await ask(client, text, one["conversation_id"])).json()
    assert {p["category_slug"] for p in other["products"]} == {"monitors"}


async def test_named_products_win_over_the_ones_shown_before(
    catalog: None, settings: Settings
) -> None:
    async with assistant_app(settings, provider=RecordingMock()) as (_, client, _provider):
        await client.get(f"{API}/auth/csrf")
        shown = (await ask(client, "Recommend a monitor")).json()
        text = "Compare these: Strider 7 and Strider 7 Pro"
        reply = (await ask(client, text, shown["conversation_id"])).json()
    assert _names(reply) == [STRIDER, STRIDER_PRO]


async def test_a_line_keeps_the_other_requirements(catalog: None, settings: Settings) -> None:
    async with assistant_app(settings, provider=RecordingMock()) as (_, client, _provider):
        await client.get(f"{API}/auth/csrf")
        sharp = (await ask(client, "a 4K Pane")).json()
        cheaper = (await ask(client, "Show cheaper options", sharp["conversation_id"])).json()
    assert set(_names(sharp)) == {"Arcwave Pane 32 Monitor", "Arcwave Pane 43 Monitor"}
    assert "I applied: Pane; resolution." in sharp["message"]
    assert {p["category_slug"] for p in cheaper["products"]} <= {"monitors"}
    assert not {p["slug"] for p in cheaper["products"]} & {p["slug"] for p in sharp["products"]}


@pytest.mark.parametrize(
    "text", ["a phone, not a Strider", "a phone other than the Strider 7", "I don't want a Strider"]
)
async def test_a_ruled_out_line_never_comes_back(
    catalog: None, settings: Settings, text: str
) -> None:
    (reply,) = await _replies(settings, text)
    assert not {STRIDER} & set(_names(reply))
    if "7" not in text:
        assert STRIDER_PRO not in _names(reply)


@pytest.mark.parametrize("text", ["Does it need a charger?", "How much storage do I need on it?"])
async def test_a_question_about_it_stays_about_the_product(
    catalog: None, settings: Settings, text: str
) -> None:
    async with assistant_app(settings, provider=RecordingMock()) as (_, client, _provider):
        await client.get(f"{API}/auth/csrf")
        one = (await ask(client, "Tell me about the Strider 7")).json()
        other = (await ask(client, text, one["conversation_id"])).json()
    assert _names(other) == [STRIDER]


async def test_shown_products_can_be_pointed_at(catalog: None, settings: Settings) -> None:
    async with assistant_app(settings, provider=RecordingMock()) as (_, client, _provider):
        await client.get(f"{API}/auth/csrf")
        shown = (await ask(client, "Recommend a monitor")).json()
        conversation = shown["conversation_id"]
        compared = (await ask(client, "Compare these with the Strider 7", conversation)).json()
        shown = (await ask(client, "Recommend a monitor", conversation)).json()
        second = (await ask(client, "Is the second waterproof?", conversation)).json()
    assert STRIDER in _names(compared)
    assert len(_names(compared)) >= 2
    assert _names(second) == [_names(shown)[1]]


@pytest.mark.parametrize(
    "text", ["a monitor for my Strider", "Which monitor works with a Strider?"]
)
async def test_an_accessory_for_a_line_searches_the_accessory(
    catalog: None, settings: Settings, text: str
) -> None:
    (reply,) = await _replies(settings, text)
    assert {p["category_slug"] for p in reply["products"]} == {"monitors"}
