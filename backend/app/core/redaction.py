"""Key-based redaction of sensitive values for log output (SECURITY section 14), plus
free-text redaction of personal data and typed secrets for AI input (ADR-0022, SHOP-082):
passwords, keys and tokens, emails, phone and card-like numbers, and (heuristically, see
`pii_patterns`) names after cue phrases, street addresses and postcodes, ID numbers, IBANs and
bank references, dates of birth and personal account or order references.

A value is replaced when its key's lower-cased name contains a sensitive
marker. Nested mappings, lists and tuples are redacted recursively.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from app.core import pii_patterns as pii
from app.core import secret_patterns as secrets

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
# a store or a log, and so are typed secrets (`secret_patterns`). The patterns favour
# over-redaction of contact data over leaking it.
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
    name: bool = False
    address: bool = False
    identity: bool = False  # ID numbers, IBANs and bank references, dates of birth, references
    secret: bool = False  # passwords, keys, tokens, PINs (`secret_patterns`)
    residual: bool = False  # signals that survive redaction (`pii_patterns.has_residual_signals`)

    @property
    def changed(self) -> bool:
        return (
            self.email
            or self.phone
            or self.card
            or self.name
            or self.address
            or self.identity
            or self.secret
        )


# "VX-1500-2024" is a model code: two capitals, then three or four digits and a year. Never
# after a word that announces a number to reach or identify someone.
MODEL_PREFIX = re.compile(r"(?<![A-Za-z])[A-Z]{2}-$")
MODEL_RUN = re.compile(r"\d{3,4}-20[0-3]\d")
CONTACT_CUE = re.compile(
    r"(?i)\b(?:phone|telephone|tel|call|fax|mobile|cell|sms|text|whatsapp|contact|reach|id"
    r"|number is)\b"
)


def _prefixed(match: re.Match[str]) -> str | None:
    """`_kind` of a digit run that may follow a two-letter prefix."""
    text, start = match.string, match.start()
    if MODEL_PREFIX.search(text, max(start - 4, 0), start) is None:
        return _kind(match.group())
    if CONTACT_CUE.search(text, max(start - 32, 0), start) is not None:
        return "phone" if sum(c.isdigit() for c in match.group()) >= MIN_PHONE_DIGITS else None
    return None if MODEL_RUN.fullmatch(match.group()) else _kind(match.group())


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
    found = {
        "email": False, "phone": False, "card": False,
        "name": False, "address": False, "identity": False, "secret": False,
    }  # fmt: skip

    def mask(kind: str, mask_text: str) -> Callable[[re.Match[str]], str]:
        def replace(_: re.Match[str]) -> str:
            found[kind] = True
            return mask_text

        return replace

    def digits(match: re.Match[str]) -> str:
        kind = _prefixed(match)
        if kind is None:
            return match.group()
        found[kind] = True
        return CARD_MASK if kind == "card" else PHONE_MASK

    # Secrets first: their digits and symbols would otherwise be read as something else.
    text, found["secret"] = pii.mask_all(text, secrets.PATTERNS, secrets.SECRET_MASK)
    text = EMAIL_PATTERN.sub(mask("email", EMAIL_MASK), text)
    # Structured identifiers first: their digit runs would otherwise be read as cards or phones.
    text, hit = pii.mask_iban(text)
    text, bank = pii.mask_all(text, pii.BANK_PATTERNS, pii.ACCOUNT_MASK)
    text, ids = pii.mask_all(text, pii.ID_PATTERNS, pii.ID_MASK)
    text, born = pii.mask_all(text, pii.DOB_PATTERNS, pii.DOB_MASK)
    text, refs = pii.mask_all(text, (pii.REFERENCE_PATTERN,), pii.REFERENCE_MASK)
    found["identity"] = hit or bank or ids or born or refs
    text, found["address"] = pii.mask_all(text, pii.ADDRESS_PATTERNS, pii.ADDRESS_MASK)
    text, found["name"] = pii.mask_names(text)
    text = CARD_PATTERN.sub(mask("card", CARD_MASK), text)  # before phones: longer digit runs
    text = PHONE_PATTERN.sub(digits, text)
    return RedactedText(text, **found, residual=pii.has_residual_signals(text))
