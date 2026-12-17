"""Log pseudonymisation settings (SHOP-082 finding L-3)."""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class LogSettings(BaseSettings):
    # Server-side HMAC key for `account_ref` in security events. Required in staging and
    # production (`openssl rand -hex 32`); unset locally, a per-process random key is used, so
    # refs do not correlate across restarts. Rotating it changes every ref from then on.
    log_pseudonym_key: SecretStr = SecretStr("")
