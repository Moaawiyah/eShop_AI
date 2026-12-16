"""Queries on the password reset tokens; callers own the transaction."""

from __future__ import annotations

import hashlib
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.password_reset_models import PasswordResetTokenRow


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class PasswordResetRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def issue(
        self, user_id: int, token_hash: str, now: datetime, expires_at: datetime
    ) -> int:
        """Supersede the user's open tokens, then store the new one; returns its row ID."""
        await self._session.execute(
            update(PasswordResetTokenRow)
            .where(
                PasswordResetTokenRow.user_id == user_id, PasswordResetTokenRow.used_at.is_(None)
            )
            .values(used_at=now)
        )
        row = PasswordResetTokenRow(
            user_id=user_id, token_hash=token_hash, created_at=now, expires_at=expires_at
        )
        self._session.add(row)
        await self._session.flush()
        return row.id

    async def open_user(self, token_hash: str, now: datetime) -> int | None:
        """The owner of an unused, unexpired token, without consuming it."""
        return await self._session.scalar(
            select(PasswordResetTokenRow.user_id).where(
                PasswordResetTokenRow.token_hash == token_hash,
                PasswordResetTokenRow.used_at.is_(None),
                PasswordResetTokenRow.expires_at > now,
            )
        )

    async def consume(self, token_hash: str, now: datetime) -> bool:
        """Atomically mark the token used; True for exactly one of any concurrent callers."""
        result = await self._session.execute(
            update(PasswordResetTokenRow)
            .where(
                PasswordResetTokenRow.token_hash == token_hash,
                PasswordResetTokenRow.used_at.is_(None),
                PasswordResetTokenRow.expires_at > now,
            )
            .values(used_at=now)
            .returning(PasswordResetTokenRow.id)
        )
        return result.scalar_one_or_none() is not None
