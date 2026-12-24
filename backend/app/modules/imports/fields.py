"""Coercion of one untrusted cell to a bounded text or integer (FR-IMP-004)."""

from __future__ import annotations

import re
from collections.abc import Mapping

from app.integrations.product_data.models import JsonScalar

Cell = JsonScalar | list[JsonScalar]
DIGITS = re.compile(r"[0-9]{1,12}")


class CellError(ValueError):
    """The cell is unusable; the message is a fixed text, never the cell content."""


def storable(value: Cell) -> bool:
    """False for text PostgreSQL cannot keep: NUL, or half of a surrogate pair (from JSON)."""
    if isinstance(value, list):
        return all(storable(item) for item in value)
    if not isinstance(value, str):
        return True
    return "\x00" not in value and not any("\ud800" <= c <= "\udfff" for c in value)


def printable(text: str) -> str:
    """A column name that is safe to store and to return."""
    return "".join(c if storable(c) else "?" for c in text)[:100]


def clean_text(
    values: Mapping[str, Cell], field: str, *, limit: int, multiline: bool = False
) -> str | None:
    """The stripped text of `field`; None when absent or empty. Numbers become text only for
    identifier-like fields (callers pass them through `identifier`)."""
    value = values.get(field)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise CellError(f"{field} must be text")
    text = value.strip()
    if not text:
        return None
    if len(text) > limit:
        raise CellError(f"{field} is longer than {limit} characters")
    allowed = ("\n", "\r", "\t") if multiline else ()
    if any(ord(c) < 32 and c not in allowed for c in text):
        raise CellError(f"{field} contains control characters")
    return text


def identifier(values: Mapping[str, Cell], field: str, *, limit: int) -> str | None:
    """Like `clean_text`, but a JSON integer is accepted and read as its digits."""
    value = values.get(field)
    if isinstance(value, int) and not isinstance(value, bool):
        return clean_text({field: str(value)}, field, limit=limit)
    return clean_text(values, field, limit=limit)


def price_cents(values: Mapping[str, Cell]) -> int:
    """Non-negative integer cents: a JSON integer or a CSV string of digits (no decimals)."""
    value = values.get("price_cents")
    if isinstance(value, str):
        value = value.strip()
        if not value:
            raise CellError("price_cents is required")
        if not DIGITS.fullmatch(value):
            raise CellError("price_cents must be a whole number of cents")
        value = int(value)
    if value is None:
        raise CellError("price_cents is required")
    if not isinstance(value, int) or isinstance(value, bool):
        raise CellError("price_cents must be a whole number of cents")
    return value
