"""Security event logging (NFR-SEC-019, SECURITY section 14).

Events go through the `app.security` logger as structured records. Callers
pass only non-sensitive references: never passwords, tokens, session IDs or
raw email addresses. Use `account_ref` for an account identifier.
"""

from __future__ import annotations

import hashlib
import logging

security_logger = logging.getLogger("app.security")
REF_LENGTH = 12


def account_ref(normalized_email: str) -> str:
    """Short, non-reversible-at-a-glance reference for correlating events of one account."""
    return hashlib.sha256(normalized_email.encode()).hexdigest()[:REF_LENGTH]


def security_event(
    event: str, *, level: int = logging.WARNING, **fields: str | int | bool | None
) -> None:
    """Log one security event (`event` is a stable snake_case name)."""
    security_logger.log(level, event, extra={"security_event": event, **fields})
