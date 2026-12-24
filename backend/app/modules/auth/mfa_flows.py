"""MFA sign-in completion and re-authentication (SHOP-047, FR-AUTH-010).

Completing sign-in rotates the session exactly like a password-only sign-in: the new session
carries the generation read BEFORE the password was verified (stored in the pending record), so
a concurrent password change or revoke-all still invalidates it.
"""

from __future__ import annotations

import logging

from app.core.permissions import Role
from app.core.security_events import security_event
from app.modules.auth.errors import (
    InvalidCurrentPasswordError,
    MfaChallengeExpiredError,
    NotAuthenticatedError,
)
from app.modules.auth.mfa_pending import PendingSignInStore
from app.modules.auth.mfa_service import InvalidMfaCodeError, MfaService
from app.modules.auth.passwords import PasswordService
from app.modules.auth.service import SignInResult
from app.modules.auth.sessions import CUSTOMER_ROLE, STAFF_ROLE, SessionRecord, SessionStore
from app.modules.users import UserAccount, UsersService


class MfaFlows:
    def __init__(
        self,
        users: UsersService,
        passwords: PasswordService,
        sessions: SessionStore,
        pending: PendingSignInStore,
        mfa: MfaService,
    ) -> None:
        self._users = users
        self._passwords = passwords
        self._sessions = sessions
        self._pending = pending
        self._mfa = mfa

    async def complete_sign_in(
        self, token: str, code: str, previous: SessionRecord | None
    ) -> SignInResult:
        challenge = await self._pending.peek(token)
        user = await self._users.get_by_id(challenge.user_id) if challenge else None
        if challenge is None or user is None or not user.is_active:
            raise MfaChallengeExpiredError
        if not await self._mfa.check_code(user.id, code):
            security_event("mfa_failed", user_id=user.id)
            raise InvalidMfaCodeError(401)
        if await self._pending.take(token) is None:  # expired or used by a concurrent request
            raise MfaChallengeExpiredError
        roles: frozenset[Role] = await self._users.roles.roles_of(user.id)
        session = await self._sessions.create(  # rotation
            user_id=user.id,
            role=STAFF_ROLE if roles else CUSTOMER_ROLE,
            generation=challenge.generation,
            credential_version=challenge.credential_version,
            device=challenge.device,
            replaces=previous.id_hash if previous else None,
        )
        if previous is not None:
            await self._sessions.delete_hash(previous.id_hash)
        security_event("mfa_sign_in_completed", level=logging.INFO, user_id=user.id)
        return SignInResult(user=user, session=session, previous_guest_id_hash=None)

    async def reauthenticate(
        self, record: SessionRecord, *, password: str | None, code: str | None
    ) -> UserAccount:
        """Accept a password or a TOTP/recovery code and stamp the session as fresh."""
        user = await self._users.get_by_id(record.user_id) if record.user_id else None
        if user is None or not user.is_active:
            raise NotAuthenticatedError
        if password is not None:
            if not await self._passwords.verify(user.password_hash, password):
                security_event("reauthentication_failed", user_id=user.id, method="password")
                raise InvalidCurrentPasswordError
        elif code is None or not await self._mfa.check_code(user.id, code):
            security_event("reauthentication_failed", user_id=user.id, method="code")
            raise InvalidMfaCodeError(400)
        await self._sessions.mark_reauthenticated(record)
        return user
