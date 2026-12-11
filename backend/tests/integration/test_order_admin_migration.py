"""Migration 0011 (back-office order search indexes): downgrade and upgrade."""

from __future__ import annotations

from sqlalchemy import Engine, inspect

from tests.integration.conftest import run_alembic
from tests.integration.test_migrations import current_revision

SEARCH_INDEXES = {
    "ix_orders_status_created_at",
    "ix_orders_created_at",
    "ix_orders_order_number_pattern",
}


def order_indexes(engine: Engine) -> set[str]:
    return {i["name"] for i in inspect(engine).get_indexes("orders") if i["name"]}


def test_downgrade_removes_only_the_search_indexes_and_upgrade_restores_them(
    migrated: Engine,
) -> None:
    run_alembic(migrated, "downgrade", "0010")
    try:
        assert current_revision(migrated) == "0010"
        remaining = order_indexes(migrated)
        assert not SEARCH_INDEXES & remaining
        assert "ix_orders_user_id_created_at" in remaining  # existing indexes untouched
    finally:
        run_alembic(migrated, "upgrade", "head")
    assert order_indexes(migrated) >= SEARCH_INDEXES
