"""PostgreSQL integration fixtures (SHOP-023, SHOP-029, ADR-0011).

Connection settings come from the environment (CI) or the repository `.env`
(local), read once before per-test isolation removes them. The database name
must end in `_test`, so these tests can never touch development data.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError

from app.core.settings import REPOSITORY_ENV_FILE, Settings
from app.database.urls import connect_args, migration_url

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
REQUIRED = os.environ.get("REQUIRE_DATABASE_TESTS") == "1"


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
    return base.model_copy(update={"app_env": "test", "postgres_db": name})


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
