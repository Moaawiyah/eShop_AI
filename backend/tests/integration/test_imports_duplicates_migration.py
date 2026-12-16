"""Migration 0019 (SHOP-061): the review queue table, its constraints and reversibility."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from tests.integration.conftest import run_alembic

TABLE = "import_duplicate_candidates"


def test_downgrade_removes_only_the_review_table_and_upgrade_restores_it(migrated: Engine) -> None:
    try:
        run_alembic(migrated, "downgrade", "0018")
        existing = set(inspect(migrated).get_table_names())
        assert TABLE not in existing
        assert {"import_jobs", "import_job_errors"} <= existing
    finally:
        run_alembic(migrated, "upgrade", "head")
    assert TABLE in set(inspect(migrated).get_table_names())


def _seed(engine: Engine) -> tuple[int, int]:
    with engine.begin() as conn:
        user = conn.execute(
            text(
                "INSERT INTO users (email, display_name, password_hash)"
                " VALUES ('a@example.com', 'A', repeat('x', 40)) RETURNING id"
            )
        ).scalar_one()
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
        job = conn.execute(
            text(
                "INSERT INTO jobs (job_type, payload, status, attempts, max_attempts, run_at)"
                " VALUES ('t','{}','queued',0,1,now()) RETURNING id"
            )
        ).scalar_one()
        file_id = conn.execute(
            text(
                "INSERT INTO import_files (sha256, filename, file_format, source, size_bytes,"
                " content, uploaded_by, summary)"
                " VALUES ('h','f.csv','csv','s',1,'\\x00',:u,'{}') RETURNING id"
            ),
            {"u": user},
        ).scalar_one()
        import_id = conn.execute(
            text(
                "INSERT INTO import_jobs (job_id, file_id, requested_by, source, filename, sha256,"
                " status) VALUES (:j, :f, :u, 's', 'f.csv', 'h', 'queued') RETURNING id"
            ),
            {"j": job, "f": file_id, "u": user},
        ).scalar_one()
    return import_id, product


INSERT = (
    "INSERT INTO import_duplicate_candidates (import_job_id, row_number, incoming_external_id,"
    " incoming_name, incoming_brand, incoming_price_cents, candidate_product_id, candidate_sku,"
    " candidate_name, candidate_price_cents, score, status) VALUES (:i, :r, 'e', 'n', 'b', 1, :p,"
    " 's', 'n', 1, :score, :status)"
)


def test_the_queue_rejects_invalid_status_score_and_repeated_rows(clean_tables: Engine) -> None:
    import_id, product = _seed(clean_tables)
    ok = {"i": import_id, "r": 2, "p": product, "score": 0.9, "status": "pending"}
    with clean_tables.begin() as conn:
        conn.execute(text(INSERT), ok)
    for bad in (
        {**ok, "r": 3, "status": "merged"},
        {**ok, "r": 4, "score": 1.5},
        {**ok, "r": 5, "status": "not_duplicate"},  # a decision needs decided_at and by
        ok,  # the same row twice
    ):
        with pytest.raises(IntegrityError), clean_tables.begin() as conn:
            conn.execute(text(INSERT), bad)
