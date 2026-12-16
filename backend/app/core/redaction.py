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
# 13 to 19 digits, each pair separated by up to three whitespace, dot, dash, underscore or slash
# characters (repeated separators included).
CARD_PATTERN = re.compile(r"(?<![\w$])\d(?:[\s.\-_/()]{0,3}\d){12,18}(?!\w)")
# Any run of digits with separators (candidate phone number); `_kind` decides.
PHONE_PATTERN = re.compile(r"(?<![\w$.,])\+?\(?\d(?:[\d\s().\-/_]*\d)?(?!\w|\.\d)")
MIN_PHONE_DIGITS, MIN_BARE_PHONE_DIGITS, MIN_CARD_DIGITS = 7, 10, 13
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


def _kind(run: str) -> str | None:
    """`"card"`, `"phone"` or None for a digit run. Fail closed: 13 or more digits are a card;
    7 or more digits with any separator (10 or more without) are a phone number, whatever
    follows them. Quantities such as `16 GB 512 GB` are not runs (letters break them); prices are
    read from the unredacted text before this runs."""
    digits = sum(c.isdigit() for c in run)
    if digits >= MIN_CARD_DIGITS:
        return "card"
    separated = any(not c.isdigit() and c != "+" for c in run.strip("+( "))
    return "phone" if digits >= (MIN_PHONE_DIGITS if separated else MIN_BARE_PHONE_DIGITS) else None


def redact_text(text: str) -> RedactedText:
    """Mask emails, card-like numbers (13 to 19 digits) and phone-like digit runs in free text.
    Amounts the shopper typed ("$1,500", "1500 dollars") are not masked; read budgets from the
    unredacted text anyway (`modules.ai.service` does)."""
    found = {"email": False, "phone": False, "card": False}

    def mask(kind: str, mask_text: str) -> Callable[[re.Match[str]], str]:
        def replace(_: re.Match[str]) -> str:
            found[kind] = True
            return mask_text

        return replace

    def digits(match: re.Match[str]) -> str:
        kind = _kind(match.group())
        if kind is None:
            return match.group()
        found[kind] = True
        return CARD_MASK if kind == "card" else PHONE_MASK

    text = EMAIL_PATTERN.sub(mask("email", EMAIL_MASK), text)
    text = CARD_PATTERN.sub(mask("card", CARD_MASK), text)  # before phones: longer digit runs
    text = PHONE_PATTERN.sub(digits, text)
    return RedactedText(text, **found)
