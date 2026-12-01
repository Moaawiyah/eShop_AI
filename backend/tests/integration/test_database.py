"""Engine, sessions and readiness against real PostgreSQL (SHOP-023)."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.core.settings import Settings
from app.database.engine import Database
from app.main import create_app


@pytest.mark.anyio
async def test_ping_succeeds_against_the_test_database(
    migrated: Engine, database_settings: Settings
) -> None:
    database = Database(database_settings)
    try:
        assert await database.ping() is True
        async with database.session() as session:
            assert (await session.execute(text("SELECT current_user"))).scalar_one() == (
                database_settings.postgres_user
            )
    finally:
        await database.dispose()


@pytest.mark.anyio
async def test_ping_fails_fast_when_unreachable(database_settings: Settings) -> None:
    unreachable = database_settings.model_copy(update={"postgres_port": 1})
    database = Database(unreachable)
    started = time.perf_counter()
    try:
        assert await database.ping() is False
    finally:
        await database.dispose()
    assert time.perf_counter() - started < 5


@pytest.mark.anyio
async def test_statement_timeout_applies(database_settings: Settings) -> None:
    database = Database(database_settings.model_copy(update={"database_statement_timeout_ms": 100}))
    try:
        async with database.session() as session:
            with pytest.raises(DBAPIError) as error:
                await session.execute(text("SELECT pg_sleep(1)"))
        assert error.value.orig is not None
        assert getattr(error.value.orig, "sqlstate", None) == "57014"  # query_canceled
    finally:
        await database.dispose()


def test_ready_endpoint_uses_the_real_database(
    migrated: Engine, database_settings: Settings
) -> None:
    with TestClient(create_app(database_settings)) as client:
        assert client.get("/health/ready").json() == {"status": "ready"}
    down = database_settings.model_copy(update={"postgres_port": 1})
    with TestClient(create_app(down)) as client:
        response = client.get("/health/ready")
    assert (response.status_code, response.json()) == (503, {"status": "not_ready"})
