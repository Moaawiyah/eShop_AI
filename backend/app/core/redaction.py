"""Key-based redaction of sensitive values for log output (SECURITY section 14), plus
free-text redaction of emails, phone and card-like numbers for AI input (ADR-0022).

A value is replaced when its key's lower-cased name contains a sensitive
marker. Nested mappings, lists and tuples are redacted recursively.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

REDACTED = "[REDACTED]"
SENSITIVE_MARKERS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "cookie",
    "session",
    "csrf",
    "api_key",
    "apikey",
    "credential",
    "hash",
    "totp",
    "recovery",
    "private_key",
)


def is_sensitive(key: str) -> bool:
    lowered = key.lower()
    return any(marker in lowered for marker in SENSITIVE_MARKERS)


def redact(value: Any) -> Any:
    """Redact sensitive keys in (nested) mappings and lists."""
    if isinstance(value, Mapping):
        return {str(k): REDACTED if is_sensitive(str(k)) else redact(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact(item) for item in value]
    return value


# --- Free-text redaction (ADR-0022): personal data is removed before text reaches a model,
# a store or a log. The patterns favour over-redaction of contact data over leaking it.
EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
CARD_PATTERN = re.compile(r"(?<![\w$])(?:\d[ -]?){12,18}\d(?!\w)")  # 13 to 19 digits
PHONE_PATTERN = re.compile(
    r"(?<![\w$.,])(?:\+\d{1,3}[ .-]?)?(?:\(\d{2,4}\)|\d{2,4})"
    r"[ .-]?\d{3,4}[ .-]?\d{3,4}(?![\w,]|\.\d)"
)
EMAIL_MASK, PHONE_MASK, CARD_MASK = "[email]", "[phone]", "[card]"


@dataclass(frozen=True, slots=True)
class RedactedText:
    text: str
    email: bool = False
    phone: bool = False
    card: bool = False

    @property
    def changed(self) -> bool:
        return self.email or self.phone or self.card


def redact_text(text: str) -> RedactedText:
    """Mask emails, card-like numbers (13 to 19 digits) and phone numbers in free text."""
    found = {"email": False, "phone": False, "card": False}

    def mask(kind: str, mask_text: str) -> Callable[[re.Match[str]], str]:
        def replace(_: re.Match[str]) -> str:
            found[kind] = True
            return mask_text

        return replace

    text = EMAIL_PATTERN.sub(mask("email", EMAIL_MASK), text)
    text = CARD_PATTERN.sub(mask("card", CARD_MASK), text)  # before phones: longer digit runs
    text = PHONE_PATTERN.sub(mask("phone", PHONE_MASK), text)
    return RedactedText(text, **found)
