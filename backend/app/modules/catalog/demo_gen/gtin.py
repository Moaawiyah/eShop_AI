"""GTIN helpers of the demo dataset (SHOP-063). The import module owns the import-time check;
the catalog module may not depend on it, so the dataset carries this small copy."""

from __future__ import annotations

GTIN_LENGTHS = (8, 12, 13, 14)


def check_digit(body: str) -> int:
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10


def is_valid_gtin(value: str) -> bool:
    ok = len(value) in GTIN_LENGTHS and value.isascii() and value.isdigit()
    return ok and check_digit(value[:-1]) == int(value[-1])


def restricted_gtin13(number: int) -> str:
    """EAN-13 in the restricted-circulation range (prefix 29), so it is no real product's code."""
    body = f"29{number:010d}"
    return body + str(check_digit(body))
