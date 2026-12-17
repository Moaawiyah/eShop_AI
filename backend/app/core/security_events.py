"""Security event logging (NFR-SEC-019, SECURITY section 14).

Events go through the `app.security` logger as structured records. Callers
pass only non-sensitive references: never passwords, tokens, session IDs or
raw email addresses. Use `account_ref` for an account identifier.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets

from app.core.settings import get_settings

security_logger = logging.getLogger("app.security")
REF_LENGTH = 12


# Used when LOG_PSEUDONYM_KEY is unset (local and test only): refs then differ per process.
_PROCESS_KEY = secrets.token_bytes(32)


def account_ref(normalized_email: str) -> str:
    """Keyed (HMAC-SHA256) short reference for correlating events of one account.

    Without the server-side key a log reader cannot confirm a guessed email address.
    """
    configured = get_settings().log_pseudonym_key.get_secret_value()
    return pseudonym(normalized_email, configured.encode() if configured else _PROCESS_KEY)


def pseudonym(value: str, key: bytes) -> str:
    return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()[:REF_LENGTH]


def security_event(
    event: str, *, level: int = logging.WARNING, **fields: str | int | bool | None
) -> None:
    """Log one security event (`event` is a stable snake_case name)."""
    security_logger.log(level, event, extra={"security_event": event, **fields})
