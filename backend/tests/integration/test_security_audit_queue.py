"""The request only queues; one writer task writes later, within bounds (FR-PLAT-011)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from sqlalchemy import Engine

from app.api import security_audit
from app.core.settings import Settings
from app.platform import audit
from tests.integration.admin_support import ADMIN, grant_sql, signed_in
from tests.integration.auth_support import register, running_app, sign_in
from tests.integration.security_audit_support import (
    clear_audit_budgets,
    flush_audit,
    security_rows,
)

pytestmark = pytest.mark.anyio
STAFF = "root@example.com"
ADA = "ada@example.com"
DENIED = f"{ADMIN}/customers"
WRONG = "wrong password entirely"


@pytest.fixture(autouse=True)
async def _stores(live_redis: None, database_settings: Settings) -> None:
    await clear_audit_budgets(database_settings)


async def test_every_kind_of_account_queues_the_same_and_nothing_is_done_in_the_request(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def forbidden(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("the request must not do audit work")

    async with running_app(database_settings) as (app, client):
        await register(client, STAFF)
        await register(client, ADA)
        staff_id = grant_sql(clean_tables, STAFF)
        with monkeypatch.context() as patch:
            patch.setattr(security_audit, "write_entry", forbidden)
            for queued, email in enumerate((STAFF, ADA, "ghost@example.com"), start=1):
                assert (await sign_in(client, email, WRONG)).status_code == 401
                assert len(app.state.security_audit) == queued
        assert security_rows(clean_tables) == []
        await flush_audit(app)
        assert len(app.state.security_audit) == 0
    targets = [row["target_id"] for row in security_rows(clean_tables)]
    assert [targets[0], targets[2]] == [str(staff_id), "unknown"]
    assert len(targets) == 3


@pytest.mark.parametrize("limit", ["QUEUE_LIMIT", "NETWORK_SHARE"])
async def test_a_full_queue_drops_and_logs_without_changing_the_answer(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    limit: str,
) -> None:
    monkeypatch.setattr(security_audit, limit, 2)
    async with signed_in(database_settings, clean_tables, ADA, role=None) as (app, client, _):
        statuses = [(await client.get(DENIED)).status_code for _ in range(4)]
        assert statuses == [403] * 4
        assert len(app.state.security_audit) == 2
    assert "queue full" in caplog.text
    assert len(security_rows(clean_tables)) == 2


async def test_the_writer_task_writes_without_a_flush(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    written = asyncio.Event()
    real = audit.record

    async def recording(*args: Any, **kwargs: Any) -> Any:
        result = await real(*args, **kwargs)
        written.set()
        return result

    monkeypatch.setattr(audit, "record", recording)
    monkeypatch.setattr(security_audit, "INTERVAL_SECONDS", (0.01, 0.02))
    async with (
        signed_in(database_settings, clean_tables, ADA, role=None) as (app, client, _),
        app.router.lifespan_context(app),
    ):
        assert (await client.get(DENIED)).status_code == 403
        await asyncio.wait_for(written.wait(), timeout=5)


async def test_shutdown_writes_what_is_still_queued(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(security_audit, "INTERVAL_SECONDS", (3600, 3600))
    async with signed_in(database_settings, clean_tables, ADA, role=None) as (app, client, _):
        async with app.router.lifespan_context(app):
            assert (await client.get(DENIED)).status_code == 403
            assert security_rows(clean_tables) == []
        assert [row["action"] for row in security_rows(clean_tables)] == ["access.denied"]


async def test_shutdown_gives_up_after_its_time_limit(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def hangs(*_args: Any, **_kwargs: Any) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(audit, "record", hangs)
    monkeypatch.setattr(security_audit, "INTERVAL_SECONDS", (3600, 3600))
    monkeypatch.setattr(security_audit, "DRAIN_LIMIT_SECONDS", 0.2)
    async with (
        signed_in(database_settings, clean_tables, ADA, role=None) as (app, client, _),
        app.router.lifespan_context(app),
    ):
        for _attempt in range(2):
            await client.get(DENIED)
    assert "not written at shutdown: 1" in caplog.text  # one was in flight, one still queued
    assert security_rows(clean_tables) == []


async def test_an_entry_dropped_by_a_full_queue_still_has_its_log_line(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(security_audit, "QUEUE_LIMIT", 0)  # every lane is full
    strict = database_settings.model_copy(update={"rate_limit_signin_per_minute": 2})
    async with running_app(strict) as (app, client):
        await register(client, STAFF)
        grant_sql(clean_tables, STAFF)
        statuses = [(await sign_in(client, STAFF, WRONG)).status_code for _ in range(3)]
        assert statuses == [401, 401, 429]
        assert len(app.state.security_audit) == 0
    messages = (r.getMessage() for r in caplog.records if r.name == "app.security")
    logged = [message for message in messages if message.startswith("sign_in_")]
    assert logged == ["sign_in_failed", "sign_in_failed", "sign_in_locked"]
    assert security_rows(clean_tables) == []
