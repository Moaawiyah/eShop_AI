"""Price sync API: approve, reject, run now, authorization and audit (SHOP-059, AW-04)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from tests.integration.admin_support import signed_in
from tests.integration.auth_support import API, running_app
from tests.integration.catalog_admin_support import audit_rows
from tests.integration.imports_support import scalar
from tests.integration.price_sync_support import (
    PRICES,
    approvals,
    history,
    make_products,
    price_of,
    run_sync,
)

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


async def held(database_settings: Settings) -> tuple[Database, dict[str, int]]:
    database = Database(database_settings)
    ids = await make_products(database, {"A": 10_000, "B": 20_000})
    await run_sync(database, {"A": 20_000, "B": 20_400})
    return database, ids


async def test_roles_without_permission_get_403_and_anonymous_401(
    database_settings: Settings, clean_tables: Engine
) -> None:
    for n, role in enumerate(("order_manager", "devops_operator", None)):
        async with signed_in(database_settings, clean_tables, f"x{n}@example.com", role=role) as (
            _,
            client,
            _user,
        ):
            reads = (await client.get(f"{PRICES}/runs")).status_code
            reads_approvals = (await client.get(f"{PRICES}/approvals")).status_code
            # SHOP-082: DevOps reads (imports.read), but never writes
            assert (reads, reads_approvals) == (
                (200, 200) if role == "devops_operator" else (403, 403)
            )
            assert (await client.post(f"{PRICES}/runs")).status_code == 403
            assert (await client.post(f"{PRICES}/approvals/1/approve")).status_code == 403
            assert (await client.post(f"{PRICES}/approvals/1/reject")).status_code == 403
    async with running_app(database_settings) as (_, client):
        assert (await client.get(f"{PRICES}/runs")).status_code == 401
        assert (await client.post(f"{PRICES}/runs")).status_code == 401
    assert audit_rows(clean_tables) == []


async def test_a_missing_csrf_token_is_refused(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database, _ = await held(database_settings)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        client.auto_csrf = False
        refused = await client.post(f"{PRICES}/approvals/1/approve")
        assert (refused.status_code, refused.json()["code"]) == (403, "csrf_failed")
        assert (await client.get(f"{API}/csrf")).status_code == 200
    await database.dispose()
    assert approvals(clean_tables, "pending") != []
    assert audit_rows(clean_tables) == []


async def test_a_catalog_manager_sees_runs_and_held_changes(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database, ids = await held(database_settings)
    async with signed_in(database_settings, clean_tables, role="catalog_manager") as (
        _,
        client,
        _user,
    ):
        runs = (await client.get(f"{PRICES}/runs")).json()
        assert runs["pending_approvals"] == 1
        assert runs["threshold_percent"] == 30
        assert runs["schedule_enabled"] is False
        assert (runs["items"][0]["held"], runs["items"][0]["applied"]) == (1, 1)
        assert runs["items"][0]["simulated"] is True
        listed = (await client.get(f"{PRICES}/approvals", params={"status": "pending"})).json()
        item = listed["items"][0]
        assert (item["product_id"], item["product_sku"], item["status"]) == (
            ids["A"],
            "A",
            "pending",
        )
        assert (item["old_cents"], item["proposed_cents"], item["change_pct"]) == (
            10_000,
            20_000,
            100.0,
        )
        assert item["simulated"] is True
        by_product = (
            await client.get(f"{PRICES}/approvals", params={"product_id": ids["B"]})
        ).json()
        assert by_product["items"] == []
        assert (
            await client.get(f"{PRICES}/approvals", params={"status": "bogus"})
        ).status_code == 422
    await database.dispose()


async def test_approve_applies_the_price_once_and_is_idempotent(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database, ids = await held(database_settings)
    async with signed_in(database_settings, clean_tables) as (_, client, user_id):
        first = await client.post(f"{PRICES}/approvals/1/approve")
        assert first.status_code == 200
        assert first.json()["status"] == "approved"
        again = await client.post(f"{PRICES}/approvals/1/approve")
        assert again.status_code == 200
        assert (await client.post(f"{PRICES}/approvals/1/reject")).status_code == 409
    await database.dispose()
    assert price_of(clean_tables, ids["A"]) == 20_000
    assert history(clean_tables, ids["A"]) == [(10_000, 20_000, "simulator", True)]
    rows = audit_rows(clean_tables, "price_change.approved")
    assert len(rows) == 1
    assert rows[0]["target_id"] == "1" or rows[0]["target_id"] == 1
    assert scalar(clean_tables, "SELECT decided_by FROM price_change_approvals") == user_id


async def test_reject_leaves_the_price_and_audits_once(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database, ids = await held(database_settings)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        assert (await client.post(f"{PRICES}/approvals/1/reject")).json()["status"] == "rejected"
        assert (await client.post(f"{PRICES}/approvals/1/reject")).status_code == 200
        assert (await client.post(f"{PRICES}/approvals/1/approve")).status_code == 409
    await database.dispose()
    assert price_of(clean_tables, ids["A"]) == 10_000
    assert len(audit_rows(clean_tables, "price_change.rejected")) == 1
    assert audit_rows(clean_tables, "price_change.approved") == []


async def test_unknown_stale_and_superseded_approvals_are_refused(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database, ids = await held(database_settings)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        assert (await client.post(f"{PRICES}/approvals/999/approve")).status_code == 404
        assert (await client.post(f"{PRICES}/approvals/999/reject")).status_code == 404
        assert (await client.post(f"{PRICES}/approvals/0/approve")).status_code == 422
        with clean_tables.begin() as conn:  # the price was edited by hand after the proposal
            conn.execute(text("UPDATE products SET price_cents = 11000 WHERE sku = 'A'"))
        stale = await client.post(f"{PRICES}/approvals/1/approve")
        assert (stale.status_code, stale.json()["code"]) == (409, "price_changed")
        with clean_tables.begin() as conn:
            conn.execute(text("UPDATE price_change_approvals SET status = 'superseded'"))
        gone = await client.post(f"{PRICES}/approvals/1/approve")
        assert (gone.status_code, gone.json()["code"]) == (409, "price_approval_not_pending")
    await database.dispose()
    assert price_of(clean_tables, ids["A"]) == 11_000
    assert audit_rows(clean_tables) == []


async def test_run_now_enqueues_once_per_window_with_one_audit_entry(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        first = await client.post(f"{PRICES}/runs")
        second = await client.post(f"{PRICES}/runs")
    assert (first.status_code, second.status_code) == (202, 202)
    assert first.json()["already_requested"] is False
    assert second.json()["already_requested"] is True
    assert first.json()["job_id"] == second.json()["job_id"]
    assert scalar(clean_tables, "SELECT count(*) FROM jobs WHERE job_type = 'price_sync'") == 1
    assert len(audit_rows(clean_tables, "price_sync.requested")) == 1
