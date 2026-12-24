"""The turn's tool-call cap is hard across the graph and the keyword fallback (ADR-0022 decision 4),
and a Redis failure in `admit` costs at most one catalog search and no provider call."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.modules.ai.errors import AssistantDegraded
from app.modules.ai.fallback import MESSAGE_TRY_AGAIN
from app.modules.ai.turn import TurnDeps, TurnState
from tests.integration.assistant_catalog import build_assistant_catalog
from tests.integration.assistant_support import ask, assistant_app, observe
from tests.integration.conftest import RedisDown

pytestmark = pytest.mark.anyio
QUERY = "I need a laptop under $1,500"  # the graph needs two calls: categories and one search


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions, conversations and rate limits need Redis."""


@pytest.fixture
async def catalog(session: AsyncSession) -> None:
    await build_assistant_catalog(session)


async def test_a_graph_that_spent_the_cap_leaves_the_fallback_no_search(
    database_settings: Settings, catalog: None
) -> None:
    """Cap 1: the graph's category read uses it up and its search is refused."""
    async with assistant_app(database_settings, ai_max_tool_calls_per_turn=1) as (app, client, _):
        metas = observe(app)
        body = (await ask(client, QUERY)).json()
    assert body["mode"] == "keyword_fallback"
    assert body["fallback_reason"] == "budget_exhausted"
    assert body["products"] == []
    assert body["message"] == MESSAGE_TRY_AGAIN  # a fixed template, no search was made
    assert metas[-1].tool_calls == 1  # never above the cap


def graph_using(monkeypatch: pytest.MonkeyPatch, calls: int) -> None:
    """A graph that makes `calls` catalog searches, then degrades (its provider failed)."""

    async def run(deps: TurnDeps, _state: object) -> TurnState:
        for _ in range(calls):
            await deps.tools.search(query="laptop")
        raise AssistantDegraded("provider_unavailable", "unit")

    monkeypatch.setattr("app.modules.ai.service.run_turn", run)


async def test_a_graph_that_hit_the_cap_exactly_gets_no_extra_search(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    graph_using(monkeypatch, 2)
    async with assistant_app(database_settings, ai_max_tool_calls_per_turn=2) as (app, client, _):
        metas = observe(app)
        body = (await ask(client, QUERY)).json()
    assert body["mode"] == "keyword_fallback"
    assert body["fallback_reason"] == "provider_unavailable"
    assert body["message"] == MESSAGE_TRY_AGAIN
    assert body["products"] == []
    assert metas[-1].tool_calls == 2  # graph only; telemetry equals the total


async def test_the_fallback_may_use_only_the_headroom_the_graph_left(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cap 3, graph used 2: one search remains (the fallback's own limit would be three)."""
    graph_using(monkeypatch, 2)
    async with assistant_app(database_settings, ai_max_tool_calls_per_turn=3) as (app, client, _):
        metas = observe(app)
        body = (await ask(client, "a zzzz qqqq laptop")).json()  # no query would match every term
    assert body["mode"] == "keyword_fallback"
    assert body["products"] == []
    assert metas[-1].tool_calls == 3  # two from the graph plus exactly the one search left


async def test_telemetry_counts_graph_and_fallback_calls_together(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Default cap 5: graph used 2; a query with three tries stops at the total of 5."""
    graph_using(monkeypatch, 2)
    async with assistant_app(database_settings) as (app, client, _):
        metas = observe(app)
        body = (await ask(client, "zzzz mouse qqqqqq")).json()
    assert body["mode"] == "keyword_fallback"
    assert metas[-1].tool_calls == 5  # 2 + the fallback's three allowed searches


async def test_a_denied_provider_leaves_the_whole_cap_to_the_fallback(
    database_settings: Settings, catalog: None
) -> None:
    """The budget-exhausted fallback still returns cards when the graph used no tools."""
    async with assistant_app(
        database_settings, ai_tokens_per_request=100, ai_max_output_tokens=50
    ) as (app, client, llm):
        metas = observe(app)
        body = (await ask(client, "laptop")).json()
        assert llm.requests == []  # type: ignore[attr-defined]
    assert body["fallback_reason"] == "budget_exhausted"
    assert 0 < len(body["products"]) <= 6
    assert metas[-1].tool_calls >= 1


async def test_a_redis_failure_in_admit_costs_one_search_and_no_provider_call(
    database_settings: Settings,
    catalog: None,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
) -> None:
    async with assistant_app(database_settings) as (app, client, llm):
        metas = observe(app)
        await client.get("/api/v1/auth/csrf")  # the session exists before Redis "fails"
        monkeypatch.setattr(app.state.rate_limiter, "hit", redis_down)
        body = (await ask(client, "a zzzz qqqq lumora laptop")).json()  # three queries possible
        assert llm.requests == []  # type: ignore[attr-defined]  # no provider call
    assert body["mode"] == "keyword_fallback"
    assert body["fallback_reason"] == "provider_unavailable"
    assert metas[-1].tool_calls == 1  # the Redis-failure mode is capped at one search
    assert metas[-1].llm_calls == 0
    assert metas[-1].error_class == "RedisError"


async def test_a_redis_failure_still_gives_cards_with_one_search(
    database_settings: Settings,
    catalog: None,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
) -> None:
    async with assistant_app(database_settings) as (app, client, _llm):
        metas = observe(app)
        await client.get("/api/v1/auth/csrf")  # the session exists before Redis "fails"
        monkeypatch.setattr(app.state.rate_limiter, "hit", redis_down)
        body = (await ask(client, "laptop")).json()
    assert 0 < len(body["products"]) <= 6
    assert metas[-1].tool_calls == 1
