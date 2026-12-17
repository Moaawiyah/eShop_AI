"""Log pseudonymisation settings (SHOP-082 finding L-3)."""

from __future__ import annotations

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings

from app.core.secret_strength import secret_problem


class LogSettings(BaseSettings):
    # Server-side HMAC key for `account_ref` in security events. Required in staging and
    # production (`openssl rand -hex 32`); unset locally, a per-process random key is used, so
    # refs do not correlate across restarts. Rotating it changes every ref from then on.
    log_pseudonym_key: SecretStr = SecretStr("")

    @field_validator("log_pseudonym_key")
    @classmethod
    def _key_is_strong(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        problem = secret_problem(raw) if raw else None
        if problem:
            raise ValueError(f"LOG_PSEUDONYM_KEY {problem}")
        return value
