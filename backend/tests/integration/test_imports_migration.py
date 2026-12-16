"""Migration 0018 (SHOP-055): additive tables, constraints, grants and reversibility."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.settings import Settings
from app.database.urls import application_url, connect_args
from tests.integration.conftest import run_alembic

TABLES = {"import_files", "import_jobs", "import_job_errors", "price_history"}


def test_downgrade_removes_only_the_import_tables_and_upgrade_restores_them(
    migrated: Engine,
) -> None:
    try:
        run_alembic(migrated, "downgrade", "0017")
        existing = set(inspect(migrated).get_table_names())
        assert not TABLES & existing
        assert {"jobs", "products", "users"} <= existing
    finally:
        run_alembic(migrated, "upgrade", "head")
    assert set(inspect(migrated).get_table_names()) >= TABLES


def test_price_history_rejects_no_op_and_negative_changes(clean_tables: Engine) -> None:
    with clean_tables.begin() as conn:
        category = conn.execute(
            text("INSERT INTO categories (slug, name, depth) VALUES ('c', 'C', 0) RETURNING id")
        ).scalar_one()
        brand = conn.execute(
            text("INSERT INTO brands (slug, name) VALUES ('b', 'B') RETURNING id")
        ).scalar_one()
        product = conn.execute(
            text(
                "INSERT INTO products (sku, slug, category_id, brand_id, name, price_cents, source,"
                " external_id) VALUES ('S', 's', :c, :b, 'N', 10, 'x', 'e') RETURNING id"
            ),
            {"c": category, "b": brand},
        ).scalar_one()
    insert = (
        "INSERT INTO price_history (product_id, old_price_cents, new_price_cents, source)"
        " VALUES (:p, :o, :n, 'x')"
    )
    for old, new in ((5, 5), (-1, 5), (5, -1)):
        with pytest.raises(IntegrityError), clean_tables.begin() as conn:
            conn.execute(text(insert), {"p": product, "o": old, "n": new})
    with clean_tables.begin() as conn:
        conn.execute(text(insert), {"p": product, "o": 5, "n": 6})
    with pytest.raises(IntegrityError), clean_tables.begin() as conn:
        conn.execute(text("DELETE FROM products"))  # history keeps the product (RESTRICT)


def test_only_one_original_import_per_file_but_retries_may_share_it(clean_tables: Engine) -> None:
    with clean_tables.begin() as conn:
        user = conn.execute(
            text(
                "INSERT INTO users (email, display_name, password_hash)"
                " VALUES ('u@x.test', 'U', :hash) RETURNING id"
            ),
            {"hash": "$argon2id$v=19$m=8,t=1,p=1$c29tZXNhbHQ$b2xkaGFzaG9sZGhhc2hvbGQ"},
        ).scalar_one()
        file_id = conn.execute(
            text(
                "INSERT INTO import_files (sha256, filename, file_format, source, size_bytes,"
                " content, uploaded_by, summary)"
                " VALUES ('h', 'f.csv', 'csv', 's', 1, decode('78', 'hex'), :u, '{}')"
                " RETURNING id"
            ),
            {"u": user},
        ).scalar_one()

    def add_job(retry_of: int | None) -> int:
        with clean_tables.begin() as conn:
            job = conn.execute(
                text(
                    "INSERT INTO jobs (job_type, payload, status, attempts, max_attempts, run_at)"
                    " VALUES ('import_products', '{}', 'queued', 0, 5, now()) RETURNING id"
                )
            ).scalar_one()
            return int(
                conn.execute(
                    text(
                        "INSERT INTO import_jobs (job_id, file_id, requested_by, source, filename,"
                        " sha256, status, retry_of)"
                        " VALUES (:j, :f, :u, 's', 'f.csv', 'h', 'queued', :r)"
                        " RETURNING id"
                    ),
                    {"j": job, "f": file_id, "u": user, "r": retry_of},
                ).scalar_one()
            )

    original = add_job(None)
    add_job(original)
    add_job(original)
    with pytest.raises(IntegrityError):
        add_job(None)


def test_the_application_role_can_use_the_tables_but_not_alter_the_schema(
    migrated: Engine, database_settings: Settings
) -> None:
    engine = create_engine(
        application_url(database_settings), connect_args=connect_args(database_settings)
    )
    try:
        with engine.begin() as conn:
            for table in TABLES:
                conn.execute(text(f"SELECT count(*) FROM {table}"))  # noqa: S608 - fixed names
        with pytest.raises(Exception, match="must be owner"), engine.begin() as conn:
            conn.execute(text("DROP TABLE price_history"))
    finally:
        engine.dispose()
