"""In-memory view of the category tree (small: tens of rows), loaded per request.

Pure logic, unit-tested without a database: descendants for listings,
breadcrumb paths and the inherited attribute schema (FR-CAT-003, 004).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CategoryRow:
    id: int
    parent_id: int | None
    slug: str
    name: str
    sort_order: int


@dataclass(frozen=True, slots=True)
class AttributeRow:
    id: int
    category_id: int
    key: str
    name: str
    data_type: str
    unit: str | None
    filterable: bool
    comparable: bool
    sort_order: int
    required: bool = False


class CategoryTree:
    def __init__(self, categories: Iterable[CategoryRow]) -> None:
        self.by_id = {c.id: c for c in categories}
        self.by_slug = {c.slug: c for c in self.by_id.values()}
        self._children: dict[int | None, list[CategoryRow]] = defaultdict(list)
        for category in sorted(self.by_id.values(), key=lambda c: (c.sort_order, c.name)):
            self._children[category.parent_id].append(category)

    def children(self, category_id: int | None) -> list[CategoryRow]:
        """Direct children in display order; `None` gives the top level."""
        return list(self._children.get(category_id, []))

    def subtree_ids(self, category_id: int) -> list[int]:
        """The category and all its descendants."""
        ids, stack = [], [category_id]
        while stack:
            current = stack.pop()
            ids.append(current)
            stack.extend(child.id for child in self._children.get(current, []))
        return sorted(ids)

    def path(self, category_id: int) -> list[CategoryRow]:
        """Root first, ending with the category itself."""
        path: list[CategoryRow] = []
        current: int | None = category_id
        while current is not None:
            row = self.by_id[current]
            path.append(row)
            current = row.parent_id
        return path[::-1]

    def top_level(self, category_id: int) -> CategoryRow:
        return self.path(category_id)[0]


def effective_attributes(
    tree: CategoryTree, category_id: int, attributes: Iterable[AttributeRow]
) -> list[AttributeRow]:
    """Attributes of the category and its ancestors, ancestors first."""
    by_category: dict[int, list[AttributeRow]] = defaultdict(list)
    for attribute in attributes:
        by_category[attribute.category_id].append(attribute)
    result: list[AttributeRow] = []
    for row in tree.path(category_id):
        result.extend(sorted(by_category.get(row.id, []), key=lambda a: (a.sort_order, a.key)))
    return result
