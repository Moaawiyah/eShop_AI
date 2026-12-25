"""Auth use cases (ARCHITECTURE 3.3): registration, sign-in, sign-out, password change.

Account-enumeration rules (FR-AUTH-007, AC-004): registration performs the
same work (policy check, hash, one insert) whether or not the email exists
and the caller returns one response; sign-in verifies against a dummy hash
for unknown accounts and fails with one generic error.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from app.core.permissions import Role
from app.core.security_events import account_ref, security_event
from app.modules.auth.errors import (
    InvalidCredentialsError,
    InvalidCurrentPasswordError,
    NotAuthenticatedError,
    PasswordPolicyError,
)
from app.modules.auth.hooks import SessionEndHook, SignInHook
from app.modules.auth.mfa_pending import PendingSignIn, PendingSignInStore
from app.modules.auth.mfa_service import MfaService
from app.modules.auth.password_policy import check_password
from app.modules.auth.passwords import PasswordService
from app.modules.auth.sessions import (
    CUSTOMER_ROLE,
    STAFF_ROLE,
    UNKNOWN_DEVICE,
    IssuedSession,
    SessionRecord,
    SessionStore,
)
from app.modules.users import UserAccount, UsersService


@dataclass(frozen=True, slots=True)
class SignInResult:
    """The signed-in user and the new session.

    `previous_guest_id_hash` is the `SessionRecord.id_hash` of the guest session that was
    replaced (None when the caller had no guest session). It has been deleted from Redis;
    the registered sign-in hooks (guest-cart merge, SHOP-036) have already received it.
    """

    user: UserAccount
    session: IssuedSession
    previous_guest_id_hash: str | None


@dataclass(frozen=True, slots=True)
class MfaChallenge:
    """The password was correct but a second factor is required (SHOP-047): no session yet.

    `token` is the pre-authentication cookie value for `POST /auth/mfa/verify`.
    """

    token: str


class AuthService:
    def __init__(
        self,
        users: UsersService,
        passwords: PasswordService,
        sessions: SessionStore,
        sign_in_hooks: Sequence[SignInHook] = (),
        *,
        session_end_hooks: Sequence[SessionEndHook] = (),
        mfa: MfaService | None = None,
        pending: PendingSignInStore | None = None,
    ) -> None:
        self._users = users
        self._passwords = passwords
        self._sessions = sessions
        self._sign_in_hooks = sign_in_hooks
        self._session_end_hooks = session_end_hooks
        self._mfa = mfa
        self._pending = pending

    async def register(self, *, email: str, display_name: str, password: str) -> None:
        """Create the account unless it exists; the caller must not reveal which happened."""
        violation = check_password(password, email=email)  # before any existence check
        if violation is not None:
            raise PasswordPolicyError(violation)
        password_hash = await self._passwords.hash(password)  # in both branches
        created = await self._users.create(
            email=email, display_name=display_name, password_hash=password_hash
        )
        security_event(
            "registration_accepted" if created else "registration_duplicate_email",
            level=logging.INFO,
            account=account_ref(email),
        )

    async def sign_in(
        self,
        *,
        email: str,
        password: str,
        previous: SessionRecord | None,
        device: str = UNKNOWN_DEVICE,
    ) -> SignInResult | MfaChallenge:
        # Race with a concurrent password change (FR-AUTH-008). change_password does:
        # (a) commit the new hash, (b) bump the generation, (c) revoke sessions. Here:
        # load user, read generation, verify, then RE-READ the hash. If (a) preceded our
        # re-read we see a different hash and fail; otherwise (b) comes after our generation
        # read, so the session carries a stale generation and is rejected on load.
        user = await self._users.get_by_email(email)
        generation = await self._sessions.current_generation(user.id) if user else None
        stored = user.password_hash if user else self._passwords.dummy_hash
        verified = await self._passwords.verify(stored, password)
        if user is None or not verified or not user.is_active:
            security_event(
                "sign_in_failed", account=account_ref(email), account_id=user.id if user else None
            )
            raise InvalidCredentialsError
        latest = await self._users.get_by_id(user.id)
        if latest is None or latest.password_hash != user.password_hash:
            security_event("sign_in_failed", account=account_ref(email), account_id=user.id)
            raise InvalidCredentialsError
        if self._passwords.needs_rehash(user.password_hash):
            await self._users.update_password_hash(  # only if unchanged since verification
                user.id,
                await self._passwords.hash(password),
                password_changed=False,
                expected_hash=user.password_hash,
            )
        kind = await self._session_kind(user.id)  # after the generation read: a grant bumps it
        if (
            kind == STAFF_ROLE
            and self._mfa is not None
            and self._pending is not None
            and await self._mfa.repository.is_active(user.id)
        ):
            pending = PendingSignIn(user.id, generation or 0, device, user.credential_version)
            security_event("mfa_challenge_issued", level=logging.INFO, user_id=user.id)
            return MfaChallenge(await self._pending.create(pending))
        session = await self._sessions.create(  # rotation
            user_id=user.id,
            role=kind,
            generation=generation,
            credential_version=user.credential_version,  # of the row the password was verified on
            device=device,
            replaces=previous.id_hash if previous else None,
        )
        guest_hash: str | None = None
        if previous is not None:
            await self._sessions.delete_hash(previous.id_hash)
            for end_hook in self._session_end_hooks:  # data bound to the replaced session
                await end_hook(previous.id_hash)
            guest_hash = None if previous.is_authenticated else previous.id_hash
        if guest_hash is not None and kind == CUSTOMER_ROLE:  # staff have no cart to merge into
            # The guest session is already deleted: the cart merge relies on this order.
            # Hooks open their own database session, so this request must not hold one of the
            # pool's connections meanwhile (ARCHITECTURE 3.6). Everything is committed here.
            await self._users.release_connection()
            for hook in self._sign_in_hooks:  # hooks handle their own failures
                await hook(user.id, guest_hash)
        return SignInResult(user=user, session=session, previous_guest_id_hash=guest_hash)

    async def _session_kind(self, user_id: int) -> str:
        """`staff` for a user holding any back-office role, else `customer` (read fresh)."""
        return STAFF_ROLE if await self._users.roles.roles_of(user_id) else CUSTOMER_ROLE

    async def sign_out(self, record: SessionRecord | None) -> None:
        if record is not None:
            await self._sessions.delete_hash(record.id_hash)
            for hook in self._session_end_hooks:  # hooks handle their own failures
                await hook(record.id_hash)

    async def change_password(
        self,
        record: SessionRecord,
        *,
        current_password: str,
        new_password: str,
        device: str = UNKNOWN_DEVICE,
    ) -> IssuedSession:
        """Change the password, revoke all of the user's sessions, issue a fresh one."""
        user = await self._users.get_by_id(record.user_id) if record.user_id else None
        if user is None or not user.is_active:
            raise NotAuthenticatedError
        if not await self._passwords.verify(user.password_hash, current_password):
            security_event("password_change_failed", account=account_ref(user.email))
            raise InvalidCurrentPasswordError
        violation = check_password(new_password, email=user.email)
        if violation is not None:
            raise PasswordPolicyError(violation)
        new_hash = await self._passwords.hash(new_password)
        version = await self._users.update_password_hash(
            user.id, new_hash, expected_version=record.credential_version
        )
        if version is None:  # this session was ended meanwhile (disabled, role or password changed)
            raise NotAuthenticatedError
        revoked = await self._sessions.revoke_user(user.id)
        security_event("password_changed", account=account_ref(user.email))
        security_event("sessions_revoked", account=account_ref(user.email), count=revoked)
        return await self._sessions.create(
            user_id=user.id,
            role=await self._session_kind(user.id),
            credential_version=version,  # the one written above: a later disabling outdates it
            device=device,
        )

    async def roles_of(self, user_id: int) -> frozenset[Role]:
        """The user's back-office roles from the database (never from the session)."""
        return await self._users.roles.roles_of(user_id)

    async def current_user(self, record: SessionRecord | None) -> UserAccount | None:
        """The active user of a signed-in session, else None."""
        if record is None or record.user_id is None:
            return None
        user = await self._users.get_by_id(record.user_id)
        return user if user is not None and user.is_active else None
