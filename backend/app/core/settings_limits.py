"""Inbound rate limits and trusted proxies (SHOP-033, SECURITY section 9, ADR-0012)."""

from __future__ import annotations

from ipaddress import ip_network

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings

from app.core.settings_auth import AuthSettings


class LimitSettings(AuthSettings, BaseSettings):
    # Approved initial defaults (SHOP-006); counters live in Redis under `eshop:rl:`.
    rate_limit_signin_per_minute: int = Field(default=5, ge=1, le=10_000)
    # Long, non-escalating cap on failed sign-ins per account across all addresses:
    # bounds distributed guessing (about 720 a day) and any lockout to one hour.
    rate_limit_signin_account_per_hour: int = Field(default=30, ge=1, le=100_000)
    # New anonymous sessions (`GET /auth/csrf` without a valid session), per client network: keeps
    # one address from filling Redis. Requests that carry a session are never counted.
    rate_limit_guest_session_per_minute: int = Field(default=60, ge=1, le=1_000_000)
    # Cart writes of visitors who are not signed in, per client network.
    rate_limit_guest_cart_write_per_minute: int = Field(default=120, ge=1, le=1_000_000)
    rate_limit_registration_per_hour: int = Field(default=10, ge=1, le=100_000)
    rate_limit_search_per_minute: int = Field(default=60, ge=1, le=100_000)
    # Public media route (`/api/v1/media`), per client network; generous: pages load many images.
    rate_limit_media_per_minute: int = Field(default=600, ge=1, le=1_000_000)
    # Session revocation (SHOP-048), per signed-in user.
    rate_limit_session_write_per_minute: int = Field(default=30, ge=1, le=10_000)
    # Password reset requests (SHOP-057): per account address and per client network.
    rate_limit_password_reset_account_per_hour: int = Field(default=5, ge=1, le=100_000)
    rate_limit_password_reset_ip_per_hour: int = Field(default=20, ge=1, le=100_000)
    # AI assistant messages (SHOP-065, SHOP-067): per session, per client network (a guest cannot
    # reset the limit by rotating sessions) and one global ceiling per minute (cost abuse).
    rate_limit_assistant_per_session_per_hour: int = Field(default=30, ge=1, le=100_000)
    rate_limit_assistant_per_ip_per_hour: int = Field(default=120, ge=1, le=1_000_000)
    rate_limit_assistant_global_per_minute: int = Field(default=600, ge=1, le=1_000_000)
    # Sign-in lockouts double on every repeated limit hit up to this cap.
    rate_limit_backoff_max_seconds: int = Field(default=900, ge=60, le=86_400)
    # Peers whose X-Forwarded-For is believed (read by Uvicorn, see app.__main__).
    # Comma-separated IPs or CIDR ranges; `*` (trust everyone) is refused.
    forwarded_allow_ips: str = "127.0.0.1"

    @field_validator("forwarded_allow_ips")
    @classmethod
    def _valid_trusted_proxies(cls, value: str) -> str:
        entries = [entry.strip() for entry in value.split(",") if entry.strip()]
        if not entries:
            raise ValueError("FORWARDED_ALLOW_IPS must list at least one address")
        for entry in entries:
            try:
                ip_network(entry, strict=False)
            except ValueError:
                raise ValueError(
                    "FORWARDED_ALLOW_IPS entries must be IP addresses or CIDR ranges"
                ) from None
        return ",".join(entries)
