"""Migration 0011 (catalog administration): additive columns, safe defaults, reversible."""

from __future__ import annotations

from sqlalchemy import Engine, inspect, text

from tests.integration.conftest import run_alembic
from tests.integration.test_migrations import current_revision

NEW_COLUMNS = {"categories": {"updated_at", "archived_at"}, "category_attributes": {"required"}}


def columns(engine: Engine, table: str) -> set[str]:
    return {c["name"] for c in inspect(engine).get_columns(table)}


def test_upgrade_keeps_existing_rows_valid_and_downgrade_removes_the_columns(
    migrated: Engine,
) -> None:
    run_alembic(migrated, "downgrade", "0010")
    try:
        assert current_revision(migrated) == "0010"
        for table, added in NEW_COLUMNS.items():
            assert not added & columns(migrated, table)
        with migrated.begin() as conn:
            conn.execute(text("TRUNCATE categories CASCADE"))
            conn.execute(
                text(
                    "INSERT INTO categories (slug, name, depth) VALUES ('old', 'Old', 0);"
                    "INSERT INTO category_attributes (category_id, key, name, data_type,"
                    " filterable, comparable)"
                    " SELECT id, 'k', 'K', 'text', true, true FROM categories"
                )
            )
    finally:
        run_alembic(migrated, "upgrade", "head")
    for table, added in NEW_COLUMNS.items():
        assert added <= columns(migrated, table)
    with migrated.connect() as conn:
        category = conn.execute(
            text("SELECT archived_at IS NULL, updated_at IS NOT NULL FROM categories")
        ).one()
        required = conn.execute(text("SELECT required FROM category_attributes")).scalar_one()
    assert tuple(category) == (True, True)  # existing categories stay public, attributes optional
    assert required is False
    with migrated.begin() as conn:
        conn.execute(text("TRUNCATE categories CASCADE"))
