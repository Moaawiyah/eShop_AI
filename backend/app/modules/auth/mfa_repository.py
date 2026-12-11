"""Persistence of TOTP enrollments and recovery codes (SHOP-047).

Every state change that must be exactly-once (replay guard, recovery-code use) is one
conditional UPDATE whose row count decides: concurrent requests with the same code cannot
both succeed because PostgreSQL serialises them on the row lock.
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.mfa_models import MfaRecoveryCodeRow, UserMfaRow


class MfaRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def commit(self) -> None:
        await self._session.commit()

    async def get(self, user_id: int) -> UserMfaRow | None:
        found = await self._session.execute(
            select(UserMfaRow)
            .where(UserMfaRow.user_id == user_id)
            .execution_options(populate_existing=True)
        )
        return found.scalar_one_or_none()

    async def is_active(self, user_id: int) -> bool:
        row = await self.get(user_id)
        return row is not None and row.confirmed_at is not None

    async def put_pending(self, user_id: int, secret_encrypted: str) -> None:
        """Start (or restart) enrollment; never touches a confirmed enrollment."""
        statement = insert(UserMfaRow).values(user_id=user_id, secret_encrypted=secret_encrypted)
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[UserMfaRow.user_id],
                set_={"secret_encrypted": secret_encrypted, "created_at": func.now()},
                where=UserMfaRow.confirmed_at.is_(None),
            )
        )

    async def confirm(self, user_id: int, step: int) -> bool:
        result = await self._session.execute(
            update(UserMfaRow)
            .where(UserMfaRow.user_id == user_id, UserMfaRow.confirmed_at.is_(None))
            .values(confirmed_at=func.now(), last_used_step=step)
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def accept_step(self, user_id: int, step: int) -> bool:
        """Record `step` as used; False when it is not newer than the last accepted step."""
        result = await self._session.execute(
            update(UserMfaRow)
            .where(
                UserMfaRow.user_id == user_id,
                UserMfaRow.confirmed_at.is_not(None),
                (UserMfaRow.last_used_step.is_(None)) | (UserMfaRow.last_used_step < step),
            )
            .values(last_used_step=step)
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def consume_recovery_code(self, user_id: int, code_hash: str) -> bool:
        result = await self._session.execute(
            update(MfaRecoveryCodeRow)
            .where(
                MfaRecoveryCodeRow.user_id == user_id,
                MfaRecoveryCodeRow.code_hash == code_hash,
                MfaRecoveryCodeRow.used_at.is_(None),
            )
            .values(used_at=func.now())
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def replace_recovery_codes(self, user_id: int, hashes: Sequence[str]) -> None:
        await self._session.execute(
            delete(MfaRecoveryCodeRow).where(MfaRecoveryCodeRow.user_id == user_id)
        )
        self._session.add_all(
            MfaRecoveryCodeRow(user_id=user_id, code_hash=value) for value in hashes
        )
        await self._session.flush()

    async def remaining_recovery_codes(self, user_id: int) -> int:
        found = await self._session.execute(
            select(func.count()).where(
                MfaRecoveryCodeRow.user_id == user_id, MfaRecoveryCodeRow.used_at.is_(None)
            )
        )
        return int(found.scalar_one())

    async def delete_all(self, user_id: int) -> None:
        await self._session.execute(
            delete(MfaRecoveryCodeRow).where(MfaRecoveryCodeRow.user_id == user_id)
        )
        await self._session.execute(delete(UserMfaRow).where(UserMfaRow.user_id == user_id))
