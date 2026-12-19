"""A password change ends older sessions synchronously, without Redis or the revoke job.

SHOP-057 closeout (FR-AUTH-008, FR-AUTH-009, SECURITY 5.2): the new password and the
incremented `users.credential_version` commit together, and every authenticated request
compares the session's version with the database. The tests below stop the Redis revocation
(and the durable job) from running and still expect old sessions to be rejected.
"""

from __future__ import annotations

import pytest
from redis.exceptions import RedisError
from sqlalchemy import Engine

from app.core.settings import Settings
from app.integrations.mail.memory import MemoryEmailSender
from app.modules.auth.revocation import revoke_user_sessions_handler
from app.modules.auth.sessions import SessionStore, hash_token
from app.modules.users import UsersService
from app.platform.jobs import JobContext
from tests.integration.auth_support import (
    API,
    GOOD_PASSWORD,
    FakeClock,
    register,
    running_app,
    sign_in,
)
from tests.integration.reset_support import (
    CONFIRM,
    NEW_PASSWORD,
    REQUEST,
    deliver_pending,
    reset_settings,
    token_from,
)

pytestmark = pytest.mark.anyio
EMAIL = "ada@example.com"


@pytest.fixture(autouse=True)
def _stores(clean_tables: Engine, live_redis: None) -> None:
    """Every test here needs the emptied PostgreSQL test database and Redis."""


async def authenticated(client: object) -> bool:
    response = await client.get(f"{API}/session")  # type: ignore[attr-defined]
    return bool(response.json()["authenticated"])


async def reset_token(settings: Settings, client: object, app: object, clock: FakeClock) -> str:
    sender = MemoryEmailSender()
    assert (await client.post(REQUEST, json={"email": EMAIL})).status_code == 202  # type: ignore[attr-defined]
    await deliver_pending(settings, app.state.database.sessions, sender, clock.now)  # type: ignore[attr-defined]
    return token_from(sender)


def stall_revocation(monkeypatch: pytest.MonkeyPatch, *, after: int = 0) -> list[int]:
    """Make `revoke_user` do nothing (a pending job) after `after` real calls; returns calls."""
    original = SessionStore.revoke_user
    calls: list[int] = []

    async def revoke(self: SessionStore, user_id: int) -> int:
        calls.append(user_id)
        if len(calls) <= after:
            return await original(self, user_id)
        raise RedisError("simulated outage: revocation pending")

    monkeypatch.setattr(SessionStore, "revoke_user", revoke)
    return calls


