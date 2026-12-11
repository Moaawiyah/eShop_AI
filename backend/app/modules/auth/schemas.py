"""Auth API request and response models (strict: unknown fields are rejected)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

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
    user: UserResponse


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
