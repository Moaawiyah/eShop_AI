"""Operator commands against PostgreSQL and Redis (SHOP-040, SHOP-041)."""

from __future__ import annotations

import logging

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import Engine, text

from app import manage
from app.core.permissions import Role
from app.core.settings import Settings
from app.database.redis import RedisStore
from app.modules.auth.passwords import PasswordService
from app.modules.auth.sessions import SessionStore
from tests.integration.admin_support import count, user_id_of
from tests.integration.auth_support import CHEAP_HASHER, GOOD_PASSWORD, register, running_app

pytestmark = pytest.mark.anyio
EMAIL = "root@example.com"
FAST = PasswordService(CHEAP_HASHER)


def stored(engine: Engine, sql: str) -> list[tuple[object, ...]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text(sql))]


async def create(settings: Settings, password: str = GOOD_PASSWORD, email: str = EMAIL) -> int:
    return await manage.create_admin(
        settings, email=email, display_name="Root", password=password, passwords=FAST
    )


async def test_create_admin_creates_the_account_role_and_one_audit_entry(
    database_settings: Settings, clean_tables: Engine
) -> None:
    assert await create(database_settings) == 0
    user_id = user_id_of(clean_tables, EMAIL)
    assert stored(clean_tables, "SELECT user_id, role, granted_by FROM user_roles") == [
        (user_id, "administrator", None)
    ]
    rows = stored(
        clean_tables,
        "SELECT actor_id, actor_label, action, target_type, target_id, changes::text "
        "FROM audit_events",
    )
    assert len(rows) == 1
    actor_id, label, action, target_type, target_id, changes = rows[0]
    assert (actor_id, label, action) == (None, "system:cli", "user.create_admin")
    assert (target_type, target_id) == ("user", str(user_id))
    assert GOOD_PASSWORD not in str(changes)
    password_hash = stored(clean_tables, "SELECT password_hash FROM users")[0][0]
    assert str(password_hash).startswith("$argon2id$")
    assert str(password_hash) not in str(changes)


async def test_create_admin_refuses_an_existing_email_and_a_weak_password(
    database_settings: Settings, clean_tables: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    assert await create(database_settings) == 0
    with caplog.at_level(logging.ERROR):
        assert await create(database_settings) == manage.EXIT_REFUSED
        assert await create(database_settings, "short", "other@example.com") == manage.EXIT_INVALID
        assert (
            await create(database_settings, "password1234", "x@example.com") == manage.EXIT_INVALID
        )
    assert count(clean_tables, "SELECT count(*) FROM users") == 1
    assert count(clean_tables, "SELECT count(*) FROM audit_events") == 1  # only the first


async def test_the_created_administrator_can_sign_in_and_use_the_back_office(
    database_settings: Settings, clean_tables: Engine, live_redis: None
) -> None:
    assert await create(database_settings) == 0
    async with running_app(database_settings) as (_, client):
        signed = await client.post(
            "/api/v1/auth/sign-in", json={"email": EMAIL, "password": GOOD_PASSWORD}
        )
        assert signed.status_code == 200
        assert (await client.get("/api/v1/admin/users")).status_code == 200
        audit = (await client.get("/api/v1/admin/audit")).json()["items"]
        assert audit[0]["action"] == "user.create_admin"
        assert audit[0]["actor"] is None


async def test_grant_role_promotes_an_existing_account_once_and_ends_its_sessions(
    database_settings: Settings, clean_tables: Engine, live_redis: None
) -> None:
    async with running_app(database_settings) as (_, client):
        await register(client, EMAIL)
    store = SessionStore(RedisStore(database_settings), database_settings)
    user_id = user_id_of(clean_tables, EMAIL)
    issued = await store.create(user_id=user_id, role="customer")

    assert await manage.grant_role(database_settings, email=EMAIL, role=Role.ADMINISTRATOR) == 0
    assert await store.load(issued.token) is None  # sessions revoked
    assert await manage.grant_role(database_settings, email=EMAIL, role=Role.ADMINISTRATOR) == 0
    rows = stored(clean_tables, "SELECT actor_label, action, changes FROM audit_events")
    assert len(rows) == 1  # the repeat is a no-op
    assert rows[0][:2] == ("system:cli", "role.grant")
    assert rows[0][2] == {"roles": {"before": [], "after": ["administrator"]}}


async def test_grant_role_for_an_unknown_account_is_refused(
    database_settings: Settings, clean_tables: Engine
) -> None:
    code = await manage.grant_role(
        database_settings, email="nobody@example.com", role=Role.ADMINISTRATOR
    )
    assert code == manage.EXIT_REFUSED
    assert count(clean_tables, "SELECT count(*) FROM audit_events") == 0


def test_main_creates_an_administrator_from_the_environment_password(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(manage, "get_settings", lambda: database_settings)
    monkeypatch.setenv(manage.PASSWORD_VARIABLE, GOOD_PASSWORD)
    argv = ["create-admin", "--email", " ROOT@example.com ", "--display-name", "Root"]
    assert manage.main(argv) == 0
    assert count(clean_tables, "SELECT count(*) FROM user_roles") == 1
    assert manage.main(argv) == manage.EXIT_REFUSED  # already exists
    assert manage.main(["grant-role", "--email", EMAIL, "--role", "administrator"]) == 0


async def test_grant_role_survives_an_unreachable_session_store(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async with running_app(database_settings) as (_, client):
        await register(client, EMAIL)

    async def unreachable(*_: object) -> int:
        raise RedisConnectionError("down")

    monkeypatch.setattr(SessionStore, "revoke_user", unreachable)
    with caplog.at_level(logging.WARNING):
        code = await manage.grant_role(database_settings, email=EMAIL, role=Role.ADMINISTRATOR)
    assert code == 0  # the grant is committed; the operator is told to ask for a new sign-in
    assert "must sign in again" in caplog.text
    assert count(clean_tables, "SELECT count(*) FROM user_roles") == 1
