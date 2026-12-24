"""Shared helpers of the back-office catalog use cases (SHOP-042)."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from app.modules.catalog.admin_errors import InvalidCatalogDataError, StaleRecordError
from app.modules.catalog.admin_repository import AdminCatalogRepository
from app.modules.catalog.categories import (
    AttributeRow,
    CategoryRow,
    CategoryTree,
    effective_attributes,
)
from app.modules.catalog.domain import (
    CatalogValidationError,
    SpecValue,
    build_search_text,
    format_spec_value,
)
from app.modules.catalog.models import CategoryAttribute

DESCRIPTION_AUDIT_LIMIT = 200


@contextmanager
def invalid_data() -> Iterator[None]:
    """Domain validation failures become 422 problem details (messages name fields only)."""
    try:
        yield
    except CatalogValidationError as error:
        raise InvalidCatalogDataError(str(error)) from None


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def ensure_fresh(current: datetime, expected: datetime) -> None:
    """Optimistic concurrency: the caller must have read the record's current version."""
    if utc(current) != utc(expected):
        raise StaleRecordError


def attribute_row(a: CategoryAttribute) -> AttributeRow:
    return AttributeRow(
        a.id,
        a.category_id,
        a.key,
        a.name,
        a.data_type,
        a.unit,
        a.filterable,
        a.comparable,
        a.sort_order,
        a.required,
    )


async def load_tree(repository: AdminCatalogRepository) -> CategoryTree:
    """All categories, archived ones included (the public tree excludes them)."""
    rows = await repository.categories()
    return CategoryTree(CategoryRow(c.id, c.parent_id, c.slug, c.name, c.sort_order) for c in rows)


async def effective_schema(
    repository: AdminCatalogRepository, tree: CategoryTree, category_id: int
) -> list[AttributeRow]:
    ids = [c.id for c in tree.path(category_id)]
    own = [attribute_row(a) for a in await repository.attributes(ids)]
    return effective_attributes(tree, category_id, own)


def search_text(
    name: str,
    brand: str,
    sku: str,
    mpn: str | None,
    schema: list[AttributeRow],
    specs: dict[str, SpecValue],
    extra: Iterable[str] = (),
) -> str:
    values = [format_spec_value(specs[a.key], a.unit) for a in schema if a.key in specs]
    return build_search_text(name, brand, sku, mpn, [*values, *extra])


def short(text: str) -> str:
    return text if len(text) <= DESCRIPTION_AUDIT_LIMIT else text[:DESCRIPTION_AUDIT_LIMIT] + "..."


def change(before: Any, after: Any) -> dict[str, Any]:
    return {"before": before, "after": after}
