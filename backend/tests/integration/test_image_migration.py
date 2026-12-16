"""Migration 0019 (SHOP-062): additive provenance columns, constraint, index, reversibility."""

from __future__ import annotations

from sqlalchemy import Engine, inspect

from tests.integration.conftest import run_alembic

COLUMNS = {"fetched_at", "sha256", "source_url_hash"}
INDEX = "uq_product_images_product_id_source_url_hash"


def test_downgrade_drops_only_the_provenance_columns_and_upgrade_restores_them(
    migrated: Engine,
) -> None:
    try:
        run_alembic(migrated, "downgrade", "0018")
        inspector = inspect(migrated)
        names = {column["name"] for column in inspector.get_columns("product_images")}
        assert not COLUMNS & names
        assert {"storage_key", "source_url", "license", "attribution"} <= names
        assert INDEX not in {i["name"] for i in inspector.get_indexes("product_images")}
    finally:
        run_alembic(migrated, "upgrade", "head")
    inspector = inspect(migrated)
    assert {column["name"] for column in inspector.get_columns("product_images")} >= COLUMNS
    index = next(i for i in inspector.get_indexes("product_images") if i["name"] == INDEX)
    assert index["unique"]
    assert index["column_names"] == ["product_id", "source_url_hash"]
