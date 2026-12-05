"""Regression: a sign-in racing a password change must not leave a usable session (FR-AUTH-008)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.database.redis import RedisStore, redis_key
from app.modules.auth.passwords import PasswordService
from app.modules.auth.sessions import SessionStore
from app.modules.users import UsersService
from tests.integration.auth_support import API, FakeClock, register, running_app, sign_in
from tests.integration.test_sessions import new_user_id

pytestmark = pytest.mark.anyio
OLD_HASH = "$argon2id$v=19$m=8,t=1,p=1$c29tZXNhbHQ$b2xkaGFzaG9sZGhhc2hvbGQ"
NEW_HASH = "$argon2id$v=19$m=8,t=1,p=1$c29tZXNhbHQ$bmV3aGFzaG5ld2hhc2huZXc"
REHASHED = "$argon2id$v=19$m=8,t=1,p=1$c29tZXNhbHQ$cmVoYXNoZWRyZWhhc2hlZA"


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


async def test_generation_key_has_no_ttl_and_never_resets(
    store: SessionStore, database_settings: Settings
) -> None:
    user_id = new_user_id()
    await store.revoke_user(user_id)
    await store.revoke_user(user_id)
    redis = RedisStore(database_settings)
    try:
        assert await redis.client.ttl(redis_key("user-gen", str(user_id))) == -1
        assert await store.current_generation(user_id) == 2
    finally:
        await redis.close()


async def test_a_generation_that_differs_in_either_direction_is_rejected(
    store: SessionStore,
) -> None:
    user_id = new_user_id()
    await store.revoke_user(user_id)  # current generation 1
    older = await store.create(user_id=user_id, role="customer", generation=0)
    newer = await store.create(user_id=user_id, role="customer", generation=5)
    current = await store.create(user_id=user_id, role="customer")
    assert await store.load(older.token) is None
    assert await store.load(newer.token) is None
    assert await store.load(current.token) is not None
    await store.revoke_user(user_id)


async def test_password_change_between_user_load_and_generation_read_rejects_sign_in(
    database_settings: Settings,
    clean_tables: Engine,
    live_redis: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with running_app(database_settings) as (app, client):
        await register(client)
        sessions: SessionStore = app.state.auth.sessions
        original = SessionStore.current_generation
        calls = 0

        async def change_then_read(self: SessionStore, user_id: int) -> int:
            nonlocal calls
            calls += 1
            if calls == 1:  # a complete password change lands right before the read
                async with app.state.database.session() as db:
                    await UsersService(db).update_password_hash(user_id, NEW_HASH)
                await sessions.revoke_user(user_id)
            return await original(self, user_id)

        monkeypatch.setattr(SessionStore, "current_generation", change_then_read)
        raced = await sign_in(client)
        assert (raced.status_code, raced.json()["code"]) == (401, "invalid_credentials")
        assert (await client.get(f"{API}/session")).json()["authenticated"] is False


async def test_rehash_never_overwrites_a_concurrently_changed_password(
    session: AsyncSession,
) -> None:
    users = UsersService(session)
    created = await users.create(
        email="ada@example.com", display_name="Ada", password_hash=OLD_HASH
    )
    assert created is not None
    await users.update_password_hash(created.id, NEW_HASH)  # the password change commits
    await users.update_password_hash(
        created.id, REHASHED, password_changed=False, expected_hash=OLD_HASH
    )
    stored = await users.get_by_id(created.id)
    assert stored is not None
    assert stored.password_hash == NEW_HASH
