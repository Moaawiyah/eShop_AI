"""User persistence (private to the users module; parameterized SQLAlchemy only)."""

from __future__ import annotations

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
        statement = select(User).where(func.lower(User.email) == email.lower())
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def by_id(self, user_id: int) -> User | None:
        return await self._session.get(User, user_id)

    async def set_password_hash(self, user_id: int, password_hash: str, *, changed: bool) -> None:
        values: dict[str, object] = {"password_hash": password_hash, "updated_at": func.now()}
        if changed:
            values["password_changed_at"] = func.now()
        await self._session.execute(update(User).where(User.id == user_id).values(**values))
