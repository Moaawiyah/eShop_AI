"""Read side of category administration: the full tree with archived nodes (SHOP-042)."""

from __future__ import annotations

from collections import defaultdict
from typing import cast

from app.modules.catalog.admin_repository import AdminCatalogRepository
from app.modules.catalog.admin_schemas import DataType
from app.modules.catalog.admin_views import AdminAttribute, AdminCategory, AdminCategoryTree
from app.modules.catalog.models import Category, CategoryAttribute


def attribute_view(a: CategoryAttribute) -> AdminAttribute:
    return AdminAttribute(
        key=a.key,
        name=a.name,
        data_type=cast(DataType, a.data_type),  # the database CHECK limits the values
        unit=a.unit,
        filterable=a.filterable,
        comparable=a.comparable,
        required=a.required,
    )


async def category_nodes(repository: AdminCatalogRepository) -> dict[int, AdminCategory]:
    """Every category as a node whose `children` are linked, keyed by ID."""
    rows = await repository.categories()
    attributes: dict[int, list[CategoryAttribute]] = defaultdict(list)
    for a in sorted(
        await repository.attributes([c.id for c in rows]), key=lambda a: (a.sort_order, a.key)
    ):
        attributes[a.category_id].append(a)
    nodes = {
        c.id: AdminCategory(
            id=c.id,
            parent_id=c.parent_id,
            slug=c.slug,
            name=c.name,
            depth=c.depth,
            sort_order=c.sort_order,
            archived=c.archived_at is not None,
            updated_at=c.updated_at,
            attributes=[attribute_view(a) for a in attributes[c.id]],
            children=[],
        )
        for c in rows
    }
    ordered: list[Category] = sorted(rows, key=lambda c: (c.sort_order, c.name))
    for c in ordered:
        if c.parent_id is not None:
            nodes[c.parent_id].children.append(nodes[c.id])
    return nodes


async def category_tree(repository: AdminCatalogRepository) -> AdminCategoryTree:
    nodes = await category_nodes(repository)
    roots = [n for n in nodes.values() if n.parent_id is None]
    return AdminCategoryTree(items=sorted(roots, key=lambda n: (n.sort_order, n.name)))
