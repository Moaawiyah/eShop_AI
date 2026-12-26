"""Staff accounts are not customers for callers without `roles.manage` (m4-03, secapp-06)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine

from app.core import permissions
from app.core.permissions import Permission, Role
from app.core.settings import Settings
from tests.integration.admin_support import ADMIN, count, grant_sql, signed_in
from tests.integration.security_audit_support import clear_audit_budgets, security_rows

pytestmark = pytest.mark.anyio
CUSTOMERS = f"{ADMIN}/customers"
MANAGER = "manager@example.com"


@pytest.fixture(autouse=True)
async def _stores(live_redis: None, database_settings: Settings) -> None:
    """Sessions need Redis next to PostgreSQL; security entries need an unused budget."""
    await clear_audit_budgets(database_settings)


def answer(body: dict[str, object]) -> dict[str, object]:
    return {k: v for k, v in body.items() if k not in ("correlation_id", "instance")}


async def test_an_order_manager_cannot_read_a_staff_account(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, admin_id),
        signed_in(database_settings, clean_tables, MANAGER, role="order_manager") as (
            _,
            manager,
            manager_id,
        ),
    ):
        unknown = await manager.get(f"{CUSTOMERS}/999999")
        assert unknown.status_code == 404
        for staff_id in (admin_id, manager_id):
            refused = await manager.get(f"{CUSTOMERS}/{staff_id}")
            assert refused.status_code == 404
            assert answer(refused.json()) == answer(unknown.json())
        allowed = await admin.get(f"{CUSTOMERS}/{manager_id}")
        assert (allowed.status_code, allowed.json()["is_staff"]) == (200, True)
    refusals = security_rows(clean_tables, "customer.access_refused")
    assert [row["target_id"] for row in refusals] == [str(admin_id), str(manager_id)]


@pytest.mark.parametrize("action", ["disable", "enable"])
async def test_writes_on_a_staff_account_are_unknown_without_roles_manage(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, MANAGER, role=None) as (_, _, staff_id),
    ):
        grant_sql(clean_tables, MANAGER, "order_manager")
        reduced = frozenset(Permission) - {Permission.ROLES_MANAGE}
        monkeypatch.setitem(permissions.ROLE_PERMISSIONS, Role.ADMINISTRATOR, reduced)
        unknown = await admin.post(f"{CUSTOMERS}/999999/{action}")
        refused = await admin.post(f"{CUSTOMERS}/{staff_id}/{action}")
        assert (refused.status_code, unknown.status_code) == (404, 404)
        assert answer(refused.json()) == answer(unknown.json())
        assert count(clean_tables, "SELECT count(*) FROM users WHERE is_active") == 2
