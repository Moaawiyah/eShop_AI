"""Load and validate the demo dataset (SHOP-025, SHOP-063): 8 top-level categories with attribute
schemas, 60 hand-written products and the deterministic generated ones, with specifications,
stock and synthetic reviews.

All data is synthetic: brands are fictional and reviews are labeled demo reviews.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from typing import Any

from pydantic import ValidationError

from app.modules.catalog.demo_gen import generate_products
from app.modules.catalog.demo_models import (
    AttributeDef,
    CategoryNode,
    DemoDataset,
    FlatCategory,
    Frozen,
    ProductDef,
)
from app.modules.catalog.domain import CatalogValidationError, validate_slug, validate_spec_value

DEMO_DIR = Path(__file__).parent / "demo"
MAX_DEPTH = 3


class _CategoryFile(Frozen):
    categories: tuple[CategoryNode, ...]


class _ProductFile(Frozen):
    products: tuple[ProductDef, ...]


def brand_slug(name: str) -> str:
    return validate_slug(re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"), "brand slug")


def _flatten(nodes: Sequence[CategoryNode], path: tuple[str, ...]) -> list[FlatCategory]:
    flat: list[FlatCategory] = []
    for order, node in enumerate(nodes):
        node_path = (*path, node.slug)
        if len(node_path) - 1 > MAX_DEPTH:
            raise CatalogValidationError(f"category {node.slug} is deeper than {MAX_DEPTH} levels")
        flat.append(FlatCategory(node.slug, node.name, node_path, order, node.attributes))
        flat.extend(_flatten(node.children, node_path))
    return flat


def _schemas(flat: Sequence[FlatCategory]) -> dict[str, tuple[AttributeDef, ...]]:
    own = {category.slug: category.attributes for category in flat}
    schemas: dict[str, tuple[AttributeDef, ...]] = {}
    for category in flat:
        if category.slug in schemas:
            raise CatalogValidationError(f"duplicate category slug {category.slug}")
        attributes = tuple(a for slug in category.path for a in own[slug])
        if len({a.key for a in attributes}) != len(attributes):
            raise CatalogValidationError(f"duplicate attribute key under {category.slug}")
        schemas[category.slug] = attributes
    return schemas


def _resolve_specs(
    product: ProductDef,
    categories: Mapping[str, FlatCategory],
    schemas: Mapping[str, tuple[AttributeDef, ...]],
) -> ProductDef:
    category = categories.get(product.category_slug)
    if category is None or "/".join(category.path) != product.category:
        raise CatalogValidationError(f"product {product.external_id}: unknown category")
    attributes = schemas[category.slug]
    if set(product.specs) != {attribute.key for attribute in attributes}:
        raise CatalogValidationError(
            f"product {product.external_id}: specs must match the category attributes"
        )
    specs: dict[str, Any] = {
        a.key: validate_spec_value(a.data_type, product.specs[a.key]) for a in attributes
    }
    return product.model_copy(update={"specs": specs})


def _check_unique(products: Sequence[ProductDef]) -> None:
    for field in ("external_id", "sku", "slug"):
        values = [getattr(product, field) for product in products]
        if len(set(values)) != len(values):
            raise CatalogValidationError(f"duplicate product {field}")
    names: dict[str, str] = {}
    for product in products:
        if names.setdefault(brand_slug(product.brand), product.brand) != product.brand:
            raise CatalogValidationError("two brand names share one slug")


def parse_dataset(categories: object, products: object) -> DemoDataset:
    """Validate decoded JSON documents; raises `CatalogValidationError` (never raw input)."""
    try:
        category_file = _CategoryFile.model_validate(categories)
        product_file = _ProductFile.model_validate(products)
    except ValidationError as error:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())
        raise CatalogValidationError(f"invalid demo dataset: {problems}") from error
    flat = _flatten(category_file.categories, ())
    schemas = _schemas(flat)
    by_slug = {category.slug: category for category in flat}
    resolved = tuple(_resolve_specs(p, by_slug, schemas) for p in product_file.products)
    _check_unique(resolved)
    return DemoDataset(tuple(flat), resolved, MappingProxyType(schemas))


def _read(name: str) -> object:
    # Decimal keeps numbers exact; money and spec values never pass through floats.
    return json.loads((DEMO_DIR / name).read_text("utf-8"), parse_float=Decimal)


def load_demo_categories() -> tuple[FlatCategory, ...]:
    """The category tree alone, parents first (also the base of the `realworld` profile)."""
    try:
        file = _CategoryFile.model_validate(_read("categories.json"))
    except ValidationError as error:
        raise CatalogValidationError("invalid demo categories") from error
    return tuple(_flatten(file.categories, ()))


def load_demo_dataset() -> DemoDataset:
    """The 60 hand-written products of `demo/products.json` plus the generated ones (SHOP-063)."""
    written = _read("products.json")
    if not isinstance(written, dict):
        raise CatalogValidationError("demo/products.json must be an object")
    products = {"products": [*written["products"], *generate_products()]}
    return parse_dataset(_read("categories.json"), products)
