"""Security event logging (NFR-SEC-019, SECURITY section 14).

Events go through the `app.security` logger as structured records. Callers
pass only non-sensitive references: never passwords, tokens, session IDs or
raw email addresses. Use `account_ref` for an account identifier.

Inside `collect_security_events` (every HTTP request) the events are also kept in memory, so
that selected ones can be queued for the audit log (FR-PLAT-011, `app.api.security_audit`).
`account_id` and `account_email` say whose account it was; they are never logged, and the email
(used only when the request never looked the account up) is never stored.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from app.core.settings import get_settings

security_logger = logging.getLogger("app.security")
REF_LENGTH = 12
MAX_COLLECTED = 8  # per request

Field = str | int | bool | None


@dataclass(frozen=True, slots=True)
class CollectedEvent:
    name: str
    fields: Mapping[str, Field]
    account_email: str | None = field(default=None, repr=False)
    account_id: int | None = None


_collected: ContextVar[list[CollectedEvent] | None] = ContextVar("security_events", default=None)


@contextmanager
def collect_security_events() -> Iterator[list[CollectedEvent]]:
    events: list[CollectedEvent] = []
    token = _collected.set(events)
    try:
        yield events
    finally:
        _collected.reset(token)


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
    event: str,
    *,
    level: int = logging.WARNING,
    account_email: str | None = None,
    account_id: int | None = None,
    **fields: Field,
) -> None:
    """Log one security event (`event` is a stable snake_case name)."""
    security_logger.log(level, event, extra={"security_event": event, **fields})
    collected = _collected.get()
    if collected is not None and len(collected) < MAX_COLLECTED:
        collected.append(CollectedEvent(event, fields, account_email, account_id))
