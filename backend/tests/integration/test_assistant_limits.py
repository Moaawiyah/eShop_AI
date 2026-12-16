"""Every assistant limit at its default, at the boundary, and after a settings change
(NFR-AI-010..014, AC-045): enforcement follows configuration, not code."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from tests.integration.assistant_catalog import build_assistant_catalog
from tests.integration.assistant_support import (
    MESSAGES,
    ask,
    assistant_app,
    observe,
)

pytestmark = pytest.mark.anyio
FIVE_NAMES = "compare Vexel Strider, Lumora Pro, Vexel Air, Lumora Aero and Nova Slate"
FOUR_NAMES = "compare Vexel Strider, Lumora Pro, Vexel Air and Lumora Aero"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions, conversations and rate limits need Redis next to PostgreSQL."""


@pytest.fixture
async def catalog(session: AsyncSession) -> None:
    await build_assistant_catalog(session)


def text_of(length: int) -> str:
    return ("laptop " * (length // 7 + 1))[:length].strip().ljust(length, "p")


async def test_message_length_boundary_at_the_default(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        at_limit = await ask(client, text_of(2000))
        over = await ask(client, text_of(2001))
        way_over = await ask(client, "x" * 20_001)
    assert at_limit.status_code == 200
    assert over.status_code == 422
    assert over.json()["code"] == "message_too_long"
    assert "2000" in over.json()["detail"]
    assert way_over.status_code == 422


async def test_an_empty_or_blank_message_is_rejected(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (_, client, _llm):
        for message in ("", "   \n\t "):
            assert (await ask(client, message)).status_code == 422
        assert (await client.post(MESSAGES, json={})).status_code == 422
        assert (await client.post(MESSAGES, json={"message": "hi", "extra": 1})).status_code == 422


async def test_changing_the_message_limit_changes_enforcement(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings, ai_max_message_chars=100) as (_, client, _llm):
        assert (await ask(client, text_of(100))).status_code == 200
        assert (await ask(client, text_of(101))).status_code == 422
    async with assistant_app(database_settings, ai_max_message_chars=3000) as (_, client, _llm):
        assert (await ask(client, text_of(2500))).status_code == 200


async def test_five_tool_calls_pass_and_a_sixth_does_not(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (app, client, _llm):
        metas = observe(app)
        body = (await ask(client, FIVE_NAMES)).json()
        assert body["mode"] == "assistant"  # four searches and the comparison: five calls
        assert metas[-1].tool_calls == 5
        recommend = (await ask(client, "a laptop under $1,500")).json()
        assert recommend["mode"] == "assistant"
        assert metas[-1].tool_calls == 2  # categories and one search


async def test_changing_the_tool_call_cap_changes_enforcement(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings, ai_max_tool_calls_per_turn=4) as (app, client, _):
        metas = observe(app)
        body = (await ask(client, FOUR_NAMES)).json()  # needs five calls
        assert body["mode"] == "keyword_fallback"
        assert body["fallback_reason"] == "budget_exhausted"
        assert metas[-1].tool_calls <= 4
    async with assistant_app(database_settings, ai_max_tool_calls_per_turn=1) as (_, client, _llm):
        body = (await ask(client, "a laptop under $1,500")).json()  # needs two
        assert body["fallback_reason"] == "budget_exhausted"


async def test_the_output_token_cap_and_timeout_reach_the_provider(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(
        database_settings, ai_max_output_tokens=321, ai_request_timeout_seconds=7
    ) as (_, client, llm):
        await ask(client, "a laptop under $1,500")
    assert {r.max_output_tokens for r in llm.requests} == {321}  # type: ignore[attr-defined]
    assert {r.timeout for r in llm.requests} == {7.0}  # type: ignore[attr-defined]


async def test_the_default_output_cap_is_800(database_settings: Settings, catalog: None) -> None:
    async with assistant_app(database_settings) as (_, client, llm):
        await ask(client, "a laptop under $1,500")
    assert {r.max_output_tokens for r in llm.requests} == {800}  # type: ignore[attr-defined]


async def test_the_rate_limit_is_thirty_per_session_per_hour(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings, rate_limit_assistant_per_session_per_hour=30) as (
        _,
        client,
        _llm,
    ):
        for _ in range(30):
            assert (await ask(client, "tell me a joke")).status_code == 200
        blocked = await ask(client, "tell me a joke")
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "rate_limited"
    assert 1 <= int(blocked.headers["retry-after"]) <= 3600


async def test_the_rate_limit_is_per_session_and_follows_the_setting(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings, rate_limit_assistant_per_session_per_hour=2) as (
        app,
        client,
        _llm,
    ):
        statuses = [(await ask(client, "tell me a joke")).status_code for _ in range(3)]
        from tests.integration.assistant_support import second_client

        async with second_client(app) as other:
            other_status = (await ask(other, "tell me a joke")).status_code
    assert statuses == [200, 200, 429]
    assert other_status == 200  # another session has its own allowance


async def test_history_is_truncated_to_ten_turns(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (_, client, llm):
        cid = None
        for number in range(1, 13):
            cid = (await ask(client, f"a laptop under ${number}00", cid)).json()["conversation_id"]
        sizes = [len(r.messages) for r in llm.requests if r.schema.__name__ == "Intent"]  # type: ignore[attr-defined]
    assert sizes[:3] == [1, 3, 5]  # history grows by one exchange per turn
    assert sizes[-1] == 21  # ten stored exchanges plus the new message
    assert sizes[-2] == 21


async def test_changing_the_history_setting_changes_the_prompt(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings, ai_history_turns=2) as (_, client, llm):
        cid = None
        for number in range(1, 6):
            cid = (await ask(client, f"a laptop under ${number}00", cid)).json()["conversation_id"]
        sizes = [len(r.messages) for r in llm.requests if r.schema.__name__ == "Intent"]  # type: ignore[attr-defined]
    assert sizes == [1, 3, 5, 5, 5]
