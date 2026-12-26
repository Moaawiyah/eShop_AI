"""Customer and unknown accounts are recorded too, apart from staff (FR-PLAT-011, NFR-SEC-019)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine

from app.api import security_audit, security_audit_write
from app.core.settings import Settings
from app.modules.users import UsersService
from tests.integration.admin_support import ADMIN, grant_sql, signed_in, user_id_of
from tests.integration.auth_support import API, register, running_app, sign_in
from tests.integration.security_audit_support import (
    clear_audit_budgets,
    flush_audit,
    security_rows,
)

pytestmark = pytest.mark.anyio
STAFF = "root@example.com"
ADA = "ada@example.com"
GHOST = "ghost@example.com"
WRONG = "wrong password entirely"


@pytest.fixture(autouse=True)
async def _stores(live_redis: None, database_settings: Settings) -> None:
    await clear_audit_budgets(database_settings)


def entries(engine: Engine) -> list[tuple[str, int | None, str, dict[str, Any]]]:
    rows = security_rows(engine)
    assert "@" not in str(rows)
    assert "ghost" not in str(rows)
    return [(r["action"], r["actor_id"], r["target_id"], r["changes"]) for r in rows]


@pytest.mark.parametrize("email", [ADA, GHOST])
async def test_failed_and_locked_sign_ins_of_customers_and_unknown_accounts(
    database_settings: Settings, clean_tables: Engine, email: str
) -> None:
    strict = database_settings.model_copy(update={"rate_limit_signin_per_minute": 2})
    async with running_app(strict) as (_, client):
        await register(client, ADA)
        statuses = [(await sign_in(client, email, WRONG)).status_code for _ in range(3)]
        assert statuses == [401, 401, 429]
    target = str(user_id_of(clean_tables, ADA)) if email == ADA else "unknown"
    failed = ("auth.sign_in_failed", None, target, {})
    assert entries(clean_tables) == [failed, failed, ("auth.sign_in_locked", None, target, {})]


async def test_a_customers_failed_re_authentication_is_recorded(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables, ADA, role=None) as (_, ada, ada_id):
        body = {"password": "not the password at all"}
        assert (await ada.post(f"{API}/reauthenticate", json=body)).status_code == 400
    method = {"method": {"after": "password"}}
    assert entries(clean_tables) == [("auth.reauthentication_failed", ada_id, str(ada_id), method)]


async def test_anonymous_noise_cannot_use_up_the_budget_of_staff_sign_ins(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(security_audit_write, "TOTAL_LIMIT", 3)
    async with running_app(database_settings) as (_, client):
        await register(client, STAFF)
        staff_id = grant_sql(clean_tables, STAFF)
    for email in [GHOST] * 5 + [STAFF]:  # every attempt from its own network
        async with running_app(database_settings) as (_, client):
            assert (await sign_in(client, email, WRONG)).status_code == 401
    targets = [entry[2] for entry in entries(clean_tables)]
    assert targets == ["unknown"] * 3 + [str(staff_id)]


async def test_a_full_lane_of_noise_leaves_room_for_a_staff_refusal(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(security_audit, "QUEUE_LIMIT", 1)
    async with signed_in(
        database_settings, clean_tables, "m@example.com", role="order_manager"
    ) as (
        app,
        manager,
        manager_id,
    ):
        for _attempt in range(2):
            await sign_in(manager, GHOST, WRONG)  # fills the lane of anonymous failures
        manager.cookies.clear()
        assert (await sign_in(manager, "m@example.com")).status_code == 200
        assert (await manager.get(f"{ADMIN}/users")).status_code == 403
        assert len(app.state.security_audit) == 2
    assert [entry[1] for entry in entries(clean_tables)] == [None, manager_id]


async def test_refused_sign_ins_stop_causing_lookups_after_the_limit(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    looked_up: list[str] = []
    real = UsersService.get_by_email

    async def counting(self: UsersService, email: str) -> Any:
        looked_up.append(email)
        return await real(self, email)

    strict = database_settings.model_copy(update={"rate_limit_signin_per_minute": 2})
    async with running_app(strict) as (app, client):
        statuses = [(await sign_in(client, GHOST, WRONG)).status_code for _ in range(33)]
        assert statuses.count(429) == 31
        monkeypatch.setattr(UsersService, "get_by_email", counting)
        await flush_audit(app)
    assert security_audit_write.LOOKUP_LIMIT == 30
    assert len(looked_up) == 30


async def test_a_refusal_on_one_record_stores_the_route_template(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables, ADA, role=None) as (_, ada, _):
        assert (await ada.get(f"{ADMIN}/customers/4711")).status_code == 403
    (row,) = security_rows(clean_tables)
    assert row["target_id"] == "/api/v1/admin/customers/{user_id}"
    assert "4711" not in str(row)
