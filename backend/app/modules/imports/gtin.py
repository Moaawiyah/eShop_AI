"""GTIN validation (FR-IMP-008, AC-023): GTIN-8, UPC-A (12), EAN-13 and GTIN-14 check digits."""

from __future__ import annotations

GTIN_LENGTHS = (8, 12, 13, 14)


def gtin_check_digit(body: str) -> int:
    """The check digit for the digits of `body` (the GTIN without its last digit)."""
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10


def is_valid_gtin(value: str) -> bool:
    """True for 8, 12, 13 or 14 ASCII digits whose last digit is the correct check digit."""
    if len(value) not in GTIN_LENGTHS or not (value.isascii() and value.isdigit()):
        return False
    return gtin_check_digit(value[:-1]) == int(value[-1])
