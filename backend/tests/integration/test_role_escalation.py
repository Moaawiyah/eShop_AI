"""Privilege escalation, multi-role and own-audit-only rules (SHOP-049)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine

from app.core.permissions import Role
from app.core.settings import Settings
from tests.integration.admin_support import ADMIN, count, signed_in
from tests.integration.auth_support import GOOD_PASSWORD, sign_in
from tests.integration.test_audit_api import insert_event
from tests.integration.test_roles_api import audit_rows, role_url

pytestmark = pytest.mark.anyio
OTHERS = [r for r in Role if r is not Role.ADMINISTRATOR]
SESSION = "/api/v1/auth/session"
STAFF = "staff@example.com"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


@pytest.mark.parametrize("role", OTHERS, ids=lambda r: r.value)
async def test_a_non_admin_role_cannot_escalate_or_disable_staff(
    role: Role, database_settings: Settings, clean_tables: Engine
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, _admin, admin_id),
        signed_in(database_settings, clean_tables, STAFF, role=role.value) as (_, staff, staff_id),
    ):
        for target in (staff_id, admin_id):
            for name in Role:
                assert (await staff.put(role_url(target, name.value))).status_code == 403
                assert (await staff.delete(role_url(target, name.value))).status_code == 403
            assert (await staff.post(f"{ADMIN}/customers/{target}/disable")).status_code == 403
            assert (await staff.post(f"{ADMIN}/customers/{target}/enable")).status_code == 403
        for url in (f"{ADMIN}/users", f"{ADMIN}/users/by-email?email=root@example.com"):
            assert (await staff.get(url)).status_code == 403
    assert count(clean_tables, "SELECT count(*) FROM user_roles") == 2  # unchanged
    assert audit_rows(clean_tables, "role.grant") == []
    assert count(clean_tables, "SELECT count(*) FROM users WHERE is_active") == 2


async def test_multiple_roles_union_and_every_change_is_audited_and_revokes_sessions(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, STAFF, role=None) as (_, staff, staff_id),
    ):
        for role in ("catalog_manager", "order_manager", "devops_operator"):
            assert (await admin.put(role_url(staff_id, role))).status_code == 200
            assert (await staff.get(SESSION)).json()["authenticated"] is False  # revoked
            assert (await sign_in(staff, STAFF, GOOD_PASSWORD)).status_code == 200
        body = (await staff.get(SESSION)).json()
        assert body["roles"] == ["catalog_manager", "devops_operator", "order_manager"]
        granted = set(body["permissions"])
        assert {"catalog.write", "orders.write", "ops.ai", "customers.read"} <= granted
        assert not {"roles.manage", "customers.write", "audit.read"} & granted
        assert (await admin.delete(role_url(staff_id, "catalog_manager"))).status_code == 200
        assert (await staff.get(SESSION)).json()["authenticated"] is False
        assert len(audit_rows(clean_tables, "role.grant")) == 3
        assert len(audit_rows(clean_tables, "role.revoke")) == 1


async def test_the_last_administrator_stays_protected_with_other_roles_around(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        assert (await admin.put(role_url(admin_id, "order_manager"))).status_code == 200
        assert (await sign_in(admin, "root@example.com", GOOD_PASSWORD)).status_code == 200
        assert (await admin.delete(role_url(admin_id))).status_code == 409


@pytest.mark.parametrize("role", ["catalog_manager", "order_manager"])
async def test_own_audit_holders_only_ever_see_their_own_entries(
    role: str, database_settings: Settings, clean_tables: Engine
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, admin_id),
        signed_in(database_settings, clean_tables, STAFF, role=role) as (_, staff, staff_id),
    ):
        insert_event(clean_tables, actor_id=admin_id, action="product.update", target_id="1")
        insert_event(clean_tables, actor_id=staff_id, action="product.update", target_id="2")
        insert_event(clean_tables, actor_id=None, action="user.create_admin", target_type="user")
        url = f"{ADMIN}/audit"
        mine = (await staff.get(url)).json()
        assert [i["target_id"] for i in mine["items"]] == ["2"]
        assert mine["pagination"]["total_items"] == 1
        for params in (
            {"actor_id": admin_id},  # an actor filter naming someone else is ignored
            {"actor_id": admin_id, "action": "product.update"},
            {"action": "user.create_admin"},
            {"target_id": "1"},
        ):
            body = (await staff.get(url, params=params)).json()
            assert all(i["actor_label"] == f"user:{staff_id}" for i in body["items"]), params
        assert len((await admin.get(url)).json()["items"]) == 3  # the administrator sees all
        by_actor = (await admin.get(url, params={"actor_id": staff_id})).json()
        assert [i["target_id"] for i in by_actor["items"]] == ["2"]
