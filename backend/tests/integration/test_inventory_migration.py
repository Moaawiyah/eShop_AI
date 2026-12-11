"""Migration 0012 (SHOP-043): adjustment columns, constraints, downgrade and upgrade."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.catalog_factories import add_category, add_product
from tests.integration.conftest import run_alembic
from tests.integration.test_rbac_migrations import add_user

pytestmark = pytest.mark.anyio
COLUMNS = {"adjustment_reason", "note", "actor_id"}


async def product_id(session: AsyncSession) -> int:
    product = await add_product(session, await add_category(session))
    await session.commit()
    return product.id


def insert(engine: Engine, columns: str, values: str, **params: object) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO inventory_movements (product_id, delta, "  # noqa: S608 - test constants
                f"{columns}) VALUES (:p, 1, {values})"
            ),
            params,
        )


async def test_constraints_tie_reason_code_and_actor_to_adjustments(
    session: AsyncSession, clean_tables: Engine
) -> None:
    product = await product_id(session)
    actor = add_user(clean_tables, "a@example.com")
    cols = "reason, adjustment_reason, actor_id, note"
    insert(clean_tables, cols, "'adjustment', 'received', :a, 'ok'", p=product, a=actor)
    insert(clean_tables, "reason", "'sale'", p=product)  # existing writers keep working
    insert(clean_tables, "reason", "'cancellation'", p=product)
    bad = [
        ("reason", "'adjustment'", {}),  # no reason code
        ("reason, adjustment_reason", "'adjustment', 'received'", {}),  # no actor
        ("reason, actor_id", "'adjustment', :a", {"a": actor}),  # no reason code
        ("reason, adjustment_reason, actor_id", "'adjustment', 'stolen', :a", {"a": actor}),
        ("reason, adjustment_reason", "'sale', 'received'", {}),  # code on a sale
        ("reason, actor_id", "'sale', :a", {"a": actor}),
        ("reason, note", "'cancellation', 'hi'", {}),
        (
            "reason, adjustment_reason, actor_id, note",
            "'adjustment', 'lost', :a, repeat('x', 501)",
            {"a": actor},
        ),
        ("reason, adjustment_reason, actor_id", "'adjustment', 'lost', 999999", {}),  # unknown user
    ]
    for columns, values, params in bad:
        with pytest.raises(IntegrityError):
            insert(clean_tables, columns, values, p=product, **params)


def test_downgrade_removes_the_additions_and_upgrade_restores_them(clean_tables: Engine) -> None:
    migrated = clean_tables  # emptied first: the new constraints need valid rows to re-apply
    run_alembic(migrated, "downgrade", "0011")
    names = {c["name"] for c in inspect(migrated).get_columns("inventory_movements")}
    assert not COLUMNS & names
    run_alembic(migrated, "upgrade", "head")
    names = {c["name"] for c in inspect(migrated).get_columns("inventory_movements")}
    assert names >= COLUMNS
    constraints = {
        c["name"] for c in inspect(migrated).get_check_constraints("inventory_movements")
    }
    assert "ck_inventory_movements_adjustment_requires_reason" in constraints
