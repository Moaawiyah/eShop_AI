"""Attribute schema edits (SHOP-042, FR-ADM-004). Safe rule: an edit that would make an
existing product invalid is refused with 409.

* An attribute that has product values cannot be removed or change its data type.
* An attribute cannot become required while an active product in the category subtree lacks it.
* A key cannot repeat along a category path (ancestors, the category itself, descendants).
"""

from __future__ import annotations

from typing import Any

from app.modules.catalog.admin_errors import (
    AttributeInUseError,
    InvalidCatalogDataError,
    SchemaConflictError,
)
from app.modules.catalog.admin_repository import AdminCatalogRepository
from app.modules.catalog.admin_schemas import AttributeInput
from app.modules.catalog.admin_support import invalid_data, load_tree
from app.modules.catalog.domain import validate_attribute_key
from app.modules.catalog.models import Category, CategoryAttribute


def _json(a: CategoryAttribute | AttributeInput) -> dict[str, Any]:
    return {
        "key": a.key,
        "name": a.name,
        "data_type": a.data_type,
        "unit": a.unit,
        "filterable": a.filterable,
        "comparable": a.comparable,
        "required": a.required,
    }


async def replace_attributes(
    repository: AdminCatalogRepository, category: Category, wanted: list[AttributeInput]
) -> dict[str, dict[str, Any]]:
    keys = [a.key for a in wanted]
    with invalid_data():
        for key in keys:
            validate_attribute_key(key)
    if len(set(keys)) != len(keys):
        raise InvalidCatalogDataError("attribute keys must be unique")
    tree = await load_tree(repository)
    subtree = tree.subtree_ids(category.id)
    related = [c.id for c in tree.path(category.id)[:-1]] + subtree[:]
    taken = {a.key for a in await repository.attributes([i for i in related if i != category.id])}
    if taken & set(keys):
        raise SchemaConflictError("An ancestor or subcategory already defines an attribute key.")
    existing = {a.key: a for a in await repository.attributes([category.id])}
    before = [_json(a) for a in sorted(existing.values(), key=lambda a: (a.sort_order, a.key))]
    for key, used in existing.items():
        if key not in keys and await repository.spec_count(used.id):
            raise AttributeInUseError(f"Attribute {key} has product values and cannot be removed.")
    for new in wanted:
        old = existing.get(new.key)
        if old and old.data_type != new.data_type and await repository.spec_count(old.id):
            raise AttributeInUseError(f"Attribute {new.key} has values; its type cannot change.")
        if new.required and not (old and old.required):
            lacking = (
                await repository.active_without_spec(subtree, old.id)
                if old
                else await repository.count_active(subtree)
            )
            if lacking:
                raise SchemaConflictError(
                    f"Active products lack attribute {new.key}; it cannot be required yet."
                )
    after = [_json(a) for a in wanted]
    if before == after:
        return {}
    await repository.apply_attributes(category.id, existing, wanted)
    return {"attributes": {"before": before, "after": after}}
