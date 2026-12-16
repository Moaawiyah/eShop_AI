"""Row values written by the demo seeder (SHOP-025); pure functions, no database access."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.modules.catalog.demo_models import AttributeDef, ProductDef
from app.modules.catalog.domain import AttributeType, SpecValue

DEMO_SOURCE = "demo"
DEMO_SYNCED_AT = datetime(2026, 12, 1, tzinfo=UTC)
IMAGE_LICENSE = "CC0-1.0"
IMAGE_ATTRIBUTION = "eShop_AI synthetic placeholder image"
REVIEW_COLUMNS = (
    "product_id",
    "author_display_name",
    "rating",
    "title",
    "body",
    "is_demo",
    "created_at",
)


def _midnight(product: ProductDef) -> datetime:
    released = product.released_on
    return datetime(released.year, released.month, released.day, tzinfo=UTC)


def rating_aggregate(product: ProductDef) -> tuple[int, Decimal | None]:
    count = len(product.reviews)
    if not count:
        return 0, None
    average = Decimal(sum(r.rating for r in product.reviews)) / count
    return count, average.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def product_values(
    product: ProductDef, category_ids: dict[str, int], brand_id: int
) -> dict[str, Any]:
    count, average = rating_aggregate(product)
    return {
        "sku": product.sku,
        "slug": product.slug,
        "category_id": category_ids[product.category_slug],
        "brand_id": brand_id,
        "name": product.name,
        "description": product.description,
        "mpn": product.mpn,
        "gtin": product.gtin,
        "price_cents": product.price_cents,
        "list_price_cents": product.list_price_cents,
        "status": product.status.value,
        "source": DEMO_SOURCE,
        "external_id": product.external_id,
        "last_synced_at": DEMO_SYNCED_AT,
        "rating_average": average,
        "rating_count": count,
        "created_at": _midnight(product),
        "updated_at": _midnight(product),
    }


def spec_values(
    product_id: int, attribute_id: int, attribute: AttributeDef, value: SpecValue
) -> dict[str, Any]:
    kind = attribute.data_type
    return {
        "product_id": product_id,
        "attribute_id": attribute_id,
        "value_numeric": value if kind is AttributeType.NUMERIC else None,
        "value_text": value if kind is AttributeType.TEXT else None,
        "value_bool": value if kind is AttributeType.BOOLEAN else None,
    }


def image_values(product_id: int, product: ProductDef) -> dict[str, Any]:
    top_level = product.category.split("/", 1)[0]
    return {
        "product_id": product_id,
        "position": 0,
        "storage_key": f"demo/placeholders/{top_level}.svg",
        "source_url": None,
        "license": IMAGE_LICENSE,
        "attribution": IMAGE_ATTRIBUTION,
        "alt_text": product.name,
    }


def review_values(product_id: int, product: ProductDef, number: int) -> dict[str, Any]:
    review = product.reviews[number - 1]
    return {
        "product_id": product_id,
        "source": DEMO_SOURCE,
        "external_id": f"{product.external_id}-r{number}",
        "author_display_name": review.author,
        "rating": review.rating,
        "title": review.title,
        "body": review.body,
        "is_demo": True,
        "created_at": _midnight(product) + timedelta(days=number, hours=12),
    }
