"""TOTP MFA use cases (SHOP-047, FR-AUTH-010): enrollment, code checks, disable, recovery codes.

The plaintext TOTP secret exists only inside `begin_enrollment` (returned once) and briefly
while a code is checked; it is never logged, audited or returned again.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.errors import AppError
from app.core.security_events import security_event
from app.modules.auth import totp
from app.modules.auth.mfa_crypto import (
    RECOVERY_CODE_COUNT,
    SecretBox,
    hash_recovery_code,
    is_recovery_code,
    new_recovery_code,
)
from app.modules.auth.mfa_repository import MfaRepository
from app.modules.auth.sessions import Clock

ISSUER = "eShop_AI"


class MfaAlreadyEnabledError(AppError):
    status_code = 409
    code = "mfa_already_enabled"
    title = "MFA is already enabled"

    def __init__(self) -> None:
        super().__init__("Two-factor authentication is already enabled.")


class MfaNotEnabledError(AppError):
    status_code = 409
    code = "mfa_not_enabled"
    title = "MFA is not enabled"

    def __init__(self) -> None:
        super().__init__("Two-factor authentication is not enabled.")


class MfaEnrollmentNotStartedError(AppError):
    status_code = 409
    code = "mfa_enrollment_not_started"
    title = "MFA enrollment not started"

    def __init__(self) -> None:
        super().__init__("Start enrollment first.")


class InvalidMfaCodeError(AppError):
    code = "invalid_mfa_code"
    title = "Invalid code"

    def __init__(self, status_code: int = 400) -> None:
        super().__init__("The code is incorrect or has already been used.")
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class Enrollment:
    secret: str
    otpauth_uri: str


@dataclass(frozen=True, slots=True)
class MfaStatus:
    enabled: bool
    enrollment_pending: bool
    recovery_codes_remaining: int


class MfaService:
    def __init__(self, repository: MfaRepository, box: SecretBox, clock: Clock) -> None:
        self._repo = repository
        self._box = box
        self._clock = clock

    @property
    def repository(self) -> MfaRepository:
        return self._repo

    async def status(self, user_id: int) -> MfaStatus:
        row = await self._repo.get(user_id)
        enabled = row is not None and row.confirmed_at is not None
        return MfaStatus(
            enabled=enabled,
            enrollment_pending=row is not None and not enabled,
            recovery_codes_remaining=(
                await self._repo.remaining_recovery_codes(user_id) if enabled else 0
            ),
        )

    async def begin_enrollment(self, user_id: int, account: str) -> Enrollment:
        self._box.require()
        if await self._repo.is_active(user_id):
            raise MfaAlreadyEnabledError
        secret = totp.new_secret()
        await self._repo.put_pending(user_id, self._box.encrypt(secret))
        return Enrollment(secret, totp.provisioning_uri(secret, account, ISSUER))

    async def confirm_enrollment(self, user_id: int, code: str) -> list[str]:
        """Activate MFA with a valid first code and issue the recovery codes (shown once)."""
        row = await self._repo.get(user_id)
        if row is None or row.confirmed_at is not None:
            raise MfaEnrollmentNotStartedError
        step = totp.match_step(self._box.decrypt(row.secret_encrypted), code, self._now())
        if step is None or not await self._repo.confirm(user_id, step):
            security_event("mfa_confirm_failed", user_id=user_id)
            raise InvalidMfaCodeError
        return await self.regenerate_recovery_codes(user_id)

    async def regenerate_recovery_codes(self, user_id: int) -> list[str]:
        codes = [new_recovery_code() for _ in range(RECOVERY_CODE_COUNT)]
        await self._repo.replace_recovery_codes(user_id, [hash_recovery_code(c) for c in codes])
        return codes

    async def check_code(self, user_id: int, code: str) -> bool:
        """Verify a TOTP or recovery code, consuming it exactly once (committed here)."""
        row = await self._repo.get(user_id)
        if row is None or row.confirmed_at is None:
            return False
        candidate = code.strip()
        if is_recovery_code(candidate):
            accepted = await self._repo.consume_recovery_code(
                user_id, hash_recovery_code(candidate)
            )
        else:
            step = totp.match_step(self._box.decrypt(row.secret_encrypted), candidate, self._now())
            accepted = step is not None and await self._repo.accept_step(user_id, step)
        if accepted:
            await self._repo.commit()  # the replay guard must stick even if the caller fails later
        return accepted

    async def disable(self, user_id: int) -> None:
        if not await self._repo.is_active(user_id):
            raise MfaNotEnabledError
        await self._repo.delete_all(user_id)

    def _now(self) -> float:
        return self._clock().timestamp()
