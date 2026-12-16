"""Notification, local mail catcher and password reset settings (SHOP-057, ADR-0019).

Email is disabled unless `MAIL_CATCHER_HOST` is set, and that host can only be a local
catcher: loopback, a single-label service name (Compose) or a private address (never link-local or a
cloud metadata address). There is no
SMTP credential or TLS setting on purpose: this cannot be pointed at a real relay.
"""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings

METADATA_ADDRESSES = frozenset(
    ipaddress.ip_address(a) for a in ("169.254.169.254", "169.254.170.2", "fd00:ec2::254")
)
SERVICE_NAME = r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"


def is_local_mail_host(host: str) -> bool:
    """True for loopback, private addresses, `localhost` and single-label service names."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host == "localhost" or re.fullmatch(SERVICE_NAME, host) is not None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address.is_link_local or address in METADATA_ADDRESSES:  # 169.254/16, fe80::/10, IMDS
        return False
    return address.is_loopback or address.is_private


class NotificationSettings(BaseSettings):
    mail_catcher_host: str = ""  # empty: the email channel is off
    mail_catcher_port: int = Field(default=1025, ge=1, le=65535)
    mail_from_address: str = Field(default="no-reply@eshop.local", min_length=3, max_length=254)
    mail_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    # Fernet keys (comma-separated; the first encrypts). Seals one-time secrets (reset links)
    # held by a queued email until it is sent. Unset: such emails cannot be created.
    notification_encryption_key: SecretStr = SecretStr("")
    # Notifications older than this are not sent any more (their sealed data is dropped).
    notification_max_age_seconds: int = Field(default=3600, ge=60, le=86_400)
    # Public base URL of the storefront, used for links in emails.
    app_public_url: str = "http://localhost:3000"
    password_reset_ttl_minutes: int = Field(default=30, ge=5, le=1440)
    # Every reset request takes at least this long (hides account existence; 0 in tests).
    password_reset_min_response_ms: int = Field(default=300, ge=0, le=5000)

    @field_validator("mail_catcher_host")
    @classmethod
    def _local_mail_host_only(cls, value: str) -> str:
        host = value.strip().lower()
        if host and not is_local_mail_host(host):
            raise ValueError(
                "MAIL_CATCHER_HOST must be loopback, a private address or a service name"
            )
        return host

    @field_validator("app_public_url")
    @classmethod
    def _bare_public_url(cls, value: str) -> str:
        url = value.strip().rstrip("/")
        parts = urlsplit(url)
        if (
            parts.username is not None
            or parts.password is not None
            or parts.scheme not in ("http", "https")
            or not parts.netloc
            or url != (f"{parts.scheme}://{parts.netloc}")
        ):
            raise ValueError("APP_PUBLIC_URL must be a bare origin (scheme://host[:port])")
        return url

    @model_validator(mode="after")
    def _key_is_usable(self) -> NotificationSettings:
        for key in self.notification_keys:
            try:
                Fernet(key)
            except ValueError:
                raise ValueError(
                    "NOTIFICATION_ENCRYPTION_KEY must hold Fernet keys (urlsafe base64, 32 bytes)"
                ) from None
        return self

    @property
    def notification_keys(self) -> list[str]:
        raw = self.notification_encryption_key.get_secret_value()
        return [key.strip() for key in raw.split(",") if key.strip()]

    @property
    def email_enabled(self) -> bool:
        return bool(self.mail_catcher_host)
