"""Catalog domain validation (SHOP-024)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.modules.catalog.domain import (
    MAX_PRICE_CENTS,
    AttributeType,
    CatalogValidationError,
    build_search_text,
    format_spec_value,
    validate_attribute_key,
    validate_price_cents,
    validate_prices,
    validate_sku,
    validate_slug,
    validate_spec_value,
)


@pytest.mark.parametrize("value", ["laptops", "gaming-laptops", "a1-b2", "x" * 80])
def test_valid_slugs(value: str) -> None:
    assert validate_slug(value) == value


@pytest.mark.parametrize("value", ["", "Laptops", "a--b", "-a", "a-", "a b", "a_b", "x" * 81])
def test_invalid_slugs(value: str) -> None:
    with pytest.raises(CatalogValidationError, match="kebab-case"):
        validate_slug(value)


def test_sku_and_attribute_key_formats() -> None:
    assert validate_sku("LC-GL-0001") == "LC-GL-0001"
    assert validate_attribute_key("ram_gb") == "ram_gb"
    for bad in ("lc-gl-1", "LC_GL", "LC--1", ""):
        with pytest.raises(CatalogValidationError):
            validate_sku(bad)
    for bad in ("RAM", "1ram", "ram-gb", "r" * 41):
        with pytest.raises(CatalogValidationError):
            validate_attribute_key(bad)


@pytest.mark.parametrize("value", [0, 1, 129999, MAX_PRICE_CENTS])
def test_valid_prices(value: int) -> None:
    assert validate_price_cents(value) == value


@pytest.mark.parametrize("value", [-1, MAX_PRICE_CENTS + 1, 12.5, 100.0, True, "100", None])
def test_invalid_prices_never_accept_floats_or_booleans(value: object) -> None:
    with pytest.raises(CatalogValidationError, match="price_cents"):
        validate_price_cents(value)


def test_list_price_must_not_be_below_price() -> None:
    assert validate_prices(1000, None) == (1000, None)
    assert validate_prices(1000, 1000) == (1000, 1000)
    assert validate_prices(1000, 1500) == (1000, 1500)
    with pytest.raises(CatalogValidationError, match="list_price_cents"):
        validate_prices(1000, 999)


@pytest.mark.parametrize(
    ("data_type", "value", "expected"),
    [
        (AttributeType.NUMERIC, 16, Decimal("16")),
        (AttributeType.NUMERIC, 15.6, Decimal("15.6")),
        (AttributeType.NUMERIC, Decimal("0.0004"), Decimal("0")),
        (AttributeType.TEXT, "  OLED ", "OLED"),
        (AttributeType.BOOLEAN, False, False),
    ],
)
def test_spec_values_are_converted(
    data_type: AttributeType, value: object, expected: object
) -> None:
    assert validate_spec_value(data_type, value) == expected


@pytest.mark.parametrize(
    ("data_type", "value"),
    [
        (AttributeType.NUMERIC, True),
        (AttributeType.NUMERIC, "16"),
        (AttributeType.NUMERIC, -1),
        (AttributeType.NUMERIC, float("nan")),
        (AttributeType.NUMERIC, float("inf")),
        (AttributeType.NUMERIC, 10**12),
        (AttributeType.TEXT, 3),
        (AttributeType.TEXT, "   "),
        (AttributeType.TEXT, "x" * 81),
        (AttributeType.BOOLEAN, 1),
        (AttributeType.BOOLEAN, "true"),
    ],
)
def test_spec_values_of_the_wrong_type_are_rejected(
    data_type: AttributeType, value: object
) -> None:
    with pytest.raises(CatalogValidationError, match=data_type.value):
        validate_spec_value(data_type, value)


def test_format_spec_value() -> None:
    assert format_spec_value(Decimal("16.000"), "GB") == "16 GB"
    assert format_spec_value(Decimal("15.600"), "in") == "15.6 in"
    assert format_spec_value(Decimal("1E+3"), None) == "1000"
    assert format_spec_value("OLED", None) == "OLED"
    assert (format_spec_value(True, None), format_spec_value(False, "x")) == ("yes", "no")


def test_build_search_text_joins_and_limits() -> None:
    text = build_search_text("Strider  15", "Vexel", "LC-1", None, ["16 GB", " ", "OLED"])
    assert text == "Strider 15 Vexel LC-1 16 GB OLED"
    assert len(build_search_text("x" * 2000, "b", "s", "m", [])) == 1000