async def test_reset_rejects_a_pre_existing_session_while_revocation_is_pending(
    database_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, clock = reset_settings(database_settings), FakeClock()
    async with (
        running_app(settings, clock) as (app, client),
        running_app(settings, clock) as (_, other_device),
    ):
        await register(client)
        assert (await sign_in(other_device)).status_code == 200
        assert await authenticated(other_device)
        token = await reset_token(settings, client, app, clock)
        # No real revocation at all (neither before nor after the commit); the job is not run.
        monkeypatch.setattr(
            SessionStore, "revoke_user", _noop_revoke
        )  # pending: nothing deleted, no generation bump
        done = await client.post(CONFIRM, json={"token": token, "new_password": NEW_PASSWORD})
        assert done.status_code == 204
        assert not await authenticated(other_device)  # rejected by the credential version
        assert (await sign_in(other_device, password=GOOD_PASSWORD)).status_code == 401
        assert (await sign_in(other_device, password=NEW_PASSWORD)).status_code == 200
        assert await authenticated(other_device)


async def _noop_revoke(self: SessionStore, user_id: int) -> int:
    return 0


async def test_session_created_with_the_old_password_in_the_race_window_is_rejected(
    database_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, clock = reset_settings(database_settings), FakeClock()
    async with (
        running_app(settings, clock) as (app, client),
        running_app(settings, clock) as (_, racer),
    ):
        await register(client)
        token = await reset_token(settings, client, app, clock)
        original = SessionStore.revoke_user
        calls = 0

        async def revoke(self: SessionStore, user_id: int) -> int:
            nonlocal calls
            calls += 1
            if calls == 1:  # the pre-commit revocation succeeds ...
                revoked = await original(self, user_id)
                # ... and the old password still works until the commit: a session is created
                assert (await sign_in(racer, password=GOOD_PASSWORD)).status_code == 200
                assert await authenticated(racer)
                return revoked
            raise RedisError("simulated outage after the commit")  # best effort fails

        monkeypatch.setattr(SessionStore, "revoke_user", revoke)
        done = await client.post(CONFIRM, json={"token": token, "new_password": NEW_PASSWORD})
        assert done.status_code == 204
        assert calls == 2
        sessions: SessionStore = app.state.auth.sessions
        raced = hash_token(racer.cookies["eshop_session"])
        assert await sessions.peek(raced) is not None  # Redis still holds it: the job has not run
        assert not await authenticated(racer)  # but the credential version rejects it
        assert await sessions.peek(raced) is None  # and the rejected session is deleted


async def test_sessions_created_after_the_reset_work(
    database_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, clock = reset_settings(database_settings), FakeClock()
    async with running_app(settings, clock) as (app, client):
        await register(client)
        token = await reset_token(settings, client, app, clock)
        stall_revocation(monkeypatch, after=1)
        done = await client.post(CONFIRM, json={"token": token, "new_password": NEW_PASSWORD})
        assert done.status_code == 204
        assert (await sign_in(client, password=NEW_PASSWORD)).status_code == 200
        assert await authenticated(client)
        assert (await client.get("/api/v1/me/notifications")).status_code == 200
        record = await app.state.auth.sessions.load(client.cookies["eshop_session"])
        async with app.state.database.session() as db:
            assert (
                record.credential_version
                == await UsersService(db).active_credential_version(1)
                == 1
            )


async def test_the_durable_job_still_cleans_redis(
    database_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, clock = reset_settings(database_settings), FakeClock()
    async with (
        running_app(settings, clock) as (app, client),
        running_app(settings, clock) as (_, other_device),
    ):
        await register(client)
        await sign_in(other_device)
        token = await reset_token(settings, client, app, clock)
        with monkeypatch.context() as patch:
            patch.setattr(SessionStore, "revoke_user", _noop_revoke)
            await client.post(CONFIRM, json={"token": token, "new_password": NEW_PASSWORD})
        sessions: SessionStore = app.state.auth.sessions
        assert await sessions.member_hashes(1)  # stale entries survive until the job runs
        handler = revoke_user_sessions_handler(sessions)
        result = await handler(JobContext(1, "auth.revoke_user_sessions", {"user_id": 1}, 1, "c"))
        assert result is not None
        assert result.summary["sessions_revoked"] >= 1
        assert await sessions.member_hashes(1) == []


async def test_password_change_rejects_other_sessions_without_the_redis_revocation(
    database_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with (
        running_app(database_settings) as (_, first),
        running_app(database_settings) as (_, second),
    ):
        await register(first)
        await sign_in(first)
        await sign_in(second)
        monkeypatch.setattr(SessionStore, "revoke_user", _noop_revoke)
        changed = await first.post(
            f"{API}/password",
            json={"current_password": GOOD_PASSWORD, "new_password": NEW_PASSWORD},
        )
        assert changed.status_code == 204
        assert await authenticated(first)  # the fresh session carries the new version
        assert not await authenticated(second)
        assert (await sign_in(second, password=NEW_PASSWORD)).status_code == 200


async def test_a_session_issued_before_a_committed_change_is_rejected_in_either_direction(
    database_settings: Settings,
) -> None:
    async with running_app(database_settings) as (app, client):
        await register(client)
        await sign_in(client)
        sessions: SessionStore = app.state.auth.sessions
        async with app.state.database.session() as db:
            await UsersService(db).update_password_hash(1, "$argon2id$" + "x" * 40)
        stale = hash_token(client.cookies["eshop_session"])
        assert not await authenticated(client)  # version 0 against 1
        assert stale not in await sessions.member_hashes(1)  # the rejected session was deleted
        future = await sessions.create(user_id=1, role="customer", credential_version=9)
        client.cookies.set("eshop_session", future.token)
        assert not await authenticated(client)  # a newer version is no better


async def test_a_mere_rehash_does_not_end_sessions(database_settings: Settings) -> None:
    async with running_app(database_settings) as (app, client):
        await register(client)
        await sign_in(client)
        async with app.state.database.session() as db:
            await UsersService(db).update_password_hash(
                1, "$argon2id$" + "y" * 40, password_changed=False
            )
        assert await authenticated(client)


async def test_session_list_drops_sessions_of_an_older_credential_version(
    database_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with (
        running_app(database_settings) as (app, first),
        running_app(database_settings) as (_, second),
    ):
        await register(first)
        await sign_in(first)
        await sign_in(second)
        sessions: SessionStore = app.state.auth.sessions
        stale = hash_token(second.cookies["eshop_session"])
        stale_record = await sessions.peek(stale)
        assert stale_record is not None
        monkeypatch.setattr(SessionStore, "revoke_user", _noop_revoke)  # still in the user's set
        changed = await first.post(
            f"{API}/password",
            json={"current_password": GOOD_PASSWORD, "new_password": NEW_PASSWORD},
        )
        assert changed.status_code == 204
        listed = (await first.get(f"{API}/sessions")).json()["sessions"]
        assert stale_record.public_id not in {item["id"] for item in listed}
        assert [item["current"] for item in listed].count(True) == 1
        assert stale not in await sessions.member_hashes(1)  # pruned, not just hidden


async def test_pending_mfa_sign_in_keeps_the_credential_version() -> None:
    from app.modules.auth.mfa_pending import PendingSignIn, PendingSignInStore

    class FakeRedis:
        def __init__(self) -> None:
            self.client = self
            self.data: dict[str, str] = {}

        async def set(self, key: str, value: str, ex: int) -> None:
            self.data[key] = value

        async def get(self, key: str) -> str | None:
            return self.data.get(key)

    store = PendingSignInStore(FakeRedis(), FakeClock())  # type: ignore[arg-type]
    token = await store.create(PendingSignIn(7, 3, "Firefox on Linux", 5))
    assert await store.peek(token) == PendingSignIn(7, 3, "Firefox on Linux", 5)
