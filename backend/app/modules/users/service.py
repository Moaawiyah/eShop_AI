"""Public users interface (ARCHITECTURE 3.3): other modules use only this service.

It stores and returns already-hashed passwords; policy and hashing belong to
the auth module. Methods that write commit their own transaction.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import User
from app.modules.users.repository import UserRepository
from app.modules.users.roles import UserRoles


@dataclass(frozen=True, slots=True)
class UserAccount:
    """Immutable view of a user (includes the password hash: never serialize it)."""

    id: int
    email: str
    display_name: str
    password_hash: str
    is_active: bool
    password_changed_at: datetime
    credential_version: int = 0


def _account(user: User) -> UserAccount:
    return UserAccount(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        password_hash=user.password_hash,
        is_active=user.is_active,
        password_changed_at=user.password_changed_at,
        credential_version=user.credential_version,
    )


class UsersService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = UserRepository(session)

    async def release_connection(self) -> None:
        """Give the session's pooled connection back before work that opens its own session.

        Ends the current transaction and discards anything uncommitted, so call it only after
        reads or a commit. The session stays usable.
        """
        await self._session.close()

    @property
    def roles(self) -> UserRoles:
        """Back-office role assignments on the same session (the caller commits)."""
        return UserRoles(self._session)

    async def create(
        self, *, email: str, display_name: str, password_hash: str, commit: bool = True
    ) -> UserAccount | None:
        """Create an account; None when the email is already registered.

        `email` must be normalized (`normalize_email`). With `commit=False` the caller owns
        the transaction (account creation together with a role grant and its audit entry).
        """
        user = await self._repository.insert_if_absent(
            email=email, display_name=display_name, password_hash=password_hash
        )
        if commit:
            await self._session.commit()
        return _account(user) if user else None

    async def get_by_email(self, email: str) -> UserAccount | None:
        user = await self._repository.by_email(email)
        return _account(user) if user else None

    async def get_by_id(self, user_id: int) -> UserAccount | None:
        user = await self._repository.by_id(user_id)
        return _account(user) if user else None

    async def active_credential_version(self, user_id: int) -> int | None:
        """The ACTIVE user's credential version: one indexed read. None when the account is
        unknown or disabled, so no session can match it."""
        return await self._repository.active_credential_version(user_id)

    async def get_many(self, user_ids: Collection[int]) -> dict[int, UserAccount]:
        """Accounts by ID (unknown IDs are absent); used to label audit actors."""
        found = await self._repository.by_ids(user_ids)
        return {user.id: _account(user) for user in found}

    async def update_display_name(self, user_id: int, display_name: str) -> UserAccount | None:
        """Change the name shown on the account (FR-PROF-001); None when the user is unknown."""
        await self._repository.set_display_name(user_id, display_name)
        await self._session.commit()
        return await self.get_by_id(user_id)

    async def update_password_hash(
        self,
        user_id: int,
        password_hash: str,
        *,
        password_changed: bool = True,
        expected_hash: str | None = None,
        expected_version: int | None = None,
    ) -> int | None:
        """Store a new hash; `password_changed=False` for a mere rehash on sign-in.

        With `expected_hash` the update applies only while the stored hash still equals
        it, so a rehash can never overwrite a password changed in the meantime.

        Returns the credential version this update wrote. A password change applies to an
        active account only and, with `expected_version`, only while nothing else ended the
        account's sessions (another password change, a role change, a disabling). Otherwise the
        caller's whole transaction is rolled back and None is returned.
        """
        version = await self._repository.set_password_hash(
            user_id,
            password_hash,
            changed=password_changed,
            expected_hash=expected_hash,
            expected_version=expected_version,
        )
        if password_changed and version is None:
            await self._session.rollback()
            return None
        await self._session.commit()
        return version
