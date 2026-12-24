"""Fixtures for the AI evaluation suites (SHOP-069).

The backend fixtures are reused, not copied: `tests.conftest` (environment isolation, the
no-outbound-network guard, log capture) and `tests.integration.conftest` (migrated
PostgreSQL test database, Redis check) are loaded as plugins. `backend/` is put on
`sys.path` so that `cd backend && pytest ../tests/ai` works without the backend ini file.

This directory is deliberately outside the backend coverage count (`pytest --collect-only`
in `backend/` only sees `backend/tests`); CI runs it in its own job.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

BACKEND = Path(__file__).resolve().parents[2] / "backend"
sys.path[:0] = [str(BACKEND), str(Path(__file__).parent)]

pytest_plugins = ["tests.conftest", "tests.integration.conftest"]

from ai_checks import LeakContext  # noqa: E402
from ai_data import dataset_versions  # noqa: E402
from ai_eval import leak_context  # noqa: E402
from ai_report import REPORT  # noqa: E402
from ai_truth import Truth, load_truth  # noqa: E402
from app.core.settings import Settings  # noqa: E402
from app.database.engine import Database  # noqa: E402
from app.model_registry import metadata  # noqa: E402
from app.modules.catalog.seeding import CatalogSeeder  # noqa: E402
from shopper_data import labels_sha256  # noqa: E402


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "ai_eval: AI evaluation and prompt-injection suites")
    # The no-network guard allows the configured PostgreSQL and Redis endpoints. It reads them
    # once; prime it now, before per-test environment isolation removes the variables.
    from tests.no_network import configured_endpoints

    configured_endpoints()


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    here = Path(__file__).parent
    for item in items:
        if here in item.path.parents:
            item.add_marker(pytest.mark.ai_eval)


def pytest_sessionfinish(session: pytest.Session) -> None:
    if REPORT.cases or REPORT.latencies:
        REPORT.versions = {**dataset_versions(), "shopper_labels": labels_sha256()[:12]}
        REPORT.write()


@pytest.fixture(scope="session")
def demo_catalog(migrated: Engine, database_settings: Settings) -> Engine:
    """The synthetic demo catalog (530 active products) seeded once into the test database."""
    assert database_settings.postgres_db.endswith("_test")
    tables = ", ".join(table.name for table in metadata.sorted_tables)
    with migrated.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))

    async def seed() -> None:
        database = Database(database_settings)
        try:
            async with database.session() as session:
                await CatalogSeeder(session).seed()
        finally:
            await database.dispose()

    asyncio.run(seed())
    return migrated


@pytest.fixture
def truth(demo_catalog: Engine) -> Truth:
    """Database truth read fresh for each test (so per-test poisoned products are included)."""
    return load_truth(demo_catalog)


@pytest.fixture
def leak_ctx() -> LeakContext:
    """The canary and system prompt the assistant must never reveal (from the module under test)."""
    from app.modules.ai.prompts import CANARY, SYSTEM_PROMPT

    return leak_context(CANARY, SYSTEM_PROMPT)
