"""Verified manifest -> the documented import file (`products` JSON, SHOP-055, SHOP-128).

The existing pipeline does the rest: row validation, GTIN check digits, duplicates, idempotent
upsert. Records are `active`: a missing photograph shows the labelled placeholder (ADR-0029).
"""

from __future__ import annotations

import hashlib
from decimal import Decimal
from typing import Any

from app.integrations.product_data.realworld.licences import attribution
from app.integrations.product_data.realworld.manifest import Fact, Manifest, VerifiedProduct
from app.integrations.product_data.realworld.simulation import (
    simulated_price_cents,
    simulated_tier,
)


def _cell(fact: Fact) -> str | int | bool:
    """Decimals travel as text so no value ever passes through a float."""
    value = fact.value
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else str(value)
    return value


def short_sku(external_id: str) -> str:
    """A stable store SKU; it also ends the product's address, so it is kept short."""
    return f"RW-{hashlib.sha256(external_id.encode()).hexdigest()[:8].upper()}"


def _tier(product: VerifiedProduct) -> int:
    facts = {key: fact.value for key, fact in product.specs.items()}
    return product.price_tier or simulated_tier(product.category, facts)


def import_row(product: VerifiedProduct) -> dict[str, Any]:
    row: dict[str, Any] = {
        "external_id": product.external_id,
        "sku": short_sku(product.external_id),
        "name": product.name,
        "brand": product.brand,
        "category": product.category,
        "price_cents": simulated_price_cents(product.external_id, product.category, _tier(product)),
        "description": product.description,
        "mpn": product.mpn,
        "gtin": product.gtin,
        "status": "active",
        "source_name": product.source.name,
        "source_url": product.source.url,
        "verified_on": product.source.verified_on.isoformat(),
    }
    for key, fact in product.specs.items():
        row[f"spec.{key}"] = _cell(fact)
        row[f"spec_source.{key}"] = fact.source_url
    photo = product.photograph
    if photo is not None:
        row |= {
            "image_url": photo.url,
            "image_license": photo.license,
            "image_attribution": attribution(photo.author, photo.license),
            "image_alt": f"Photograph of the {product.name}"[:200],
            "image_source_url": photo.page_url,
        }
    return {key: value for key, value in row.items() if value is not None}


def import_document(manifest: Manifest) -> dict[str, Any]:
    return {"products": [import_row(product) for product in manifest.products]}
