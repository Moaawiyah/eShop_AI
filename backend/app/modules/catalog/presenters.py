"""Map ORM rows to API models. Only public fields are copied: stock counts,
internal IDs and source metadata never reach responses (FR-CAT-010)."""

from __future__ import annotations

from app.modules.catalog.categories import CategoryRow
from app.modules.catalog.domain import format_spec_value
from app.modules.catalog.models import CategoryAttribute, Product, ProductImage, ProductReview
from app.modules.catalog.models import ProductSpec as SpecModel
from app.modules.catalog.repository import ProductRow
from app.modules.catalog.schemas import (
    BrandRef,
    CategoryRef,
    DataSource,
    Image,
    ProductSummary,
    RatingSummary,
    Review,
    Specification,
)


def category_ref(row: CategoryRow) -> CategoryRef:
    return CategoryRef(slug=row.slug, name=row.name)


def image_url(storage_key: str) -> str:
    """A site-relative path for demo assets, the read-only media route for ingested images
    (`products/...` keys, SHOP-062), or the allow-listed https URL as stored."""
    if storage_key.startswith("https://"):
        return storage_key
    return (
        f"/api/v1/media/{storage_key}" if storage_key.startswith("products/") else f"/{storage_key}"
    )


def image(model: ProductImage) -> Image:
    return Image(
        url=image_url(model.storage_key),
        alt_text=model.alt_text,
        license=model.license,
        attribution=model.attribution,
        source_page_url=model.source_page_url,
    )


def summary(row: ProductRow, primary: ProductImage | None) -> ProductSummary:
    product = row.product
    average = product.rating_average
    return ProductSummary(
        product_id=product.id,
        slug=product.slug,
        name=product.name,
        brand=BrandRef(slug=row.brand_slug, name=row.brand_name),
        category=CategoryRef(slug=row.category_slug, name=row.category_name),
        price_cents=product.price_cents,
        list_price_cents=product.list_price_cents,
        availability=row.availability,  # type: ignore[arg-type]  # values come from Availability
        rating=RatingSummary(
            average=float(average) if average is not None else None, count=product.rating_count
        ),
        image=image(primary) if primary else None,
    )


def specification(spec: SpecModel, attribute: CategoryAttribute) -> Specification:
    if spec.value_bool is not None:
        value: bool | float | str = spec.value_bool
        display = format_spec_value(spec.value_bool, None)
    elif spec.value_numeric is not None:
        value = float(spec.value_numeric)
        display = format_spec_value(spec.value_numeric, attribute.unit)
    else:
        value = spec.value_text or ""
        display = format_spec_value(value, None)
    return Specification(
        key=attribute.key,
        name=attribute.name,
        value=value,
        unit=attribute.unit,
        display=display,
        source_url=spec.source_url,
    )


def data_source(product: Product) -> DataSource | None:
    if product.source_name is None or product.source_url is None or product.verified_on is None:
        return None
    return DataSource(
        name=product.source_name, url=product.source_url, verified_on=product.verified_on
    )


def review(model: ProductReview) -> Review:
    return Review(
        author_display_name=model.author_display_name,
        rating=model.rating,
        title=model.title,
        body=model.body,
        created_at=model.created_at,
        is_demo=model.is_demo,
    )
