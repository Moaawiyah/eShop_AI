"""The import's verdict for one row, shared by the dry run and the import (SHOP-055, AC-021).

Every rule that can refuse or hold a row is here, so the database never refuses a row the dry
run accepted. Nothing here reads or writes the database.

In order: a product with the same `(source, external_id)` is the one to update; another product
with the same GTIN (compared as GTIN-14), then the same brand + MPN (the MPN the product would
end up with), makes the row a duplicate; a new product needs a free SKU and address; an archived
product is never repriced.
"""

from __future__ import annotations

from app.modules.catalog.domain import ProductStatus, SpecValue
from app.modules.catalog.import_directory import ImportCategory
from app.modules.catalog.import_keys import brand_slug, comparable, derive_slug, gtin14
from app.modules.catalog.import_models import (
    DuplicateKind,
    ImportAction,
    ProductUpsert,
    RowOutcome,
)
from app.modules.catalog.import_state import ImageKey, Lookups
from app.modules.catalog.models import Product


def image_key(row: ProductUpsert) -> ImageKey | None:
    i = row.image
    return None if i is None else (i.url.lstrip("/"), i.license, i.attribution, i.alt_text)


def failed(row: ProductUpsert, reason: str, matched_sku: str | None = None) -> RowOutcome:
    return RowOutcome(row.row_number, ImportAction.FAILED, reason=reason, matched_sku=matched_sku)


def refusal(
    row: ProductUpsert, lookups: Lookups, existing: Product | None, sku: str
) -> RowOutcome | None:
    """Why the row cannot be written at all, or None."""
    if (duplicate := _duplicate(row, lookups, existing)) is not None:
        return duplicate
    if existing is None:
        if sku in lookups.skus:
            return failed(row, "The SKU is already used by another product.", sku)
        if derive_slug(row.name, sku) in lookups.slugs:
            return failed(row, "The product address (slug) is already used by another product.")
    elif (
        existing.status == ProductStatus.ARCHIVED.value and row.price_cents != existing.price_cents
    ):
        return failed(row, "The product is archived and cannot be repriced.", existing.sku)
    return None


def _duplicate(row: ProductUpsert, lookups: Lookups, existing: Product | None) -> RowOutcome | None:
    """GTIN first, then brand + MPN; the product being updated is not its own duplicate."""
    own = existing.sku if existing else None
    mpn = row.mpn or (existing.mpn if existing else None)
    matches = [
        (DuplicateKind.GTIN, lookups.gtin_owner.get(gtin14(row.gtin)) if row.gtin else None),
        (
            DuplicateKind.BRAND_MPN,
            lookups.mpn_owner.get((lookups.brand_id(brand_slug(row.brand)), mpn)) if mpn else None,
        ),
    ]
    if existing and existing.gtin and row.gtin and gtin14(row.gtin) == gtin14(existing.gtin):
        matches = matches[1:]  # the product already has this code
    for kind, other in matches:
        if other is not None and other != own:
            return RowOutcome(
                row.row_number,
                ImportAction.DUPLICATE,
                duplicate_kind=kind,
                matched_sku=other,
                reason=f"Same {kind.value.replace('_', ' + ').upper()} as an existing product.",
            )
    return None


def changes(
    row: ProductUpsert,
    category: ImportCategory,
    product: Product,
    specs: dict[str, SpecValue],
    image: ImageKey | None,
    brand_id: int,
) -> set[str]:
    """The fields the row would change."""
    checks = {
        "name": row.name != product.name,
        "description": bool(row.description) and row.description != product.description,
        "price_cents": row.price_cents != product.price_cents,
        "gtin": row.gtin is not None
        and (product.gtin is None or gtin14(row.gtin) != gtin14(product.gtin)),
        "mpn": row.mpn is not None and row.mpn != product.mpn,
        "brand": brand_id != product.brand_id,
        "category": category.id != product.category_id,
        "specifications": any(
            key not in specs or comparable(v) != comparable(specs[key])
            for key, v in row.specifications.items()
        ),
        "image": image_key(row) not in (None, image),
    }
    return {name for name, differs in checks.items() if differs}
