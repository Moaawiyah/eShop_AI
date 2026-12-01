"""Category tree helper (FR-CAT-003, 004)."""

from __future__ import annotations

from app.modules.catalog.categories import (
    AttributeRow,
    CategoryRow,
    CategoryTree,
    effective_attributes,
)

ROWS = [
    CategoryRow(1, None, "computers", "Computers", 0),
    CategoryRow(2, 1, "laptops", "Laptops", 1),
    CategoryRow(3, 2, "gaming-laptops", "Gaming Laptops", 0),
    CategoryRow(4, 1, "desktops", "Desktops", 0),
    CategoryRow(5, None, "audio", "Audio", 1),
]


def attribute(id_: int, category_id: int, key: str, order: int = 0) -> AttributeRow:
    return AttributeRow(id_, category_id, key, key, "numeric", None, True, True, order)


def test_children_are_ordered_and_top_level_is_none() -> None:
    tree = CategoryTree(ROWS)
    assert [c.slug for c in tree.children(None)] == ["computers", "audio"]
    assert [c.slug for c in tree.children(1)] == ["desktops", "laptops"]
    assert tree.children(3) == []


def test_subtree_path_and_top_level() -> None:
    tree = CategoryTree(ROWS)
    assert tree.subtree_ids(1) == [1, 2, 3, 4]
    assert tree.subtree_ids(3) == [3]
    assert [c.slug for c in tree.path(3)] == ["computers", "laptops", "gaming-laptops"]
    assert tree.top_level(3).slug == "computers"
    assert tree.by_slug["audio"].id == 5


def test_effective_attributes_inherit_ancestors_first() -> None:
    tree = CategoryTree(ROWS)
    attrs = [
        attribute(1, 3, "gpu"),
        attribute(2, 1, "ram_gb", 1),
        attribute(3, 1, "cpu", 0),
        attribute(4, 2, "screen"),
        attribute(5, 4, "form_factor"),
    ]
    assert [a.key for a in effective_attributes(tree, 3, attrs)] == [
        "cpu",
        "ram_gb",
        "screen",
        "gpu",
    ]
    assert [a.key for a in effective_attributes(tree, 4, attrs)] == ["cpu", "ram_gb", "form_factor"]
