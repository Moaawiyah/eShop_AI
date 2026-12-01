"""Catalog domain rules: statuses, attribute types, prices and identifiers.

Pure functions without database or framework dependencies (backend rules);
the database repeats the essential rules as constraints (ARCHITECTURE 7.3).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from enum import StrEnum

SLUG_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SKU_PATTERN = re.compile(r"[A-Z0-9]+(?:-[A-Z0-9]+)*")
ATTRIBUTE_KEY_PATTERN = re.compile(r"[a-z][a-z0-9_]{0,39}")
MAX_PRICE_CENTS = 100_000_000  # $1,000,000.00; item prices fit in a PostgreSQL integer
NUMERIC_LIMIT = Decimal("999999999.999")  # numeric(12, 3)
SEARCH_TEXT_LIMIT = 1000

SpecValue = Decimal | str | bool


class CatalogValidationError(ValueError):
    """Invalid catalog data; the message names the field, never the raw input."""


class ProductStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"


class AttributeType(StrEnum):
    NUMERIC = "numeric"
    TEXT = "text"
    BOOLEAN = "boolean"


def validate_slug(value: str, field: str = "slug") -> str:
    if len(value) > 80 or not SLUG_PATTERN.fullmatch(value):
        raise CatalogValidationError(f"{field} must be lowercase kebab-case, at most 80 characters")
    return value


def validate_sku(value: str) -> str:
    if len(value) > 40 or not SKU_PATTERN.fullmatch(value):
        raise CatalogValidationError("sku must be uppercase letters and digits with hyphens")
    return value


def validate_attribute_key(value: str) -> str:
    if not ATTRIBUTE_KEY_PATTERN.fullmatch(value):
        raise CatalogValidationError("attribute key must be snake_case, at most 40 characters")
    return value


def validate_price_cents(value: object, field: str = "price_cents") -> int:
    """Integer USD cents (ADR-0005); floats and booleans are rejected."""
    if not isinstance(value, int) or isinstance(value, bool):
        raise CatalogValidationError(f"{field} must be an integer number of cents")
    if not 0 <= value <= MAX_PRICE_CENTS:
        raise CatalogValidationError(f"{field} must be between 0 and {MAX_PRICE_CENTS}")
    return value


def validate_prices(price_cents: object, list_price_cents: object | None) -> tuple[int, int | None]:
    price = validate_price_cents(price_cents)
    if list_price_cents is None:
        return price, None
    list_price = validate_price_cents(list_price_cents, "list_price_cents")
    if list_price < price:
        raise CatalogValidationError("list_price_cents must not be lower than price_cents")
    return price, list_price


def validate_spec_value(data_type: AttributeType, value: object) -> SpecValue:
    """Convert a specification value to its attribute's type or raise."""
    if data_type is AttributeType.BOOLEAN:
        if isinstance(value, bool):
            return value
    elif data_type is AttributeType.TEXT:
        if isinstance(value, str) and 1 <= len(value.strip()) <= 80:
            return value.strip()
    elif isinstance(value, int | float | Decimal) and not isinstance(value, bool):
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            number = Decimal("NaN")
        if number.is_finite() and 0 <= number <= NUMERIC_LIMIT:
            return number.quantize(Decimal("0.001")).normalize()
    raise CatalogValidationError(f"specification value must be of type {data_type.value}")


def format_spec_value(value: SpecValue, unit: str | None) -> str:
    """Human-readable value, e.g. `16 GB`, `15.6 in`, `OLED`, `yes`."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    text = format(value.normalize(), "f") if isinstance(value, Decimal) else value
    return f"{text} {unit}" if unit else text


def build_search_text(
    name: str, brand: str, sku: str, mpn: str | None, key_specs: Iterable[str]
) -> str:
    """Denormalized text for keyword search (ADR-0011): name, brand, identifiers and
    key specification values (text values and numbers with units)."""
    parts = [name, brand, sku, mpn or "", *key_specs]
    text = " ".join(" ".join(part.split()) for part in parts if part and part.strip())
    return text[:SEARCH_TEXT_LIMIT]
