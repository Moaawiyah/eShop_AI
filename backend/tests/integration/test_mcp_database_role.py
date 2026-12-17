"""The SELECT-only database role of the external MCP server (SHOP-082, ADR-0021, SECURITY 7.1).

Real PostgreSQL permission checks: the role reads exactly the catalog relations the five public
tools use, is denied everywhere else (no stock counts, no customer, order, session, audit or job
data), cannot write, and is read-only by role setting. Needs the role: see docs/mcp/README.md.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from psycopg.errors import InsufficientPrivilege, ReadOnlySqlTransaction
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.database.engine import Database
from app.database.urls import mcp_url
from app.model_registry import metadata
from app.modules.inventory import Availability, InventoryService, availability_of
from tests.integration.catalog_fixture import build_catalog
from tests.integration.conftest import REQUIRED, run_alembic

pytestmark = pytest.mark.anyio

READABLE = {
    "products",
    "brands",
    "categories",
    "category_attributes",
    "product_specs",
    "product_images",
    "product_reviews",
    "product_availability",
}
DENIED = sorted({t.name for t in metadata.sorted_tables} - READABLE)


@pytest.fixture(autouse=True)
def require_mcp_role(database_settings: Settings) -> None:
    if not database_settings.mcp_postgres_password.get_secret_value():
        if REQUIRED:
            pytest.fail("MCP_POSTGRES_PASSWORD is not set but database tests are required")
        pytest.skip("MCP_POSTGRES_PASSWORD not set (create the role: docs/mcp/README.md)")


@pytest.fixture
async def mcp_session(migrated: Engine, database_settings: Settings) -> AsyncIterator[AsyncSession]:
    """A session of the MCP role itself, with the connection options of the real process
    (not read-only by option here: the role setting alone must keep it read-only)."""
    database = Database(database_settings, mcp_url(database_settings))
    try:
        async with database.session() as session:
            yield session
    finally:
        await database.dispose()


def test_role_is_a_plain_login_role(migrated: Engine, database_settings: Settings) -> None:
    with migrated.connect() as conn:
        row = conn.execute(
            text(
                "SELECT rolsuper, rolcreatedb, rolcreaterole, rolcanlogin, rolinherit, "
                "rolreplication, rolbypassrls, rolconfig, rolconnlimit "
                "FROM pg_roles WHERE rolname = :name"
            ),
            {"name": database_settings.mcp_postgres_user},
        ).one()
    assert row[:3] == (False, False, False)
    assert row.rolcanlogin is True
    assert (row.rolinherit, row.rolreplication, row.rolbypassrls) == (False, False, False)
    assert "default_transaction_read_only=on" in row.rolconfig
    assert "statement_timeout=5s" in row.rolconfig
    assert row.rolconnlimit == 5


def test_the_role_is_neither_the_application_nor_the_migration_role(
    database_settings: Settings,
) -> None:
    assert database_settings.mcp_postgres_user not in {
        database_settings.postgres_user,
        database_settings.postgres_migration_user,
    }


def test_privileges_are_select_on_exactly_the_catalog_relations(
    migrated: Engine, database_settings: Settings
) -> None:
    role = database_settings.mcp_postgres_user
    with migrated.connect() as conn:
        granted = conn.execute(
            text(
                "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
                "WHERE grantee = :role AND table_schema = 'public'"
            ),
            {"role": role},
        ).all()
        sequences = conn.execute(
            text(
                "SELECT count(*) FROM (SELECT oid FROM pg_class WHERE relkind = 'S' "
                "OFFSET 0) s WHERE has_sequence_privilege(:role, s.oid, 'USAGE,SELECT,UPDATE')"
            ),
            {"role": role},
        ).scalar_one()
    assert {(name, kind) for name, kind in granted} == {(name, "SELECT") for name in READABLE}
    assert sequences == 0


@pytest.mark.parametrize("table", sorted(READABLE))
async def test_role_can_select_every_catalog_relation(
    mcp_session: AsyncSession, table: str
) -> None:
    await mcp_session.execute(text(f"SELECT * FROM {table} LIMIT 1"))  # noqa: S608 (constants)


@pytest.mark.parametrize("table", DENIED)
async def test_role_is_denied_on_every_other_table(mcp_session: AsyncSession, table: str) -> None:
    with pytest.raises(DBAPIError) as denied:
        await mcp_session.execute(text(f"SELECT * FROM {table} LIMIT 1"))  # noqa: S608
    assert isinstance(denied.value.orig, InsufficientPrivilege)


@pytest.mark.parametrize(
    "table",
    [
        "users", "user_roles", "orders", "carts", "simulated_payments", "audit_events",
        "jobs", "notifications", "password_reset_tokens", "inventory_items",
        "inventory_movements", "price_change_approvals",
    ],
)  # fmt: skip
async def test_named_sensitive_tables_are_denied(mcp_session: AsyncSession, table: str) -> None:
    assert table in DENIED  # the list above must not silently drift out of the schema
    with pytest.raises(DBAPIError) as denied:
        await mcp_session.execute(text(f"SELECT 1 FROM {table}"))  # noqa: S608
    assert isinstance(denied.value.orig, InsufficientPrivilege)


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO brands (slug, name) VALUES ('x', 'X')",
        "UPDATE products SET name = 'x'",
        "DELETE FROM product_images",
        "TRUNCATE products",
        "CREATE TABLE public.mcp_scratch (id int)",
        "DROP VIEW product_availability",
        "UPDATE inventory_items SET on_hand = 0",
    ],
)
async def test_role_cannot_write_or_change_the_schema(
    mcp_session: AsyncSession, statement: str
) -> None:
    with pytest.raises(DBAPIError) as denied:
        await mcp_session.execute(text(statement))
    assert isinstance(denied.value.orig, InsufficientPrivilege | ReadOnlySqlTransaction)


async def test_role_sessions_are_read_only_without_any_connection_option(
    mcp_session: AsyncSession,
) -> None:
    shown = (await mcp_session.execute(text("SHOW default_transaction_read_only"))).scalar_one()
    assert shown == "on"


async def test_availability_view_exposes_categories_only_and_matches_the_rule(
    session: AsyncSession, database_settings: Settings
) -> None:
    await build_catalog(session)
    stock = {1: (0, 3), 2: (3, 3), 3: (4, 3), 4: (500, 10)}
    inventory = InventoryService(session)
    for product_id, (on_hand, threshold) in stock.items():
        await inventory.set_stock(product_id, on_hand, threshold)
    await session.commit()
    database = Database(database_settings, mcp_url(database_settings))
    try:
        async with database.session() as reader:
            columns = (await reader.execute(text("SELECT * FROM product_availability"))).keys()
            rows = dict(
                (
                    await reader.execute(
                        text("SELECT product_id, availability FROM product_availability")
                    )
                ).all()
            )
    finally:
        await database.dispose()
    assert list(columns) == ["product_id", "availability"]
    assert {pid: rows[pid] for pid in stock} == {
        pid: availability_of(*levels).value for pid, levels in stock.items()
    }
    assert set(rows.values()) == {a.value for a in Availability}


def _granted(engine: Engine, role: str) -> set[str]:
    with engine.connect() as conn:
        return {
            name
            for (name,) in conn.execute(
                text(
                    "SELECT table_name FROM information_schema.role_table_grants "
                    "WHERE grantee = :role AND table_schema = 'public'"
                ),
                {"role": role},
            )
        }


def _view_exists(engine: Engine) -> bool:
    with engine.connect() as conn:
        return conn.execute(text("SELECT to_regclass('product_availability')")).scalar() is not None


def test_migration_0023_grants_revokes_and_regrants(
    migrated: Engine, database_settings: Settings
) -> None:
    role = database_settings.mcp_postgres_user
    assert _granted(migrated, role) == READABLE
    run_alembic(migrated, "downgrade", "0022")
    try:
        assert _granted(migrated, role) == set()
        assert not _view_exists(migrated)
    finally:
        run_alembic(migrated, "upgrade", "head")
    assert _granted(migrated, role) == READABLE
    assert _view_exists(migrated)


def test_migration_0023_is_a_no_op_for_grants_when_the_role_does_not_exist(
    migrated: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MCP_POSTGRES_USER", "no_such_mcp_role")
    run_alembic(migrated, "downgrade", "0022")
    try:
        run_alembic(migrated, "upgrade", "head")  # must not fail without the role
        assert _view_exists(migrated)
    finally:
        monkeypatch.delenv("MCP_POSTGRES_USER")
        run_alembic(migrated, "downgrade", "0022")
        run_alembic(migrated, "upgrade", "head")


async def test_the_launch_guard_accepts_the_connected_mcp_role(
    migrated: Engine, database_settings: Settings
) -> None:
    from app.mcp_server.runner import verify_connected_role

    database = Database(database_settings, mcp_url(database_settings), read_only=True)
    try:
        await verify_connected_role(database)  # raises LaunchRefusedError for a powerful role
    finally:
        await database.dispose()
