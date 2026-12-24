"""Category lookup and specification checks for the import (SHOP-055, FR-IMP-004).

Reuses the back-office validation (`admin_domain`) so an imported product obeys exactly the
rules of one edited by hand. Built once per batch from the current category tree; archived
categories are not offered. A category is found by its slug, or by its name when that name is
unique (case-insensitive).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.modules.catalog.admin_domain import validate_image_reference, validate_specifications
from app.modules.catalog.admin_repository import AdminCatalogRepository
from app.modules.catalog.admin_support import attribute_row
from app.modules.catalog.categories import (
    AttributeRow,
    CategoryRow,
    CategoryTree,
    effective_attributes,
)
from app.modules.catalog.domain import CatalogValidationError, SpecValue

__all__ = ["CatalogValidationError", "ImportCategory", "ImportDirectory"]
TRUE_WORDS = frozenset({"true", "yes", "1"})
FALSE_WORDS = frozenset({"false", "no", "0"})


def _coerce(attribute: AttributeRow, value: object) -> object:
    """Text from a CSV cell becomes a number or a boolean when the attribute asks for it."""
    if not isinstance(value, str):
        return value
    text = value.strip()
    if attribute.data_type == "numeric":
        try:
            return Decimal(text)
        except InvalidOperation:
            return value
    if attribute.data_type == "boolean":
        lowered = text.lower()
        return True if lowered in TRUE_WORDS else False if lowered in FALSE_WORDS else value
    return value


@dataclass(frozen=True, slots=True)
class ImportCategory:
    id: int
    slug: str
    schema: tuple[AttributeRow, ...]
    path: tuple[str, ...] = ()  # category slugs, department first

    def check_specifications(
        self, values: Mapping[str, object], *, require_required: bool
    ) -> dict[str, SpecValue]:
        """Typed values or `CatalogValidationError` naming the attribute (never the value)."""
        by_key = {a.key: a for a in self.schema}
        typed = {k: _coerce(by_key[k], v) if k in by_key else v for k, v in values.items()}
        return validate_specifications(
            typed, list(self.schema), require_all_required=require_required
        )


class ImportDirectory:
    def __init__(self, categories: Mapping[str, ImportCategory], names: Mapping[str, str]) -> None:
        self._categories = categories
        self._names = names

    @classmethod
    async def load(cls, repository: AdminCatalogRepository) -> ImportDirectory:
        everything = await repository.categories()
        rows = [c for c in everything if c.archived_at is None]
        tree = CategoryTree(
            CategoryRow(c.id, c.parent_id, c.slug, c.name, c.sort_order) for c in everything
        )
        own = [attribute_row(a) for a in await repository.attributes([c.id for c in everything])]
        found = {
            c.slug: ImportCategory(
                c.id,
                c.slug,
                tuple(effective_attributes(tree, c.id, own)),
                tuple(step.slug for step in tree.path(c.id)),
            )
            for c in rows
        }
        names: dict[str, str] = {}
        for c in rows:
            key = c.name.casefold()
            names[key] = "" if key in names else c.slug  # "" marks an ambiguous name
        return cls(found, names)

    def category(self, reference: str) -> ImportCategory | None:
        """The category with this slug, else the one with this (unique) name."""
        found = self._categories.get(reference)
        if found is not None:
            return found
        slug = self._names.get(reference.casefold())
        return self._categories.get(slug) if slug else None

    @staticmethod
    def check_image(url: str, allowed_hosts: Collection[str]) -> str:
        """The storage key for an allow-listed image reference (never fetched)."""
        return validate_image_reference(url, allowed_hosts)
