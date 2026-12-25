"""Audit service and search API (SHOP-041; AC-020, FR-ADM-010, FR-ADM-011)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import reset_request_id, set_request_id
from app.core.settings import Settings
from app.database.urls import application_url
from app.platform import audit
from tests.integration.admin_support import ADMIN, count, signed_in

pytestmark = pytest.mark.anyio
SECRET = "hunter2-very-secret"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


def insert_event(
    engine: Engine,
    *,
    actor_id: int | None,
    action: str,
    target_type: str = "product",
    target_id: str = "1",
    occurred_at: datetime | None = None,
) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO audit_events (actor_id, actor_label, action, target_type, target_id,"
                " changes, occurred_at) VALUES (:a, :l, :act, :tt, :ti, '{}'::jsonb,"
                " COALESCE(:at, now()))"
            ),
            {
                "a": actor_id,
                "l": f"user:{actor_id}" if actor_id else "system:cli",
                "act": action,
                "tt": target_type,
                "ti": target_id,
                "at": occurred_at,
            },
        )


async def test_record_joins_the_callers_transaction(
    session: AsyncSession, clean_tables: Engine
) -> None:
    token = set_request_id("corr-123")
    try:
        event = await audit.record(
            session,
            audit.AuditActor.system("cli"),
            "product.update",
            "product",
            7,
            {"price_cents": {"before": 100, "after": 120}},
        )
    finally:
        reset_request_id(token)
    assert event.actor_label == "system:cli"
    assert event.actor_id is None
    assert event.correlation_id == "corr-123"
    assert event.occurred_at.tzinfo is not None
    assert count(clean_tables, "SELECT count(*) FROM audit_events") == 0  # not committed yet
    await session.rollback()
    assert count(clean_tables, "SELECT count(*) FROM audit_events") == 0  # rolled back with it
    await audit.record(session, audit.AuditActor.system("cli"), "x.y", "x", "1")
    await session.commit()
    assert count(clean_tables, "SELECT count(*) FROM audit_events") == 1


async def test_secrets_are_never_stored(session: AsyncSession, clean_tables: Engine) -> None:
    await audit.record(
        session,
        audit.AuditActor.system("cli"),
        "user.update",
        "user",
        1,
        {
            "password": {"before": SECRET, "after": SECRET},
            "password_hash": {"before": SECRET, "after": SECRET},
            "profile": {"before": {"session_token": SECRET}, "after": {"name": "Ada"}},
            "display_name": {"before": "a", "after": "b"},
        },
    )
    await session.commit()
    with clean_tables.connect() as conn:
        stored = conn.execute(text("SELECT changes::text FROM audit_events")).scalar_one()
    assert SECRET not in stored
    assert '"display_name"' in stored
    assert '"password"' in stored  # the fact that it changed is kept


async def test_history_cannot_be_updated_or_deleted(
    session: AsyncSession, clean_tables: Engine, database_settings: Settings
) -> None:
    await audit.record(session, audit.AuditActor.system("cli"), "x.y", "x", "1")
    await session.commit()
    app_engine = create_engine(application_url(database_settings))
    try:
        for statement in (
            "UPDATE audit_events SET action = 'tampered'",
            "DELETE FROM audit_events",
            "TRUNCATE audit_events",
        ):
            with app_engine.begin() as conn, pytest.raises(ProgrammingError) as error:
                conn.execute(text(statement))
            assert error.value.orig is not None
            assert error.value.orig.sqlstate == "42501", statement  # insufficient_privilege
    finally:
        app_engine.dispose()
    # The triggers also stop the table owner (the migration role), TRUNCATE included.
    for statement in (
        "UPDATE audit_events SET action = 'tampered'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
        "TRUNCATE users CASCADE",
    ):
        with clean_tables.begin() as conn, pytest.raises(DBAPIError) as error:
            conn.execute(text(statement))
        assert error.value.orig is not None
        assert "append-only" in str(error.value.orig)
    assert count(clean_tables, "SELECT count(*) FROM audit_events WHERE action = 'x.y'") == 1


async def test_the_application_role_can_still_append_and_read(
    session: AsyncSession,
) -> None:
    await audit.record(session, audit.AuditActor.system("cli"), "x.y", "x", "1")
    await session.commit()
    events, total = await audit.search(session, audit.AuditFilters(), limit=10, offset=0)
    assert total == 1
    assert events[0].action == "x.y"


async def test_search_filters_pagination_and_actor_names(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        day = [datetime(2026, 12, d, 12, tzinfo=UTC) for d in (1, 2, 3)]
        for index, when in enumerate(day):
            insert_event(
                clean_tables,
                actor_id=admin_id,
                action="product.update",
                target_id=str(index),
                occurred_at=when,
            )
        insert_event(clean_tables, actor_id=None, action="user.create_admin", target_type="user")
        url = f"{ADMIN}/audit"

        everything = (await admin.get(url)).json()
        assert everything["pagination"]["total_items"] == 4
        assert everything["items"][0]["actor"] is None  # newest first: the system entry
        assert everything["items"][0]["actor_label"] == "system:cli"
        mine = (await admin.get(url, params={"actor_id": admin_id})).json()
        assert [i["target_id"] for i in mine["items"]] == ["2", "1", "0"]
        assert mine["items"][0]["actor"] == {
            "id": admin_id,
            "email": "root@example.com",
            "display_name": "Ada",
        }
        by_action = await admin.get(url, params={"action": "user.create_admin"})
        assert by_action.json()["pagination"]["total_items"] == 1
        by_target = await admin.get(url, params={"target_type": "product", "target_id": "1"})
        assert [i["target_id"] for i in by_target.json()["items"]] == ["1"]
        window = await admin.get(
            url, params={"from": "2026-12-02T00:00:00Z", "to": "2026-12-03T00:00:00Z"}
        )
        assert [i["target_id"] for i in window.json()["items"]] == ["1"]
        naive = await admin.get(url, params={"from": "2026-12-02T00:00:00"})  # naive = UTC
        assert naive.json()["pagination"]["total_items"] == 3  # Dec 2, Dec 3 and the system entry

        first = (await admin.get(url, params={"page_size": 3})).json()
        second = (await admin.get(url, params={"page_size": 3, "page": 2})).json()
        assert first["pagination"] == {
            "page": 1,
            "page_size": 3,
            "total_items": 4,
            "total_pages": 2,
        }
        ids = [i["id"] for i in first["items"]] + [i["id"] for i in second["items"]]
        assert len(set(ids)) == 4  # no overlap between pages


async def test_search_validates_its_filters(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        url = f"{ADMIN}/audit"
        bad: list[dict[str, Any]] = [
            {"page_size": 101},
            {"page_size": 0},
            {"page": 0},
            {"actor_id": "abc"},
            {"actor_id": 0},
            {"action": "Robert'); DROP TABLE audit_events;--"},
            {"target_type": "x" * 101},
            {"from": "yesterday"},
        ]
        for params in bad:
            assert (await admin.get(url, params=params)).status_code == 422, params
        reversed_range = await admin.get(
            url, params={"from": "2026-12-03T00:00:00Z", "to": "2026-12-01T00:00:00Z"}
        )
        assert reversed_range.status_code == 422
        assert reversed_range.json()["code"] == "invalid_time_range"


async def test_there_is_no_way_to_change_the_audit_log_through_the_api(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        insert_event(clean_tables, actor_id=admin_id, action="product.update")
        for method in ("PUT", "PATCH", "DELETE", "POST"):
            for url in (f"{ADMIN}/audit", f"{ADMIN}/audit/1"):
                response = await admin.request(method, url, json={})
                assert response.status_code in (404, 405), (method, url)
        assert count(clean_tables, "SELECT count(*) FROM audit_events") == 1
