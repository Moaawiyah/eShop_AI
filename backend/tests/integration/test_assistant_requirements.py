"""Requirements such as 5G, screen size, refresh rate and weight are applied, or the reply says
it could not apply them (never a claimed full match)."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.integrations.llm.mock import ScriptedMockLlm
from tests.integration.assistant_catalog import build_assistant_catalog
from tests.integration.assistant_devices import build_devices
from tests.integration.assistant_support import ask, assistant_app

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions, conversations and rate limits need Redis."""


@pytest.fixture
async def catalog(session: AsyncSession) -> None:
    await build_assistant_catalog(session)
    await build_devices(session)


def slugs(body: dict) -> set[str]:  # type: ignore[type-arg]
    return {p["slug"] for p in body["products"]}


async def test_a_5g_requirement_shows_only_5g_phones(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        body = (await ask(client, "I want a 5G smartphone under $800")).json()
    assert body["mode"] == "assistant"
    assert slugs(body) == {"nova-five", "nova-edge"}  # nova-four has no 5G
    assert body["notice"] is None
    assert "match your request" in body["message"]  # a full match, so the claim is honest


async def test_screen_size_and_refresh_rate_are_both_mandatory(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        body = (await ask(client, "a 27 inch monitor with 144 Hz")).json()
        none = (await ask(client, "a 32 inch monitor with 144 Hz")).json()
    assert slugs(body) == {"vexel-view-27"}
    assert none["mode"] == "no_match"


async def test_a_weight_limit_in_kilos_or_pounds(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        kilos = (await ask(client, "a laptop under 1.5 kg")).json()
        pounds = (await ask(client, "a laptop under 3 lb")).json()  # about 1.36 kg
    assert slugs(kilos) == {"vexel-air", "lumora-aero"}
    assert slugs(pounds) == {"vexel-air"}


async def test_a_requirement_the_category_cannot_express_is_reported_not_claimed(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        body = (await ask(client, "a 5G laptop under $1,500")).json()
    assert body["mode"] == "assistant"
    assert body["products"]  # still useful, but honest about what was not applied
    assert body["notice"] == "I could not apply these requirements: 5G."
    assert "match your request" not in body["message"]
    assert "could apply" in body["message"]


async def test_a_dropped_model_filter_is_reported_with_a_fixed_notice(
    database_settings: Settings, catalog: None
) -> None:
    script = ScriptedMockLlm(
        [
            {
                "kind": "recommend",
                "category": "smartphones",
                "attributes": [{"key": "has_5g", "values": ["true"]}],
            },
            {"explanation": "Some good picks for you."},
        ]
    )
    async with assistant_app(database_settings, provider=script) as (_, client, _llm):
        body = (await ask(client, "a phone under $800 please")).json()
    assert slugs(body) == {"nova-five", "nova-four", "nova-edge"}  # the shopper never said 5G
    assert body["notice"] == "I could not apply these requirements: has_5g."  # the catalog's name
    assert "Ignore" not in str(body)


async def test_follow_ups_keep_the_applied_requirements(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        first = (await ask(client, "a 5G smartphone")).json()
        cheaper = (await ask(client, "cheaper please", first["conversation_id"])).json()
    assert slugs(first) == {"nova-five", "nova-edge"}
    assert slugs(cheaper) <= {"nova-five"}  # still 5G, and cheaper than 70000


async def test_spec_checks_stay_within_the_tool_call_cap(
    database_settings: Settings, catalog: None
) -> None:
    from tests.integration.assistant_support import observe

    async with assistant_app(database_settings) as (app, client, _llm):
        metas = observe(app)
        body = (await ask(client, "a laptop under 1.5 kg")).json()
    assert body["mode"] == "assistant"
    assert metas[-1].tool_calls <= 5  # categories, search, and at most three spec reads
    assert metas[-1].tool_calls >= 3  # the weight limit was checked on specs, not guessed


async def test_a_single_candidate_is_checked_through_its_product_page(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        within = (
            await ask(client, "a laptop under 2 kg and under $650")
        ).json()  # one candidate: 1.9 kg
        over = (await ask(client, "a laptop under 1.5 kg and under $650")).json()
    assert slugs(within) == {"nova-slate"}
    assert over["mode"] == "no_match"


async def test_an_unknown_product_has_no_specs(database_settings: Settings, catalog: None) -> None:
    from app.integrations.mcp import Caller, TurnCounter
    from app.modules.ai.bootstrap import build_tool_registry
    from app.modules.ai.gateway import ToolGateway

    async with assistant_app(database_settings) as (app, _client, _llm):
        db = app.state.database
        async with db.session() as session:
            gateway = ToolGateway(build_tool_registry(session), Caller.anonymous(), TurnCounter(5))
            assert await gateway.specs(["no-such-product"]) == {}
            assert await gateway.specs(["no-such-product", "nor-this-one"]) == {}
