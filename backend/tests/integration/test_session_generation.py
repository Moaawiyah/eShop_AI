"""Regression: a sign-in racing a password change must not leave a usable session (FR-AUTH-008)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.modules.auth.passwords import PasswordService
from app.modules.auth.sessions import SessionStore
from tests.integration.auth_support import API, FakeClock, register, running_app, sign_in
from tests.integration.test_sessions import new_user_id

pytestmark = pytest.mark.anyio


@pytest.fixture
async def store(database_settings: Settings, live_redis: None) -> SessionStore:
    return SessionStore(RedisStore(database_settings), database_settings, FakeClock())


async def test_session_with_a_stale_generation_is_rejected_on_load(store: SessionStore) -> None:
    user_id = new_user_id()
    before = await store.current_generation(user_id)
    await store.revoke_user(user_id)
    assert await store.current_generation(user_id) == before + 1
    stale = await store.create(user_id=user_id, role="customer", generation=before)
    assert await store.load(stale.token) is None
    fresh = await store.create(user_id=user_id, role="customer")
    assert fresh.record.generation == before + 1
    assert await store.load(fresh.token) is not None
    await store.revoke_user(user_id)


async def test_guest_sessions_ignore_generations(store: SessionStore) -> None:
    guest = await store.create()
    assert await store.load(guest.token) is not None
    await store.delete_hash(guest.record.id_hash)


async def test_generation_bumped_between_read_and_create_gives_an_unusable_session(
    store: SessionStore,
) -> None:
    user_id = new_user_id()
    generation = await store.current_generation(user_id)  # sign-in reads it first
    await store.revoke_user(user_id)  # a concurrent password change
    late = await store.create(user_id=user_id, role="customer", generation=generation)
    assert await store.load(late.token) is None
    await store.revoke_user(user_id)


async def test_sign_in_racing_a_password_change_is_not_authenticated(
    database_settings: Settings,
    clean_tables: Engine,
    live_redis: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with running_app(database_settings) as (app, client):
        await register(client)  # identity restarts per test: the only user has ID 1
        sessions: SessionStore = app.state.auth.sessions
        original = PasswordService.verify

        async def verify_during_change(self: PasswordService, stored: str, password: str) -> bool:
            result = await original(self, stored, password)  # the old password is correct
            await sessions.revoke_user(1)  # the password change completes meanwhile
            return result

        monkeypatch.setattr(PasswordService, "verify", verify_during_change)
        raced = await sign_in(client)
        assert raced.status_code == 200
        assert (await client.get(f"{API}/session")).json()["authenticated"] is False
