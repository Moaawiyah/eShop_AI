"""Email normalization and format validation (no external validator dependency)."""

from __future__ import annotations

import re
import unicodedata

MAX_EMAIL_LENGTH = 254
# One "@", no whitespace, a dot in the domain. Deliverability is not checked:
# there is no real email delivery in this project (PRD scope).
_EMAIL = re.compile(r"[^@\s]{1,64}@[^@\s.]+(\.[^@\s.]+)+")


def normalize_email(value: str) -> str:
    """Trimmed, NFKC-normalized, lower-cased email; raises `ValueError` when malformed."""
    email = unicodedata.normalize("NFKC", value).strip().lower()
    if len(email) > MAX_EMAIL_LENGTH or not _EMAIL.fullmatch(email):
        raise ValueError("invalid email address")
    return email
