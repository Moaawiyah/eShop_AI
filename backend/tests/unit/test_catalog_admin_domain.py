"""Back-office catalog rules: image references, transitions, specifications, settings."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.settings import Settings
from app.modules.catalog.admin_domain import (
    can_transition,
    validate_image_reference,
    validate_specifications,
)
from app.modules.catalog.admin_schemas import ProductCreate
from app.modules.catalog.categories import AttributeRow
from app.modules.catalog.domain import CatalogValidationError, ProductStatus

HOSTS = {"images.example.com"}


@pytest.mark.parametrize(
    "url",
    [
        "/demo/placeholders/audio.svg",
        "/demo/a/b/c-1_2.webp",
        "https://images.example.com/a/b.jpg?w=200",
        "https://images.example.com:443/a.png",
    ],
)
def test_valid_image_references(url: str) -> None:
    key = validate_image_reference(url, HOSTS)
    assert key == (url if url.startswith("https") else url.lstrip("/"))


@pytest.mark.parametrize(
    "url",
    [
        "/demo/../etc/passwd.png",
        "/demo/./a.png",
        "/demo/a.exe",
        "/other/a.png",
        "demo/a.png",
        "//images.example.com/a.png",
        "http://images.example.com/a.png",
        "https://evil.example.com/a.png",
        "https://images.example.com.evil.com/a.png",
        "https://images.example.com@evil.com/a.png",
        "https://user:pw@images.example.com/a.png",
        "https://images.example.com:8443/a.png",
        "https://images.example.com\\@evil.com/a.png",
        "https://images.example.com/a.png#frag",
        "https://127.0.0.1/a.png",
        "https://[::1]/a.png",
        "https://169.254.169.254/latest",
        "https://localhost/a.png",
        "https://images.example.com/a b.png",
        "https://images.example.com/a\n.png",
        " https://images.example.com/a.png",
        "https://images.example.com:abc/a.png",
        "https://ïmages.example.com/a.png",
        "javascript:alert(1)",
        "data:image/png;base64,AAAA",
        "file:///etc/passwd",
        "https://images.example.com/" + "a" * 600,
        "",
    ],
)
def test_unsafe_image_references_are_rejected(url: str) -> None:
    with pytest.raises(CatalogValidationError):
        validate_image_reference(url, HOSTS)


def test_an_empty_allow_list_rejects_every_https_url() -> None:
    with pytest.raises(CatalogValidationError):
        validate_image_reference("https://images.example.com/a.png", set())


def test_status_transitions() -> None:
    allowed = {
        (ProductStatus.DRAFT, ProductStatus.ACTIVE),
        (ProductStatus.ACTIVE, ProductStatus.ARCHIVED),
        (ProductStatus.ARCHIVED, ProductStatus.DRAFT),
        (ProductStatus.ARCHIVED, ProductStatus.ACTIVE),
    }
    for current in ProductStatus:
        for target in ProductStatus:
            assert can_transition(current, target) == ((current, target) in allowed)


def attribute(key: str, data_type: str, *, required: bool = False) -> AttributeRow:
    return AttributeRow(1, 1, key, key, data_type, None, True, True, 0, required)


SCHEMA = [
    attribute("ram_gb", "numeric", required=True),
    attribute("panel", "text"),
    attribute("touch", "boolean"),
]


def check(values: dict[str, Any], *, require: bool = True) -> dict[str, Any]:
    return validate_specifications(values, SCHEMA, require_all_required=require)


def test_specifications_are_converted_to_the_attribute_types() -> None:
    assert check({"ram_gb": 16, "panel": " OLED ", "touch": True}) == {
        "ram_gb": Decimal("16"),
        "panel": "OLED",
        "touch": True,
    }


@pytest.mark.parametrize(
    "values",
    [
        {"ram_gb": 16, "color": "red"},  # unknown attribute
        {"ram_gb": "16"},  # wrong type
        {"ram_gb": True},
        {"ram_gb": -1},  # out of range
        {"ram_gb": 1e12},
        {"ram_gb": 8, "panel": 5},
        {"ram_gb": 8, "panel": ""},
        {"ram_gb": 8, "touch": "yes"},
    ],
)
def test_invalid_specifications_are_rejected(values: dict[str, Any]) -> None:
    with pytest.raises(CatalogValidationError):
        check(values)


def test_missing_required_attributes_are_rejected_only_when_required() -> None:
    with pytest.raises(CatalogValidationError, match="missing required"):
        check({"panel": "OLED"})
    assert check({"panel": "OLED"}, require=False) == {"panel": "OLED"}


def product(**over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "sku": "SKU-1",
        "slug": "widget",
        "name": "Widget",
        "brand": "Acme",
        "category_id": 1,
        "price_cents": 1999,
    }
    return {**body, **over}


@pytest.mark.parametrize(
    "over",
    [
        {"price_cents": 19.99},
        {"price_cents": 20.0},
        {"price_cents": "1999"},
        {"price_cents": True},
        {"price_cents": 0},
        {"price_cents": -5},
        {"price_cents": 100_000_001},
        {"list_price_cents": 1.5},
        {"unexpected": 1},
        {"specifications": {"a": [1]}},
        {"images": [{"url": "/demo/a.png", "alt_text": "", "attribution": "x"}]},
        {"images": [{"url": "/demo/a.png", "alt_text": "x"}]},
    ],
)
def test_product_payload_is_strict(over: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ProductCreate.model_validate(product(**over))


def test_a_valid_product_payload_parses() -> None:
    parsed = ProductCreate.model_validate(product(specifications={"a": 1, "b": "x", "c": True}))
    assert parsed.price_cents == 1999


def test_image_host_setting_is_normalized_and_validated() -> None:
    settings = Settings(_env_file=None, catalog_image_hosts=" Images.Example.com ,cdn.example.org,")  # type: ignore[arg-type]
    assert settings.catalog_image_hosts == ["images.example.com", "cdn.example.org"]
    assert Settings(_env_file=None).catalog_image_hosts == []
    for bad in (
        "127.0.0.1",
        "localhost",
        "https://x.example.com",
        "a b.example.com",
        "*.example.com",
    ):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, catalog_image_hosts=bad)  # type: ignore[arg-type]
