"""User persistence (private to the users module; parameterized SQLAlchemy only)."""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import User


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_if_absent(
        self, *, email: str, display_name: str, password_hash: str
    ) -> User | None:
        """Insert unless the email exists (case-insensitively); None on conflict.

        A single statement serves both outcomes, so the database round trip is the
        same whether or not the account exists.
        """
        statement = (
            insert(User)
            .values(email=email, display_name=display_name, password_hash=password_hash)
            .on_conflict_do_nothing()
            .returning(User)
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def by_email(self, email: str) -> User | None:
        statement = (
            select(User)
            .where(func.lower(User.email) == email.lower())
            .execution_options(populate_existing=True)
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def by_id(self, user_id: int) -> User | None:
        # populate_existing: a re-read must see rows committed by other transactions,
        # not the identity-map copy.
        statement = select(User).where(User.id == user_id).execution_options(populate_existing=True)
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def active_credential_version(self, user_id: int) -> int | None:
        statement = select(User.credential_version).where(User.id == user_id, User.is_active)
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def by_ids(self, user_ids: Collection[int]) -> list[User]:
        if not user_ids:
            return []
        statement = (
            select(User).where(User.id.in_(user_ids)).execution_options(populate_existing=True)
        )
        return list((await self._session.execute(statement)).scalars())

    async def set_display_name(self, user_id: int, display_name: str) -> None:
        await self._session.execute(
            update(User)
            .where(User.id == user_id)
            .values(display_name=display_name, updated_at=func.now())
        )

    async def set_password_hash(
        self,
        user_id: int,
        password_hash: str,
        *,
        changed: bool,
        expected_hash: str | None,
        expected_version: int | None,
    ) -> int | None:
        """The credential version after the update; None when no row matched."""
        values: dict[str, object] = {"password_hash": password_hash, "updated_at": func.now()}
        if changed:
            values["password_changed_at"] = func.now()
            values["credential_version"] = User.credential_version + 1  # same transaction
        statement = update(User).where(User.id == user_id)
        if changed:  # in the same statement, so a concurrent disabling always wins
            statement = statement.where(User.is_active)
        if expected_hash is not None:
            statement = statement.where(User.password_hash == expected_hash)
        if expected_version is not None:
            statement = statement.where(User.credential_version == expected_version)
        returning = statement.values(**values).returning(User.credential_version)
        return (await self._session.execute(returning)).scalar_one_or_none()
