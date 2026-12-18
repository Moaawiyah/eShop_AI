"""Redis down: bounded keyword fallback per process (SHOP-082). The limits fail open, so the
assistant answers every message with a catalog search; concurrency and throughput are capped
and the excess gets a fast 503 `assistant_busy` instead of queueing on PostgreSQL."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx2 as httpx
import pytest
from redis.commands.core import AsyncScript
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.modules.ai.gateway import ToolGateway
from tests.integration.assistant_catalog import build_assistant_catalog
from tests.integration.assistant_stream_support import parse_sse, stream, stream_app
from tests.integration.assistant_support import ask, assistant_app

pytestmark = pytest.mark.anyio
HOLD = 0.3  # seconds each (patched) catalog search takes


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis; the assistant limiter is switched off per test."""


@pytest.fixture
async def catalog(session: AsyncSession) -> None:
    await build_assistant_catalog(session)


async def down(*_args: object, **_kwargs: object) -> None:
    raise RedisConnectionError("down")


class SearchProbe:
    """Counts concurrent catalog searches of the keyword fallback and holds each for `HOLD`."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.running = self.peak = self.total = 0
        original = ToolGateway.search
        probe = self

        async def slow(gateway: ToolGateway, **kwargs: Any) -> Any:
            probe.running += 1
            probe.total += 1
            probe.peak = max(probe.peak, probe.running)
            try:
                await asyncio.sleep(HOLD)
                return await original(gateway, **kwargs)
            finally:
                probe.running -= 1

        monkeypatch.setattr(ToolGateway, "search", slow)


async def timed(client: httpx.AsyncClient, message: str) -> tuple[httpx.Response, float, float]:
    started = time.monotonic()
    response = await ask(client, message)
    return response, started, time.monotonic()


async def test_concurrent_degraded_requests_run_at_most_k_database_searches(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    probe = SearchProbe(monkeypatch)
    async with assistant_app(
        database_settings,
        ai_degraded_max_concurrency=3,
        ai_degraded_burst=1000,
        ai_degraded_per_ip_per_minute=1000,
    ) as (app, client, llm):
        await client.get("/api/v1/auth/csrf")  # the session exists before Redis "fails"
        monkeypatch.setattr(app.state.rate_limiter, "hit", down)
        results = await asyncio.gather(*(timed(client, "lumora laptop") for _ in range(20)))
        assert llm.requests == []  # type: ignore[attr-defined]  # the model was never reached
    ok = [r for r in results if r[0].status_code == 200]
    busy = [r for r in results if r[0].status_code == 503]
    assert (len(ok), len(busy)) == (3, 17)
    assert probe.peak == 3  # never more than K searches against PostgreSQL at once
    assert probe.total == 3  # a refused request never reached the database
    for response, _, _ in ok:
        assert response.json()["mode"] == "keyword_fallback"
        assert response.json()["fallback_reason"] == "provider_unavailable"
    for response, _, _ in busy:
        assert response.headers["Retry-After"] == "2"
        assert response.json()["code"] == "assistant_busy"
    # The excess is refused fast: every refusal returned before the first search finished.
    assert max(end for _, _, end in busy) < min(end for _, _, end in ok)


async def test_the_degraded_token_bucket_bounds_throughput(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    probe = SearchProbe(monkeypatch)
    async with assistant_app(
        database_settings,
        ai_degraded_max_concurrency=10,
        ai_degraded_rate_per_second=1,
        ai_degraded_burst=2,
    ) as (app, client, _llm):
        await client.get("/api/v1/auth/csrf")
        monkeypatch.setattr(app.state.rate_limiter, "hit", down)
        # Concurrent, so no search finishes (and no token refills) before all five have asked.
        replies = await asyncio.gather(*(ask(client, "lumora laptop") for _ in range(5)))
    codes = sorted(r.status_code for r in replies)
    assert codes == [200, 200, 503, 503, 503]  # the burst, then the sustained rate
    assert probe.total == 2


async def test_the_bounds_do_not_apply_when_redis_is_healthy(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(
        database_settings, ai_degraded_max_concurrency=1, ai_degraded_burst=1
    ) as (_app, client, _llm):
        codes = [(await ask(client, "a laptop under $1,500")).status_code for _ in range(4)]
    assert codes == [200] * 4


async def test_the_flag_off_fallback_is_not_a_degraded_mode(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(
        database_settings,
        feature_ai_assistant=False,
        ai_degraded_max_concurrency=1,
        ai_degraded_burst=1,
    ) as (_app, client, _llm):
        codes = [(await ask(client, "lumora laptop")).status_code for _ in range(3)]
    assert codes == [200, 200, 200]


async def test_streams_with_failing_slots_and_redis_are_bounded_too(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    probe = SearchProbe(monkeypatch)
    async with stream_app(
        database_settings,
        ai_degraded_max_concurrency=2,
        ai_degraded_burst=1000,
        ai_degraded_per_ip_per_minute=1000,
    ) as (app, client, _llm):
        await client.get("/api/v1/auth/csrf")
        monkeypatch.setattr(app.state.rate_limiter, "hit", down)
        monkeypatch.setattr(AsyncScript, "__call__", down)  # the slot script fails: fail open
        responses = await asyncio.gather(*(stream(client, "lumora laptop") for _ in range(8)))
    events = [parse_sse(r.text) for r in responses]
    done = [e for e in events if "done" in e.names]
    failed = [e for e in events if "error" in e.names]
    assert (len(done), len(failed)) == (2, 6)
    assert probe.peak == 2
    for event in failed:
        (error,) = event.data("error")
        assert error["code"] == "assistant_error"  # fixed text, nothing about the cause
