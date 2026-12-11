"""Server-side masking of personal fields for back-office lists (SECURITY 7.4).

The mask keeps the first character and a fixed run of asterisks, so it never reveals the
length of the hidden part. Masking happens before a value leaves the users module.
"""

from __future__ import annotations

MASK = "***"


def mask_email(email: str) -> str:
    """`john@example.test` becomes `j***@example.test` (the domain stays readable)."""
    local, separator, domain = email.rpartition("@")
    if not separator or not local:
        return MASK
    return f"{local[0]}{MASK}@{domain}"


def mask_name(name: str) -> str:
    """`Ada Lovelace` becomes `A*** L***`."""
    words = [f"{word[0]}{MASK}" for word in name.split()]
    return " ".join(words) if words else MASK
