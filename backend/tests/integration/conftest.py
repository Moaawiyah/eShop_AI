"""PostgreSQL integration fixtures (SHOP-023, SHOP-029, ADR-0011).

Connection settings come from the environment (CI) or the repository `.env`
(local), read once before per-test isolation removes them. The database name
must end in `_test`, so these tests can never touch development data.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import socket
from collections.abc import AsyncIterator, Callable, Coroutine, Iterator
from pathlib import Path
from typing import Any, NoReturn

import pytest
from alembic import command
from alembic.config import Config
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import REPOSITORY_ENV_FILE, Settings
from app.database.engine import Database
from app.database.redis import RedisStore
from app.database.urls import connect_args, migration_url
from app.model_registry import metadata
from tests.integration.database_cleanup import empty_tables
from tests.integration.security_audit_support import clear_audit_budgets

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
REQUIRED = os.environ.get("REQUIRE_DATABASE_TESTS") == "1"

RedisDown = Callable[..., Coroutine[Any, Any, NoReturn]]


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    here = Path(__file__).parent
    for item in items:
        if here in item.path.parents:
            item.add_marker(pytest.mark.integration)


@pytest.fixture(scope="session")
def database_settings() -> Settings:
    env_file = REPOSITORY_ENV_FILE if REPOSITORY_ENV_FILE.exists() else None
    base = Settings(_env_file=env_file)
    name = os.environ.get("TEST_POSTGRES_DB", f"{base.postgres_db}_test")
    if not name.endswith("_test"):
        pytest.exit(f"Refusing to run integration tests against {name!r}: needs a *_test database")
    # Shared Redis counters persist across tests and runs: ordinary tests get generous
    # limits; rate-limit and session-cap tests set their own.
    relaxed = {
        "rate_limit_signin_per_minute": 10_000,
        "rate_limit_signin_account_per_hour": 100_000,
        "rate_limit_registration_per_hour": 100_000,
        "rate_limit_search_per_minute": 100_000,
        "rate_limit_session_write_per_minute": 100_000,
        "rate_limit_guest_session_per_minute": 100_000,
        "rate_limit_guest_cart_write_per_minute": 100_000,
        # User IDs restart with the tables while their sessions stay in Redis.
        "session_max_per_user": 10_000,
    }
    return base.model_copy(update={"app_env": "test", "postgres_db": name, **relaxed})


@pytest.fixture(scope="session")
def migration_engine(database_settings: Settings) -> Iterator[Engine]:
    engine = create_engine(
        migration_url(database_settings), connect_args=connect_args(database_settings)
    )
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError:
        engine.dispose()
        if REQUIRED:
            raise
        pytest.skip("PostgreSQL test database unreachable (start it with docker compose)")
    yield engine
    engine.dispose()


def run_alembic(engine: Engine, action: str, revision: str) -> None:
    """Run `alembic upgrade|downgrade` on a connection the test controls."""
    config = Config(str(ALEMBIC_INI))
    config.attributes["configure_logging"] = False
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        getattr(command, action)(config, revision)


@pytest.fixture(scope="session")
def migrated(migration_engine: Engine) -> Engine:
    """The test database at the latest revision, rebuilt from base once per session."""
    run_alembic(migration_engine, "downgrade", "base")
    run_alembic(migration_engine, "upgrade", "head")
    return migration_engine


@pytest.fixture(autouse=True)
def require_database(migration_engine: Engine) -> None:
    """Every integration test skips (or fails in CI) when PostgreSQL is unreachable."""


@pytest.fixture(autouse=True)
def fresh_security_audit_budgets(database_settings: Settings) -> None:
    """The hourly flood bounds of security audit entries must not depend on earlier tests."""
    with contextlib.suppress(RedisConnectionError):  # tests needing Redis use `live_redis`
        asyncio.run(clear_audit_budgets(database_settings, "eshop:rl:secaudit-*"))


@pytest.fixture
def clean_tables(migrated: Engine, database_settings: Settings) -> Engine:
    """Empty every application table in the `_test` database before a test."""
    assert database_settings.postgres_db.endswith("_test")
    empty_tables(migrated, (table.name for table in metadata.sorted_tables))
    return migrated


@pytest.fixture
async def session(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[AsyncSession]:
    """An application-role session on the emptied test database."""
    database = Database(database_settings)
    try:
        async with database.session() as db_session:
            yield db_session
    finally:
        await database.dispose()


@pytest.fixture
async def live_redis(database_settings: Settings) -> None:
    """Skip (or fail with REQUIRE_DATABASE_TESTS=1) when the test Redis is unreachable."""
    redis = RedisStore(database_settings)
    reachable = await redis.ping()
    await redis.close()
    if not reachable:
        if REQUIRED:
            pytest.fail("Redis unreachable but REQUIRE_DATABASE_TESTS=1")
        pytest.skip("Redis unreachable (start it with docker compose)")


@pytest.fixture
def redis_down() -> RedisDown:
    """An async stand-in for any Redis-backed call: it raises a Redis connection error.

    Patch it over the call under test (`monkeypatch.setattr(target, "name", redis_down)`); it
    accepts any arguments, including `self` when it replaces a method on the class.
    """

    async def down(*_args: object, **_kwargs: object) -> NoReturn:
        raise RedisConnectionError("down")

    return down


@pytest.fixture
def free_port() -> int:
    """A loopback port nobody uses now (for a server started by the code under test)."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def watchdog_accounts(database_settings: Settings) -> None:
    """Skip (or fail in CI) when the Watchdog's own accounts do not exist (SHOP-090)."""
    passwords = (
        database_settings.watchdog_postgres_password,
        database_settings.watchdog_redis_password,
    )
    if not all(password.get_secret_value() for password in passwords):
        if REQUIRED:
            pytest.fail("WATCHDOG_*_PASSWORD is not set but database tests are required")
        pytest.skip("WATCHDOG_*_PASSWORD not set (docs/DEVELOPMENT.md section 8)")
