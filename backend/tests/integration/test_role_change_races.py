"""Role changes racing each other, a password change or a reset (FR-ADM-002, NFR-SEC-005).

The API answer and the audit entry describe the state that was committed, and nothing that
started under the former access level ends with a session of the new one.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app import manage
from app.core.permissions import Role
from app.core.settings import Settings
from app.modules.auth.passwords import PasswordService
from app.modules.users import UsersService
from tests.integration.admin_support import ADMIN, count, signed_in, user_id_of
from tests.integration.auth_support import (
    API,
    GOOD_PASSWORD,
    CsrfClient,
    FakeClock,
    register,
    running_app,
    sign_in,
)
from tests.integration.mfa_support import enroll, with_mfa_key
from tests.integration.reset_support import CONFIRM, NEW_PASSWORD, reset_settings
from tests.integration.test_password_reset_api import issue_token

pytestmark = pytest.mark.anyio
STAFF = "staff@example.com"
MANAGER, CATALOG = Role.ORDER_MANAGER, Role.CATALOG_MANAGER


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


def role_url(user_id: int, role: Role = MANAGER) -> str:
    return f"{ADMIN}/users/{user_id}/roles/{role.value}"


def roles_in(engine: Engine, user_id: int) -> list[str]:
    with engine.connect() as conn:
        found = conn.execute(
            text("SELECT role FROM user_roles WHERE user_id = :i ORDER BY role"), {"i": user_id}
        )
        return list(found.scalars())


def last_change(engine: Engine, action: str) -> Any:
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT changes FROM audit_events WHERE action = :a ORDER BY id DESC LIMIT 1"),
            {"a": action},
        ).scalar_one_or_none()


async def while_held(app: Any, competing: Any, request: Any) -> Any:
    """Send `request` while an uncommitted `competing` role change exists, then commit that."""
    async with app.state.database.session() as other:
        assert await competing(UsersService(other).roles)
        answer = asyncio.create_task(request)
        await asyncio.sleep(0.3)
        assert not answer.done()  # it waits instead of reading a state that is about to change
        await other.commit()
        return await answer


async def test_the_same_grant_twice_at_once_reports_the_role(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (app, admin, _),
        signed_in(database_settings, clean_tables, STAFF, role=None) as (_, _c, staff_id),
    ):
        answer = await while_held(
            app, lambda r: r.grant(staff_id, MANAGER, None), admin.put(role_url(staff_id))
        )
        assert (answer.status_code, answer.json()["roles"]) == (200, [MANAGER.value])
        assert last_change(clean_tables, "role.grant") is None  # the other change granted it


async def test_the_same_revocation_twice_at_once_reports_no_role(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (app, admin, _),
        signed_in(database_settings, clean_tables, STAFF, role=MANAGER.value) as (_, _c, staff_id),
    ):
        answer = await while_held(
            app, lambda r: r.revoke(staff_id, MANAGER), admin.delete(role_url(staff_id))
        )
        assert (answer.status_code, answer.json()["roles"]) == (200, [])
        assert last_change(clean_tables, "role.revoke") is None


async def test_two_different_grants_at_once_report_and_audit_both_roles(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (app, admin, _),
        signed_in(database_settings, clean_tables, STAFF, role=None) as (_, _c, staff_id),
    ):
        answer = await while_held(
            app, lambda r: r.grant(staff_id, CATALOG, None), admin.put(role_url(staff_id))
        )
        both = [CATALOG.value, MANAGER.value]
        assert sorted(answer.json()["roles"]) == both == roles_in(clean_tables, staff_id)
        assert last_change(clean_tables, "role.grant") == {
            "roles": {"before": [CATALOG.value], "after": both}
        }


async def test_the_operator_command_audits_a_role_granted_at_the_same_time(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables, STAFF, role=None) as (app, _, staff_id):
        code = await while_held(
            app,
            lambda r: r.grant(staff_id, CATALOG, None),
            manage.grant_role(database_settings, email=STAFF, role=MANAGER),
        )
        assert code == 0
        assert last_change(clean_tables, "role.grant") == {
            "roles": {"before": [CATALOG.value], "after": [CATALOG.value, MANAGER.value]}
        }


async def test_administrators_changing_each_other_do_not_deadlock(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, one, one_id),
        signed_in(database_settings, clean_tables, "two@example.com") as (_, two, two_id),
    ):

        async def grant(client: CsrfClient, target: int) -> int:
            return (await client.put(role_url(target, CATALOG))).status_code

        codes = await asyncio.gather(grant(one, two_id), grant(two, one_id))
        # A change ends its target's sessions, so one of the two may be refused; none fails.
        assert set(codes) <= {200, 401}
        assert 200 in codes


async def test_a_password_change_racing_a_grant_gives_no_staff_session_without_the_second_factor(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock, settings = FakeClock(), with_mfa_key(database_settings)
    async with (
        signed_in(settings, clean_tables, clock=clock) as (_, admin, _),
        signed_in(settings, clean_tables, STAFF, role=MANAGER.value, clock=clock) as (
            _,
            staff,
            staff_id,
        ),
    ):
        await enroll(staff, clock)
        assert (await admin.delete(role_url(staff_id))).status_code == 200
        assert (await sign_in(staff, STAFF)).status_code == 200  # a customer: password only
        real = PasswordService.hash

        async def granted_meanwhile(self: PasswordService, password: str) -> str:
            monkeypatch.setattr(PasswordService, "hash", real)
            assert (await admin.put(role_url(staff_id))).status_code == 200
            return await real(self, password)

        monkeypatch.setattr(PasswordService, "hash", granted_meanwhile)
        body = {"current_password": GOOD_PASSWORD, "new_password": NEW_PASSWORD}
        assert (await staff.post(f"{API}/password", json=body)).status_code == 401
        assert (await staff.get(f"{ADMIN}/orders")).status_code == 401
        again = await sign_in(staff, STAFF, GOOD_PASSWORD)  # the password did not change
        assert again.json()["mfa_required"] is True


async def test_a_reset_racing_a_grant_is_refused_like_any_staff_reset(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, clock = reset_settings(database_settings), FakeClock()
    email = "ada@example.com"
    async with (
        signed_in(settings, clean_tables, clock=clock) as (_, admin, _),
        running_app(settings, clock) as (app, client),
    ):
        await register(client)
        token = await issue_token(settings, client, app, clock)
        ada_id, real = user_id_of(clean_tables, email), PasswordService.hash

        async def granted_meanwhile(self: PasswordService, password: str) -> str:
            monkeypatch.setattr(PasswordService, "hash", real)
            assert (await admin.put(role_url(ada_id))).status_code == 200
            return await real(self, password)

        monkeypatch.setattr(PasswordService, "hash", granted_meanwhile)
        body = {"token": token, "new_password": NEW_PASSWORD}
        assert (await client.post(CONFIRM, json=body)).status_code == 400
        assert count(clean_tables, "SELECT count(used_at) FROM password_reset_tokens") == 0
        assert (await sign_in(client, email, GOOD_PASSWORD)).status_code == 200
