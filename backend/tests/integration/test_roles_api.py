"""Role management API (SHOP-040): grant, revoke, list, lookup, revocation and last-admin rules."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.modules.users.roles import UserRoles
from tests.integration.admin_support import ADMIN, count, grant_sql, signed_in, user_id_of
from tests.integration.auth_support import GOOD_PASSWORD, register, running_app, sign_in
from tests.integration.security_audit_support import flush_audit, security_rows

pytestmark = pytest.mark.anyio
CUSTOMER = "ada@example.com"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


def role_url(user_id: int, role: str = "administrator") -> str:
    return f"{ADMIN}/users/{user_id}/roles/{role}"


def audit_rows(engine: Engine, action: str) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT actor_id, actor_label, target_type, target_id, changes, correlation_id "
                "FROM audit_events WHERE action = :a ORDER BY id"
            ),
            {"a": action},
        )
        return [dict(row._mapping) for row in rows]


async def make_customer(settings: Settings, email: str = CUSTOMER) -> None:
    async with running_app(settings) as (_, client):
        assert (await register(client, email)).status_code == 202


async def test_grant_then_revoke_writes_exactly_one_audit_entry_each(
    database_settings: Settings, clean_tables: Engine
) -> None:
    await make_customer(database_settings)
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        target = user_id_of(clean_tables, CUSTOMER)

        granted = await admin.put(role_url(target))
        assert granted.status_code == 200
        assert granted.json() == {
            "id": target,
            "email": CUSTOMER,
            "display_name": "Ada",
            "is_active": True,
            "roles": ["administrator"],
        }
        rows = audit_rows(clean_tables, "role.grant")
        assert len(rows) == 1
        assert rows[0]["actor_id"] == admin_id
        assert (rows[0]["target_type"], rows[0]["target_id"]) == ("user", str(target))
        assert rows[0]["changes"] == {"roles": {"before": [], "after": ["administrator"]}}
        assert rows[0]["correlation_id"]

        again = await admin.put(role_url(target))  # idempotent: no change, no new entry
        assert again.status_code == 200
        assert len(audit_rows(clean_tables, "role.grant")) == 1

        revoked = await admin.delete(role_url(target))
        assert revoked.status_code == 200
        assert revoked.json()["roles"] == []
        revoke_rows = audit_rows(clean_tables, "role.revoke")
        assert len(revoke_rows) == 1
        assert revoke_rows[0]["changes"] == {"roles": {"before": ["administrator"], "after": []}}
        assert (await admin.delete(role_url(target))).status_code == 200  # idempotent
        assert len(audit_rows(clean_tables, "role.revoke")) == 1


async def test_granting_revokes_the_targets_sessions_and_staff_sign_in_gets_permissions(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, CUSTOMER, role=None) as (_, ada, ada_id),
    ):
        session_url = "/api/v1/auth/session"
        assert (await ada.get(session_url)).json()["roles"] == []
        assert (await admin.put(role_url(ada_id))).status_code == 200
        assert (await ada.get(session_url)).json()["authenticated"] is False  # revoked
        assert (await sign_in(ada, CUSTOMER, GOOD_PASSWORD)).status_code == 200
        body = (await ada.get(session_url)).json()
        assert body["roles"] == ["administrator"]
        assert "roles.manage" in body["permissions"]
        assert (await ada.get(f"{ADMIN}/users")).status_code == 200


async def test_revoking_ends_the_sessions_and_access(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, "two@example.com") as (_, two, two_id),
    ):
        assert (await two.get(f"{ADMIN}/audit")).status_code == 200
        assert (await admin.delete(role_url(two_id))).status_code == 200
        assert (await two.get(f"{ADMIN}/audit")).status_code == 401  # session revoked


async def test_role_revocation_in_the_database_applies_before_sessions_are_revoked(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        assert (await admin.get(f"{ADMIN}/audit")).status_code == 200
        with clean_tables.begin() as conn:  # no session revocation at all
            conn.execute(text("DELETE FROM user_roles WHERE user_id = :u"), {"u": admin_id})
        response = await admin.get(f"{ADMIN}/audit")
        assert response.status_code == 403
        assert response.json()["code"] == "permission_denied"


async def test_disabling_the_account_applies_immediately(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        with clean_tables.begin() as conn:
            conn.execute(text("UPDATE users SET is_active = false WHERE id = :u"), {"u": admin_id})
        assert (await admin.get(f"{ADMIN}/audit")).status_code == 401
        with clean_tables.begin() as conn:
            conn.execute(text("UPDATE users SET is_active = true WHERE id = :u"), {"u": admin_id})
        # The refused session was deleted: enabling the account needs a new sign-in (SEC-02).
        assert (await admin.get(f"{ADMIN}/audit")).status_code == 401
        assert (await sign_in(admin, "root@example.com")).status_code == 200
        assert (await admin.get(f"{ADMIN}/audit")).status_code == 200


async def test_the_last_active_administrator_cannot_be_revoked(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (app, admin, admin_id):
        refused = await admin.delete(role_url(admin_id))
        assert refused.status_code == 409
        assert refused.json()["code"] == "last_administrator"
        assert count(clean_tables, "SELECT count(*) FROM user_roles") == 1
        # no write entry: only the refusal itself (FR-PLAT-011)
        await flush_audit(app)
        assert [r["action"] for r in security_rows(clean_tables)] == ["role.change_refused"]
        assert (await admin.get(f"{ADMIN}/audit")).status_code == 200  # session untouched


async def test_a_disabled_administrator_does_not_count_as_remaining(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        await make_customer(database_settings, "two@example.com")
        two = grant_sql(clean_tables, "two@example.com")
        with clean_tables.begin() as conn:
            conn.execute(text("UPDATE users SET is_active = false WHERE id = :u"), {"u": two})
        assert (await admin.delete(role_url(admin_id))).status_code == 409
        with clean_tables.begin() as conn:
            conn.execute(text("UPDATE users SET is_active = true WHERE id = :u"), {"u": two})
        assert (await admin.delete(role_url(admin_id))).status_code == 200  # two remains


async def test_two_administrators_revoking_each_other_concurrently_leave_one(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    barrier = asyncio.Barrier(2)
    original = UserRoles.lock_administrators

    async def meet_then_lock(self: UserRoles) -> None:
        await barrier.wait()  # both requests are in flight before either takes the lock
        await original(self)

    monkeypatch.setattr(UserRoles, "lock_administrators", meet_then_lock)
    async with (
        signed_in(database_settings, clean_tables) as (_, first, first_id),
        signed_in(database_settings, clean_tables, "two@example.com") as (_, second, second_id),
    ):
        results = await asyncio.gather(
            first.delete(role_url(second_id)), second.delete(role_url(first_id))
        )
    assert sorted(r.status_code for r in results) == [200, 409]
    assert count(clean_tables, "SELECT count(*) FROM user_roles WHERE role = 'administrator'") == 1
    assert len(audit_rows(clean_tables, "role.revoke")) == 1


async def test_unknown_users_and_roles_reveal_nothing_more(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        for method in ("PUT", "DELETE"):
            unknown_user = await admin.request(method, role_url(999_999))
            unknown_role = await admin.request(method, role_url(admin_id, "superuser"))
            assert unknown_user.status_code == unknown_role.status_code == 404
            assert unknown_user.json()["code"] == unknown_role.json()["code"] == "target_not_found"
            assert unknown_user.json()["detail"] == unknown_role.json()["detail"]
        bad = await admin.put(role_url(admin_id, "ADMIN;DROP"))
        assert bad.status_code == 422
        assert (await admin.put(f"{ADMIN}/users/abc/roles/administrator")).status_code == 422
        assert count(clean_tables, "SELECT count(*) FROM audit_events") == 0


async def test_listing_and_lookup(database_settings: Settings, clean_tables: Engine) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        for index in range(3):
            email = f"staff{index}@example.com"
            await make_customer(database_settings, email)
            grant_sql(clean_tables, email)
        await make_customer(database_settings)  # a customer: not listed
        page = (await admin.get(f"{ADMIN}/users", params={"page_size": 3})).json()
        assert page["pagination"] == {"page": 1, "page_size": 3, "total_items": 4, "total_pages": 2}
        assert page["items"][0]["id"] == admin_id
        assert all(item["roles"] == ["administrator"] for item in page["items"])
        second = (await admin.get(f"{ADMIN}/users", params={"page_size": 3, "page": 2})).json()
        assert len(second["items"]) == 1
        for bad in ({"page_size": 101}, {"page": 0}):
            assert (await admin.get(f"{ADMIN}/users", params=bad)).status_code == 422

        found = await admin.get(f"{ADMIN}/users/by-email", params={"email": "  ADA@Example.com "})
        assert found.status_code == 200
        assert found.json()["email"] == CUSTOMER
        assert found.json()["roles"] == []
        for email in ("nobody@example.com", "not-an-email"):
            missing = await admin.get(f"{ADMIN}/users/by-email", params={"email": email})
            assert missing.status_code == 404
            assert missing.json()["code"] == "target_not_found"
        assert "password" not in found.text


async def test_a_customer_cannot_grant_roles_even_to_themselves(
    database_settings: Settings, clean_tables: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    async with signed_in(database_settings, clean_tables, CUSTOMER, role=None) as (
        _,
        ada,
        ada_id,
    ):
        with caplog.at_level(logging.WARNING, logger="app.security"):
            response = await ada.put(role_url(ada_id))
        assert response.status_code == 403
        assert (await ada.delete(role_url(ada_id))).status_code == 403
        assert (await ada.get(f"{ADMIN}/users")).status_code == 403
    assert count(clean_tables, "SELECT count(*) FROM user_roles") == 0
    assert {r["action"] for r in security_rows(clean_tables)} == {"access.denied"}  # no write
    denied = [
        r for r in caplog.records if getattr(r, "security_event", "") == "authorization_denied"
    ]
    assert denied
    assert all(getattr(r, "user_id", None) == ada_id for r in denied)
    assert "eshop_session" not in caplog.text


async def test_a_failure_after_the_audit_write_rolls_everything_back(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.platform import audit

    original = audit.record

    async def record_then_fail(*args: Any, **kwargs: Any) -> Any:
        await original(*args, **kwargs)
        raise RuntimeError("forced failure after the audit write")

    monkeypatch.setattr(audit, "record", record_then_fail)
    await make_customer(database_settings)
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        target = user_id_of(clean_tables, CUSTOMER)
        response = await admin.put(role_url(target))
        assert response.status_code == 500
    assert count(clean_tables, "SELECT count(*) FROM audit_events") == 0
    assert count(clean_tables, "SELECT count(*) FROM user_roles WHERE user_id = :u", u=target) == 0
