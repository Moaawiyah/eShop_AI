"""Security events are searchable audit entries (FR-PLAT-011, NFR-SEC-019; m4-01)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from tests.integration.admin_support import ADMIN, grant_sql, signed_in, user_id_of
from tests.integration.auth_support import GOOD_PASSWORD, register, running_app, sign_in
from tests.integration.security_audit_support import (
    clear_audit_budgets,
    flush_audit,
    security_rows,
)

pytestmark = pytest.mark.anyio
STAFF = "root@example.com"
ADA = "ada@example.com"
WRONG = "wrong password entirely"


@pytest.fixture(autouse=True)
async def _stores(live_redis: None, database_settings: Settings) -> None:
    await clear_audit_budgets(database_settings)


def assert_private(rows: list[dict[str, object]]) -> None:
    stored = str(rows)
    for forbidden in ("@", WRONG, GOOD_PASSWORD, "10."):
        assert forbidden not in stored, forbidden


async def test_a_failed_staff_sign_in_and_a_refused_role_change_are_searchable(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (app, admin, admin_id):
        async with running_app(database_settings) as (_, attacker):
            assert (await sign_in(attacker, STAFF, WRONG)).status_code == 401
        refused = await admin.delete(f"{ADMIN}/users/{admin_id}/roles/administrator")
        assert (refused.status_code, refused.json()["code"]) == (409, "last_administrator")

        await flush_audit(app)
        found = await admin.get(f"{ADMIN}/audit", params={"target_id": str(admin_id)})
        actions = [item["action"] for item in found.json()["items"]]
        assert sorted(actions) == ["auth.sign_in_failed", "role.change_refused"]
    rows = security_rows(clean_tables)
    assert_private(rows)
    failed, refusal = rows
    assert (failed["actor_id"], failed["actor_label"]) == (None, "system:security")
    assert (failed["target_type"], failed["target_id"]) == ("user", str(admin_id))
    assert refusal["actor_id"] == admin_id
    assert refusal["changes"]["reason"] == {"after": "last_admin"}
    assert all(row["correlation_id"] for row in rows)


async def test_every_kind_of_account_answers_alike_and_fails_into_its_own_entry(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with running_app(database_settings) as (_, client):
        await register(client, STAFF)
        await register(client, ADA)
        grant_sql(clean_tables, STAFF)
        answers = []
        for email in (STAFF, ADA, "ghost@example.com"):
            response = await sign_in(client, email, WRONG)
            body = response.json()
            answers.append((response.status_code, body["code"], body["detail"]))
    assert len(set(answers)) == 1
    rows = security_rows(clean_tables)
    staff, ada = (str(user_id_of(clean_tables, email)) for email in (STAFF, ADA))
    assert [(row["action"], row["target_id"], row["changes"]) for row in rows] == [
        ("auth.sign_in_failed", target, {}) for target in (staff, ada, "unknown")
    ]
    assert_private(rows)
    assert "ghost" not in str(rows)


async def test_denied_back_office_access_is_recorded_once_per_refusal(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables, ADA, role=None) as (_, ada, ada_id):
        assert (await ada.get(f"{ADMIN}/customers")).status_code == 403
        assert (await ada.get("/api/v1/auth/mfa")).status_code == 403
    rows = security_rows(clean_tables, "access.denied")
    assert [row["actor_id"] for row in rows] == [ada_id, ada_id]
    assert rows[0]["target_id"] == f"{ADMIN}/customers"
    assert rows[0]["changes"]["permission"] == {"after": "customers.read"}
    assert_private(rows)


async def test_a_locked_staff_sign_in_is_recorded(
    database_settings: Settings, clean_tables: Engine
) -> None:
    strict = database_settings.model_copy(update={"rate_limit_signin_per_minute": 2})
    async with running_app(strict) as (_, client):
        await register(client, STAFF)
        staff_id = grant_sql(clean_tables, STAFF)
        statuses = [(await sign_in(client, STAFF, WRONG)).status_code for _ in range(3)]
        assert statuses == [401, 401, 429]
    rows = security_rows(clean_tables, "auth.sign_in_locked")
    assert [row["target_id"] for row in rows] == [str(staff_id)]
    assert_private(rows)


async def test_a_flood_is_bounded_per_source(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables, ADA, role=None) as (_, ada, _):
        for _ in range(30):
            assert (await ada.get(f"{ADMIN}/customers")).status_code == 403
    assert len(security_rows(clean_tables, "access.denied")) == 20
