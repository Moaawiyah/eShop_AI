"""Session and cookie settings (SHOP-031, ADR-0004, ADR-0012).

Back-office timeouts (ADMIN_SESSION_*) arrive with SHOP-006/SHOP-040 in M4.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field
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
