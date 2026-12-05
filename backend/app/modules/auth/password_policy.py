"""Password policy (NFR-SEC-002, SECURITY section 5): pure domain rules.

12 to 128 characters after NFKC normalization, no composition rules, no
common or breached password (bundled offline list), not equal to the email.
"""

from __future__ import annotations

import unicodedata
from enum import StrEnum
from functools import cache
from pathlib import Path

MIN_LENGTH = 12
MAX_LENGTH = 128
COMMON_PASSWORDS_FILE = Path(__file__).parent / "data" / "common_passwords.txt"


class PolicyViolation(StrEnum):
    TOO_SHORT = "too_short"
    TOO_LONG = "too_long"
    COMMON = "common"
    SAME_AS_EMAIL = "same_as_email"


VIOLATION_MESSAGES = {
    PolicyViolation.TOO_SHORT: f"The password must have at least {MIN_LENGTH} characters.",
    PolicyViolation.TOO_LONG: f"The password must have at most {MAX_LENGTH} characters.",
    PolicyViolation.COMMON: "The password is too common. Choose a less predictable one.",
    PolicyViolation.SAME_AS_EMAIL: "The password must not be the same as the email address.",
}


def normalize_password(password: str) -> str:
    """NFKC, so visually identical inputs hash identically; never truncates."""
    return unicodedata.normalize("NFKC", password)


@cache
def common_passwords() -> frozenset[str]:
    """Case-folded list of common passwords; header lines start with `# `."""
    lines = COMMON_PASSWORDS_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(line for line in lines if line and not line.startswith("# "))


def check_password(password: str, *, email: str) -> PolicyViolation | None:
    """The first violated rule, or None. `email` is the normalized email."""
    normalized = normalize_password(password)
    if len(normalized) < MIN_LENGTH:
        return PolicyViolation.TOO_SHORT
    if len(normalized) > MAX_LENGTH:
        return PolicyViolation.TOO_LONG
    folded = normalized.casefold()
    if folded == email.casefold():
        return PolicyViolation.SAME_AS_EMAIL
    if folded in common_passwords():
        return PolicyViolation.COMMON
    return None
