"""Password reset use cases (FR-AUTH-009, SHOP-057).

Request: the caller always gets the same answer. A token is created only for an active customer
account while notifications are enabled; the emailed link is sealed (never stored in clear) and
sent by the `send_notification` job. Back-office accounts (any role) are not eligible: they are
protected by MFA and role grants, and an email-only reset would bypass that; an administrator
sets their credentials instead (documented in SECURITY).

Confirm: the token is single use (atomic consume), time limited and stored hashed. The policy is
checked before the token is consumed, so a weak password can be corrected. The commit of the new
hash also increments `users.credential_version`, which makes every older session invalid at the
next request regardless of Redis (synchronous guarantee, SECURITY 5.2). In addition every session
of the user is revoked (before the commit, so a session store outage fails the request without
consuming the token; again after it, best effort; and by a durable job that cleans Redis) and an
in-app and email notice is queued.
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta

from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security_events import account_ref, security_event
from app.modules.auth.errors import InvalidResetTokenError, PasswordPolicyError
from app.modules.auth.password_policy import check_password
from app.modules.auth.password_reset_repository import PasswordResetRepository, hash_token
from app.modules.auth.passwords import PasswordService
from app.modules.auth.revocation import JOB_REVOKE_USER_SESSIONS
from app.modules.auth.sessions import SessionStore
from app.modules.users import UsersService
from app.platform.jobs import JobQueue
from app.platform.notifications import (
    Channel,
    NotificationManager,
    SealingNotConfiguredError,
    TemplateName,
)

TOKEN_BYTES = 32  # 256 random bits
MAX_TOKEN_LENGTH = 128


class PasswordResetService:
    def __init__(
        self,
        session: AsyncSession,
        users: UsersService,
        passwords: PasswordService,
        sessions: SessionStore,
        notifications: NotificationManager,
        queue: JobQueue,
        *,
        enabled: bool,
        public_url: str,
        ttl: timedelta,
    ) -> None:
        self._session = session
        self._users = users
        self._passwords = passwords
        self._sessions = sessions
        self._notifications = notifications
        self._queue = queue
        self._repository = PasswordResetRepository(session)
        self._enabled = enabled
        self._public_url = public_url
        self._ttl = ttl

    def _now(self) -> datetime:
        return self._sessions.now()

    async def request(self, email: str) -> None:
        """Create and queue a reset email when eligible; never reveals whether it did."""
        ref = account_ref(email)
        user = await self._users.get_by_email(email)
        if not self._enabled or user is None or not user.is_active:
            security_event("password_reset_ignored", level=logging.INFO, account=ref)
            return
        if await self._users.roles.roles_of(user.id):
            security_event("password_reset_ignored_staff", level=logging.INFO, account=ref)
            return
        token = secrets.token_urlsafe(TOKEN_BYTES)
        now = self._now()
        row_id = await self._repository.issue(user.id, hash_token(token), now, now + self._ttl)
        try:
            await self._notifications.notify(
                self._session,
                user_id=user.id,
                template=TemplateName.PASSWORD_RESET,
                data={"name": user.display_name, "minutes": int(self._ttl.total_seconds() // 60)},
                channels=[Channel.EMAIL],
                recipient_email=user.email,
                secrets={"link": f"{self._public_url}/reset-password#token={token}"},
                idempotency_key=f"password-reset:{row_id}",
            )
        except SealingNotConfiguredError:
            await self._session.rollback()
            security_event("password_reset_unavailable", account=ref)
            return
        await self._session.commit()
        security_event("password_reset_requested", level=logging.INFO, account=ref)

    async def confirm(self, token: str, new_password: str) -> None:
        """Set a new password with a valid token; raises `InvalidResetTokenError` otherwise."""
        digest, now = hash_token(token), self._now()
        user_id = await self._repository.open_user(digest, now) if self._enabled else None
        user = await self._users.get_by_id(user_id) if user_id is not None else None
        if user is None or not user.is_active or await self._users.roles.roles_of(user.id):
            security_event("password_reset_failed", reason="invalid_token")
            raise InvalidResetTokenError
        violation = check_password(new_password, email=user.email)
        if violation is not None:
            raise PasswordPolicyError(violation)
        new_hash = await self._passwords.hash(new_password)
        if not await self._repository.consume(digest, now):  # lost a race with another use
            security_event("password_reset_failed", reason="token_already_used")
            raise InvalidResetTokenError
        await self._notifications.notify(
            self._session,
            user_id=user.id,
            template=TemplateName.PASSWORD_CHANGED,
            data={"name": user.display_name},
            channels=[Channel.IN_APP, Channel.EMAIL],
            recipient_email=user.email,
        )
        # Revoke before the commit: if the session store is down the error propagates (central
        # 503), nothing is committed, the token is not consumed and the password is unchanged.
        try:
            revoked = await self._sessions.revoke_user(user.id)
        except Exception:
            await self._session.rollback()
            raise
        # Durable guarantee: committed with the new hash, retried by the job runner until it
        # succeeds, so a session created with the old password in the window cannot survive.
        await self._queue.enqueue(
            self._session,
            JOB_REVOKE_USER_SESSIONS,
            {
                "user_id": user.id,
                "after_generation": await self._sessions.current_generation(user.id),
            },
            idempotency_key=f"password-reset-revoke:{hash_token(digest)[:32]}",
        )
        # Commits everything above, or rolls it back if the account was disabled, gained a role or
        # got another password since it was read.
        version = await self._users.update_password_hash(
            user.id, new_hash, expected_version=user.credential_version
        )
        if version is None:
            security_event("password_reset_failed", reason="invalid_token")
            raise InvalidResetTokenError
        try:  # best effort now; the job above is the guarantee
            await self._sessions.revoke_user(user.id)
        except (RedisError, OSError):
            security_event("sessions_revoke_deferred", account=account_ref(user.email))
        ref = account_ref(user.email)
        security_event("password_reset_completed", level=logging.INFO, account=ref)
        security_event("sessions_revoked", account=ref, count=revoked)
