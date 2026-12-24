"""Session and cookie settings (SHOP-031, ADR-0004, ADR-0012).

Back-office (staff) sessions use the stricter ADMIN_SESSION_* limits (SHOP-040, FR-AUTH-005).
"""

from __future__ import annotations

from typing import Literal

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings

from app.core.settings_stores import DataStoreSettings

SESSION_COOKIE_NAME = "eshop_session"
SECURE_COOKIE_NAME = "__Host-eshop_session"


class AuthSettings(DataStoreSettings, BaseSettings):
    # `true` everywhere except local HTTP development; required in staging/production.
    session_cookie_secure: bool = False
    session_cookie_samesite: Literal["lax", "strict"] = "lax"
    session_idle_timeout_minutes: int = Field(default=30, ge=1, le=1440)
    session_absolute_timeout_hours: int = Field(default=168, ge=1, le=720)
    # Active sessions of one account (staff too); a sign-in beyond it ends the oldest.
    session_max_per_user: int = Field(default=20, ge=1, le=10_000)
    # Staff sessions (users holding a back-office role): never longer than the customer limits.
    admin_session_idle_timeout_minutes: int = Field(default=15, ge=1, le=240)
    admin_session_absolute_timeout_hours: int = Field(default=8, ge=1, le=72)

    # Back-office MFA (SHOP-047). Comma-separated Fernet keys: the first encrypts, every key
    # decrypts (rotation). Unset: MFA endpoints answer 503 `mfa_not_configured`.
    mfa_encryption_key: SecretStr = SecretStr("")
    # How long a password or code check counts as "recent" for sensitive changes.
    reauth_window_minutes: int = Field(default=10, ge=1, le=120)
    # When true, staff without MFA can reach only the enrollment endpoints.
    admin_mfa_required: bool = False

    @model_validator(mode="after")
    def _mfa_key_is_usable(self) -> AuthSettings:
        raw = self.mfa_encryption_key.get_secret_value()
        for key in self.mfa_keys:
            try:
                Fernet(key)
            except ValueError:
                raise ValueError(
                    "MFA_ENCRYPTION_KEY must hold Fernet keys (urlsafe base64, 32 bytes)"
                ) from None
        if self.admin_mfa_required and not raw.strip():
            raise ValueError("ADMIN_MFA_REQUIRED needs MFA_ENCRYPTION_KEY")
        return self

    @property
    def mfa_keys(self) -> list[str]:
        raw = self.mfa_encryption_key.get_secret_value()
        return [key.strip() for key in raw.split(",") if key.strip()]

    @property
    def reauth_window_seconds(self) -> int:
        return self.reauth_window_minutes * 60

    @property
    def mfa_pending_cookie_name(self) -> str:
        return "__Host-eshop_mfa_pending" if self.session_cookie_secure else "eshop_mfa_pending"

    @model_validator(mode="after")
    def _admin_limits_are_stricter(self) -> AuthSettings:
        if self.admin_session_idle_timeout_minutes > self.session_idle_timeout_minutes:
            raise ValueError(
                "ADMIN_SESSION_IDLE_TIMEOUT_MINUTES must not exceed the customer limit"
            )
        if self.admin_session_absolute_timeout_hours > self.session_absolute_timeout_hours:
            raise ValueError(
                "ADMIN_SESSION_ABSOLUTE_TIMEOUT_HOURS must not exceed the customer limit"
            )
        return self

    @property
    def session_cookie_name(self) -> str:
        """`__Host-` prefix (needs Secure, Path=/, no Domain) when cookies are Secure."""
        return SECURE_COOKIE_NAME if self.session_cookie_secure else SESSION_COOKIE_NAME

    @property
    def session_idle_seconds(self) -> int:
        return self.session_idle_timeout_minutes * 60

    @property
    def session_absolute_seconds(self) -> int:
        return self.session_absolute_timeout_hours * 3600

    @property
    def admin_session_idle_seconds(self) -> int:
        return self.admin_session_idle_timeout_minutes * 60

    @property
    def admin_session_absolute_seconds(self) -> int:
        return self.admin_session_absolute_timeout_hours * 3600
