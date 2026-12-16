"""Auth API request and response models (strict: unknown fields are rejected)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.modules.users import normalize_email

# Generous cap against oversized hashing input; the policy itself allows 12 to 128.
MAX_PASSWORD_INPUT = 1024


def _printable(value: str) -> str:
    if not value.isprintable():
        raise ValueError("control characters are not allowed")
    return value


Email = Annotated[str, AfterValidator(normalize_email)]
DisplayName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=80),
    AfterValidator(_printable),
]
Password = Annotated[str, Field(min_length=1, max_length=MAX_PASSWORD_INPUT, repr=False)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterRequest(Model):
    email: Email
    display_name: DisplayName
    password: Password


class SignInRequest(Model):
    email: Email
    password: Password


class PasswordChangeRequest(Model):
    current_password: Password
    new_password: Password


class UserResponse(Model):
    email: str
    display_name: str


class SignInResponse(Model):
    """`mfa_required` true: the password was right but no session exists yet; send the code
    to `POST /auth/mfa/verify`. `user` is only present once the sign-in is complete."""

    user: UserResponse | None = None
    mfa_required: bool = False


class SessionResponse(Model):
    authenticated: bool
    user: UserResponse | None
    roles: list[str] = Field(
        default_factory=list, description="Back-office roles; empty for customers."
    )
    permissions: list[str] = Field(
        default_factory=list,
        description="Permissions derived from the roles. For rendering only: the server "
        "authorizes every request itself.",
    )


class CsrfResponse(Model):
    csrf_token: str


class RegisterResponse(Model):
    message: str


class SessionInfo(Model):
    """One active session of the caller. `id` is an opaque public ID, never the cookie token."""

    id: str
    created_at: datetime
    last_seen_at: datetime
    device: str = Field(description="Coarse browser and OS label; no IP address is kept.")
    current: bool


class SessionListResponse(Model):
    sessions: list[SessionInfo]


class RevokeOthersResponse(Model):
    revoked: int


Code = Annotated[str, Field(min_length=1, max_length=64, repr=False)]


class MfaStatusResponse(Model):
    enabled: bool
    enrollment_pending: bool
    recovery_codes_remaining: int


class MfaEnrollRequest(Model):
    password: Password


class MfaEnrollResponse(Model):
    """Shown ONCE: the secret is stored encrypted and never returned again."""

    secret: str = Field(repr=False)
    otpauth_uri: str = Field(repr=False)


class MfaCodeRequest(Model):
    code: Code


class MfaRecoveryCodesResponse(Model):
    """Shown ONCE; only hashes are stored."""

    recovery_codes: list[str] = Field(repr=False)


class MfaDisableRequest(Model):
    password: Password
    code: Code


OptionalPassword = Annotated[
    str | None, Field(min_length=1, max_length=MAX_PASSWORD_INPUT, repr=False)
]
OptionalCode = Annotated[str | None, Field(min_length=1, max_length=64, repr=False)]


class ReauthenticateRequest(Model):
    password: OptionalPassword = None
    code: OptionalCode = None

    @model_validator(mode="after")
    def _exactly_one(self) -> ReauthenticateRequest:
        if (self.password is None) == (self.code is None):
            raise ValueError("send either a password or a code")
        return self


class PasswordResetRequest(Model):
    email: Email


class PasswordResetRequestResponse(Model):
    message: str


ResetToken = Annotated[
    str, Field(min_length=16, max_length=128, repr=False, pattern=r"^[A-Za-z0-9_-]+$")
]


class PasswordResetConfirmRequest(Model):
    token: ResetToken
    new_password: Password
