"""Users module against real PostgreSQL (SHOP-031): public service and schema rules."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users import UsersService

pytestmark = pytest.mark.anyio
HASH = "$argon2id$v=19$m=8,t=1,p=1$c29tZXNhbHQ$aGFzaGhhc2hoYXNoaGFzaA"


async def test_create_and_read_back(session: AsyncSession) -> None:
    users = UsersService(session)
    created = await users.create(email="ada@example.com", display_name="Ada", password_hash=HASH)
    assert created is not None
    assert created.is_active is True
    assert await users.get_by_id(created.id) == created
    assert await users.get_by_email("ADA@Example.com") == created
    assert await users.get_by_email("nobody@example.com") is None
    assert await users.get_by_id(created.id + 1000) is None


async def test_duplicate_email_is_case_insensitive(session: AsyncSession) -> None:
    users = UsersService(session)
    assert await users.create(email="ada@example.com", display_name="A", password_hash=HASH)
    assert await users.create(email="ada@example.com", display_name="B", password_hash=HASH) is None
    assert await users.create(email="Ada@Example.com", display_name="C", password_hash=HASH) is None
    count = (await session.execute(text("SELECT count(*) FROM users"))).scalar_one()
    assert count == 1


async def test_update_password_hash_tracks_change_time(session: AsyncSession) -> None:
    users = UsersService(session)
    created = await users.create(email="ada@example.com", display_name="Ada", password_hash=HASH)
    assert created is not None
    new_hash = HASH.replace("aGFzaGhhc2g", "bmV3aGFzaG5l")
    await users.update_password_hash(created.id, new_hash, password_changed=False)
    rehashed = await users.get_by_id(created.id)
    assert rehashed is not None
    assert rehashed.password_hash == new_hash
    assert rehashed.password_changed_at == created.password_changed_at
    await users.update_password_hash(created.id, new_hash)
    changed = await users.get_by_id(created.id)
    assert changed is not None
    assert changed.password_changed_at > created.password_changed_at


@pytest.mark.parametrize(
    ("email", "name", "password_hash"),
    [
        ("ab", "Ada", HASH),
        ("a@example.com", "", HASH),
        ("a@example.com", "x" * 81, HASH),
        ("a@example.com", "Ada", "short"),
    ],
)
async def test_database_rejects_invalid_rows(
    session: AsyncSession, email: str, name: str, password_hash: str
) -> None:
    with pytest.raises(IntegrityError):
        await UsersService(session).create(
            email=email, display_name=name, password_hash=password_hash
        )


async def test_role_reads_for_unknown_and_role_less_users(session: AsyncSession) -> None:
    users = UsersService(session)
    assert await users.roles.access_of(999_999) is None
    assert await users.roles.roles_of(999_999) == frozenset()
    members, total = await users.roles.staff_page(10, 0)
    assert (members, total) == ([], 0)
    created = await users.create(email="a@example.com", display_name="A", password_hash="x" * 30)
    assert created is not None
    access = await users.roles.access_of(created.id)
    assert access is not None
    assert access.is_active
    assert access.roles == frozenset()
    assert await users.get_many([]) == {}
