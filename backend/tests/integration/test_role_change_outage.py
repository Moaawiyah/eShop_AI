"""A role change is decided by PostgreSQL alone; Redis only holds leftovers (SECURITY 5.2).

The commit advances the target's credential version together with the role and its audit entry,
so the former session ends there, and the API reports the committed change even when the Redis
cleanup fails or hangs.
"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import Engine

from app import manage
from app.core.permissions import Role
from app.core.settings import Settings
from app.modules.admin import session_cleanup
from app.modules.auth.sessions import SessionStore
from tests.conftest import LogCapture
from tests.integration.admin_support import ADMIN, count, signed_in
from tests.integration.auth_support import API, CsrfClient, sign_in
from tests.integration.conftest import RedisDown

pytestmark = pytest.mark.anyio
STAFF = "staff@example.com"
ROLE = "order_manager"
VERSION = "SELECT credential_version FROM users WHERE id = :i"
ROLES = "SELECT count(*) FROM user_roles WHERE user_id = :i"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


def role_url(user_id: int) -> str:
    return f"{ADMIN}/users/{user_id}/roles/{ROLE}"


def audited(engine: Engine, action: str) -> int:
    return count(engine, "SELECT count(*) FROM audit_events WHERE action = :a", a=action)


async def is_signed_in(client: CsrfClient) -> bool:
    return bool((await client.get(f"{API}/session")).json()["authenticated"])


async def test_a_revocation_during_an_outage_is_reported_as_done_and_ends_the_session(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
    log_capture: LogCapture,
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, STAFF, role=ROLE) as (app, staff, staff_id),
    ):
        assert (await staff.get(f"{ADMIN}/orders")).status_code == 200
        with monkeypatch.context() as outage:
            outage.setattr(SessionStore, "revoke_user", redis_down)
            revoked = await admin.delete(role_url(staff_id))
        assert (revoked.status_code, revoked.json()["roles"]) == (200, [])
        assert count(clean_tables, ROLES, i=staff_id) == 0
        assert audited(clean_tables, "role.revoke") == 1
        events = log_capture.text
        assert "role_revoked" in events
        assert "sessions_revoke_deferred" in events

        # Redis is back and still holds the session: it opens nothing, not even own-account pages.
        assert await app.state.auth.sessions.member_hashes(staff_id) != []
        assert (await staff.get(f"{ADMIN}/orders")).status_code == 401
        assert (await staff.get(f"{API}/mfa")).status_code == 401

        again = await admin.delete(role_url(staff_id))  # a retry tells the same and adds nothing
        assert (again.status_code, again.json()["roles"]) == (200, [])
        assert audited(clean_tables, "role.revoke") == 1


async def test_a_session_left_over_by_an_outage_stays_dead_when_the_role_returns(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, STAFF, role=ROLE) as (_, staff, staff_id),
    ):
        with monkeypatch.context() as outage:
            outage.setattr(SessionStore, "revoke_user", redis_down)
            assert (await admin.delete(role_url(staff_id))).status_code == 200
            assert (await admin.put(role_url(staff_id))).status_code == 200
        assert (await staff.get(f"{ADMIN}/orders")).status_code == 401
        assert (await sign_in(staff, STAFF)).status_code == 200
        assert (await staff.get(f"{ADMIN}/orders")).status_code == 200


async def test_a_grant_during_an_outage_never_promotes_the_open_customer_session(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, STAFF, role=None) as (_, staff, staff_id),
    ):
        with monkeypatch.context() as outage:
            outage.setattr(SessionStore, "revoke_user", redis_down)
            granted = await admin.put(role_url(staff_id))
        assert (granted.status_code, granted.json()["roles"]) == (200, [ROLE])
        assert not await is_signed_in(staff)
        assert (await sign_in(staff, STAFF)).status_code == 200
        assert (await staff.get(f"{ADMIN}/orders")).status_code == 200


async def test_an_outage_before_the_change_refuses_it_and_changes_nothing(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, STAFF, role=ROLE) as (_, staff, staff_id),
    ):
        version = count(clean_tables, VERSION, i=staff_id)
        csrf = (await admin.get(f"{API}/csrf")).json()["csrf_token"]
        with monkeypatch.context() as outage:
            outage.setattr(SessionStore, "load", redis_down)
            refused = await admin.delete(role_url(staff_id), headers={"X-CSRF-Token": csrf})
        assert refused.status_code == 503
        assert count(clean_tables, ROLES, i=staff_id) == 1
        assert count(clean_tables, VERSION, i=staff_id) == version
        assert audited(clean_tables, "role.revoke") == 0
        assert (await staff.get(f"{ADMIN}/orders")).status_code == 200


async def test_a_hanging_redis_does_not_keep_the_administrator_waiting(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def hangs(_self: SessionStore, _user_id: int) -> int:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, STAFF, role=ROLE) as (_, staff, staff_id),
    ):
        monkeypatch.setattr(session_cleanup, "SESSION_CLEANUP_SECONDS", 0.05)
        monkeypatch.setattr(SessionStore, "revoke_user", hangs)
        async with asyncio.timeout(5):
            assert (await admin.delete(role_url(staff_id))).status_code == 200
        assert (await staff.get(f"{ADMIN}/orders")).status_code == 401


async def test_refused_and_repeated_changes_end_no_session(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, admin_id),
        signed_in(database_settings, clean_tables, STAFF, role=ROLE) as (_, staff, staff_id),
    ):
        assert (await admin.put(role_url(staff_id))).status_code == 200  # already held
        last = await admin.delete(f"{ADMIN}/users/{admin_id}/roles/administrator")
        assert (last.status_code, last.json()["code"]) == (409, "last_administrator")
        assert (await staff.get(f"{ADMIN}/orders")).status_code == 200
        assert (await admin.get(f"{ADMIN}/orders")).status_code == 200


async def test_the_operator_command_ends_sessions_without_redis_too(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
) -> None:
    async with signed_in(database_settings, clean_tables, STAFF, role=None) as (_, staff, _):
        with monkeypatch.context() as outage:
            outage.setattr(SessionStore, "revoke_user", redis_down)
            code = await manage.grant_role(database_settings, email=STAFF, role=Role.ORDER_MANAGER)
        assert code == 0
        assert not await is_signed_in(staff)


@pytest.mark.parametrize("failure", ["hangs", "connection reset"])
async def test_the_operator_command_neither_waits_for_nor_fails_with_redis(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    async def broken(_self: SessionStore, _user_id: int) -> int:
        if failure == "hangs":
            await asyncio.Event().wait()
        raise ConnectionResetError

    async with signed_in(database_settings, clean_tables, STAFF, role=None) as (_, _c, staff_id):
        monkeypatch.setattr(manage, "SESSION_CLEANUP_SECONDS", 0.05)
        monkeypatch.setattr(SessionStore, "revoke_user", broken)
        async with asyncio.timeout(5):
            code = await manage.grant_role(database_settings, email=STAFF, role=Role.ORDER_MANAGER)
        assert code == 0
        assert count(clean_tables, ROLES, i=staff_id) == 1
