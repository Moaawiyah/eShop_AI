"""What the Watchdog's own accounts may do in the real PostgreSQL and Redis (SHOP-090, ADR-0028)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from psycopg.errors import InsufficientPrivilege, ReadOnlySqlTransaction
from redis.asyncio import Redis
from redis.exceptions import NoPermissionError
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.database.engine import Database
from app.database.urls import watchdog_url
from app.model_registry import metadata
from tests.integration.conftest import run_alembic

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("watchdog_accounts")]

GRANTED = {
    "jobs": {
        "id", "status", "attempts", "run_at", "locked_until", "started_at", "finished_at",
        "dead_lettered_at", "discarded_at",
    },
    "job_schedule_slots": {"schedule_name", "slot_start"},
    "worker_heartbeats": {"started_at", "last_beat_at", "state"},
}  # fmt: skip
TABLES = sorted(table.name for table in metadata.sorted_tables)
REFUSED_COLUMNS = [
    (table.name, column.name)
    for table in metadata.sorted_tables
    if table.name in GRANTED
    for column in table.columns
    if column.name not in GRANTED[table.name]
]


@pytest.fixture
async def reader(migrated: Engine, database_settings: Settings) -> AsyncIterator[AsyncSession]:
    """The role itself, without the read-only option that the real process adds."""
    database = Database(database_settings, watchdog_url(database_settings))
    try:
        async with database.session() as session:
            yield session
    finally:
        await database.dispose()


async def refused(session: AsyncSession, statement: str) -> BaseException | None:
    with pytest.raises(DBAPIError) as caught:
        await session.execute(text(statement))
    return caught.value.orig


def test_the_role_is_a_plain_login_role(migrated: Engine, database_settings: Settings) -> None:
    with migrated.connect() as conn:
        row = conn.execute(
            text(
                "SELECT rolcanlogin, rolconnlimit, rolconfig, rolsuper OR rolcreatedb OR"
                " rolcreaterole OR rolinherit OR rolreplication OR rolbypassrls AS powerful"
                " FROM pg_roles WHERE rolname = :name"
            ),
            {"name": database_settings.watchdog_postgres_user},
        ).one()
        member = text(
            "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member"
            " WHERE r.rolname = :name"
        )
        groups = conn.execute(member, {"name": database_settings.watchdog_postgres_user}).scalar()
    assert (row.rolcanlogin, row.powerful, row.rolconnlimit, groups) == (True, False, 3, 0)
    assert set(row.rolconfig) == {"default_transaction_read_only=on", "statement_timeout=2s"}


def granted_columns(engine: Engine, role: str) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT table_name, column_name, privilege_type"
                " FROM information_schema.role_column_grants WHERE grantee = :role"
            ),
            {"role": role},
        )
        for table, column, kind in rows:
            assert kind == "SELECT"
            found.setdefault(table, set()).add(column)
        whole = conn.execute(
            text("SELECT count(*) FROM information_schema.role_table_grants WHERE grantee = :role"),
            {"role": role},
        ).scalar_one()
    assert whole == 0  # columns only, never a whole table
    return found


def test_the_grants_are_exactly_the_listed_columns(
    migrated: Engine, database_settings: Settings
) -> None:
    assert granted_columns(migrated, database_settings.watchdog_postgres_user) == GRANTED


@pytest.mark.parametrize("table", sorted(GRANTED))
async def test_the_granted_columns_are_readable(reader: AsyncSession, table: str) -> None:
    columns = ", ".join(sorted(GRANTED[table]))
    await reader.execute(text(f"SELECT {columns} FROM {table} LIMIT 1"))  # noqa: S608 (constants)


@pytest.mark.parametrize("table", [*TABLES, "product_availability", "alembic_version"])
async def test_no_table_is_readable_as_a_whole(reader: AsyncSession, table: str) -> None:
    error = await refused(reader, f"SELECT * FROM {table} LIMIT 1")  # noqa: S608
    assert isinstance(error, InsufficientPrivilege)


@pytest.mark.parametrize("table", [name for name in TABLES if name not in GRANTED])
async def test_other_tables_cannot_even_be_counted(reader: AsyncSession, table: str) -> None:
    error = await refused(reader, f"SELECT count(*) FROM {table}")  # noqa: S608
    assert isinstance(error, InsufficientPrivilege)


@pytest.mark.parametrize(("table", "column"), REFUSED_COLUMNS)
async def test_the_other_columns_are_refused(reader: AsyncSession, table: str, column: str) -> None:
    error = await refused(reader, f"SELECT {column} FROM {table} LIMIT 1")  # noqa: S608
    assert isinstance(error, InsufficientPrivilege)


@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize(
    "write", ["DELETE FROM {}", "TRUNCATE {}", "INSERT INTO {} DEFAULT VALUES"]
)
async def test_every_write_is_refused_even_without_the_read_only_default(
    reader: AsyncSession, table: str, write: str
) -> None:
    """The role could switch the default off, so the missing rights have to be enough."""
    await reader.execute(text("SET TRANSACTION READ WRITE"))
    error = await refused(reader, write.format(table))
    assert isinstance(error, InsufficientPrivilege)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE jobs SET status = 'queued'",
        "UPDATE worker_heartbeats SET last_beat_at = now()",
        "SELECT status FROM jobs FOR UPDATE",
        "CREATE TABLE public.scratch (id int)",
        "CREATE TEMPORARY TABLE scratch (id int)",
        "DROP TABLE jobs",
        "ALTER TABLE jobs ADD COLUMN x int",
        "GRANT SELECT ON users TO eshop_watchdog",
        "SET ROLE eshop_app",
        "COPY jobs (id) TO PROGRAM 'true'",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT lo_creat(-1)",
        "SELECT lo_create(0)",
        "SELECT lo_from_bytea(0, 'x')",
    ],
)
async def test_other_changes_are_refused(reader: AsyncSession, statement: str) -> None:
    await reader.execute(text("SET TRANSACTION READ WRITE"))
    assert isinstance(await refused(reader, statement), InsufficientPrivilege)


@pytest.mark.parametrize("name", ["postgres", "template1"])
async def test_the_databases_of_the_server_are_closed(
    migrated: Engine, database_settings: Settings, name: str
) -> None:
    database = Database(database_settings, watchdog_url(database_settings, name))
    try:
        with pytest.raises(DBAPIError, match=f'permission denied for database "{name}"'):
            async with database.session() as session:
                await session.execute(text("SELECT 1"))
    finally:
        await database.dispose()


async def test_a_session_is_read_only_by_default(reader: AsyncSession) -> None:
    assert isinstance(
        await refused(reader, "CREATE TABLE public.scratch (id int)"),
        ReadOnlySqlTransaction | InsufficientPrivilege,
    )
    await reader.rollback()
    shown = await reader.execute(text("SHOW default_transaction_read_only"))
    assert shown.scalar_one() == "on"


def test_the_migration_grants_revokes_and_works_without_the_role(
    migrated: Engine, database_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    role = database_settings.watchdog_postgres_user
    run_alembic(migrated, "downgrade", "0027")
    try:
        assert granted_columns(migrated, role) == {}
        monkeypatch.setenv("WATCHDOG_POSTGRES_USER", "no_such_role")
        run_alembic(migrated, "upgrade", "head")
        assert granted_columns(migrated, role) == {}
        run_alembic(migrated, "downgrade", "0027")
    finally:
        monkeypatch.delenv("WATCHDOG_POSTGRES_USER", raising=False)
        run_alembic(migrated, "upgrade", "head")
    assert granted_columns(migrated, role) == GRANTED


@pytest.fixture
async def redis_reader(database_settings: Settings) -> AsyncIterator[Redis]:
    client = Redis(
        host=database_settings.redis_host,
        port=database_settings.redis_port,
        username=database_settings.watchdog_redis_user,
        password=database_settings.watchdog_redis_password.get_secret_value(),
    )
    try:
        yield client
    finally:
        await client.aclose()


async def test_the_redis_user_reads_the_daily_counters_only(redis_reader: Redis) -> None:
    assert await redis_reader.ping()
    await redis_reader.mget("eshop:gk:ai:mock:day:20270101", "eshop:gk:out:x:req:d:20270101")
    for key in ("eshop:session:x", "eshop:rl:signin:x", "eshop:gk:ai:mock:session:x", "other"):
        with pytest.raises(NoPermissionError):
            await redis_reader.mget(key)


@pytest.mark.parametrize(
    "command",
    [
        ("SET", "eshop:gk:ai:mock:day:20270101", "0"),
        ("DEL", "eshop:gk:ai:mock:day:20270101"),
        ("INCRBY", "eshop:gk:ai:mock:day:20270101", "1"),
        ("KEYS", "*"), ("SCAN", "0"), ("INFO",), ("CONFIG", "GET", "*"), ("FLUSHALL",),
        ("ACL", "LIST"), ("CLIENT", "LIST"), ("EVAL", "return 1", "0"), ("PUBLISH", "x", "y"),
        ("DBSIZE",), ("SHUTDOWN",),
    ],
)  # fmt: skip
async def test_the_redis_user_may_do_nothing_else(
    redis_reader: Redis, command: tuple[str, ...]
) -> None:
    with pytest.raises(NoPermissionError):
        await redis_reader.execute_command(*command)
