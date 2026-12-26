"""Readiness answers in about a second while a dependency is silent (R-A2, ARCHITECTURE 12.5).

A silent server accepts connections and never answers, like a paused container. Each case runs the
real application over real sockets; "warm" means the pools already hold a connection that worked.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from httpx2 import Response
from sqlalchemy import Engine

from app.core.settings import Settings
from tests.integration.auth_support import CsrfClient, running_app
from tests.redis_fault_proxy import FaultProxy, fault_proxy

pytestmark = [pytest.mark.anyio, pytest.mark.loopback, pytest.mark.usefixtures("live_redis")]

BOUND_SECONDS = 1.2  # the limit is 0.8 s; the rest is room for a busy test machine
READY = (200, {"status": "ready"})
NOT_READY = (503, {"status": "not_ready"})


@asynccontextmanager
async def app_behind_proxies(
    settings: Settings,
) -> AsyncIterator[tuple[CsrfClient, FaultProxy, FaultProxy]]:
    async with (
        fault_proxy((settings.postgres_host, settings.postgres_port)) as postgres,
        fault_proxy((settings.redis_host, settings.redis_port)) as redis,
    ):
        proxied = settings.model_copy(
            update={
                "postgres_host": "127.0.0.1",
                "postgres_port": postgres.port,
                "redis_host": "127.0.0.1",
                "redis_port": redis.port,
            }
        )
        async with running_app(proxied) as (app, client):
            app.state.readiness.mark_ready()  # the lifespan does this; the test skips it
            yield client, postgres, redis


async def probe(client: CsrfClient) -> Response:
    started = time.monotonic()
    response: Response = await client.get("/health/ready")
    assert time.monotonic() - started < BOUND_SECONDS
    return response


@pytest.mark.parametrize("warm", [True, False], ids=["warm", "cold"])
@pytest.mark.parametrize(
    ("silent", "expected"),
    [("redis", READY), ("postgres", NOT_READY), ("both", NOT_READY)],
)
async def test_a_silent_dependency_never_delays_the_answer(
    silent: str,
    expected: tuple[int, dict[str, str]],
    warm: bool,
    database_settings: Settings,
    migrated: Engine,
) -> None:
    async with app_behind_proxies(database_settings) as (client, postgres, redis):
        if warm:
            assert (await client.get("/health/ready")).status_code == 200
        postgres.hung = silent in ("postgres", "both")
        redis.hung = silent in ("redis", "both")
        for _ in range(3):  # an orchestrator keeps asking
            response = await probe(client)
            assert (response.status_code, response.json()) == expected


async def test_many_probes_share_one_check_and_readiness_returns(
    database_settings: Settings, migrated: Engine
) -> None:
    async with app_behind_proxies(database_settings) as (client, postgres, _):
        postgres.hung = True
        answers = await asyncio.gather(*(probe(client) for _ in range(20)))
        assert {answer.status_code for answer in answers} == {503}
        assert postgres.accepted == 1  # a public endpoint must not drain the pool
        postgres.hung = False
        postgres.cut_all()
        async with asyncio.timeout(15):
            status = 503
            while status != 200:
                await asyncio.sleep(0.05)
                status = (await client.get("/health/ready")).status_code
