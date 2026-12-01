"""Demo data command: `uv run python -m app.seed demo` (from backend/), SHOP-025.

Composition level, like `bootstrap.py`. Runs as the application role and
refuses production and performance-test databases.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections.abc import Sequence
from dataclasses import asdict

from app.core.logging import configure_logging
from app.core.settings import Settings, get_settings
from app.database.engine import Database
from app.modules.catalog.seeding import CatalogSeeder

logger = logging.getLogger(__name__)

EXIT_REFUSED = 1


def refusal_reason(settings: Settings) -> str | None:
    if settings.app_env == "production":
        return "Refusing to seed demo data in the production environment"
    if settings.postgres_db.endswith("_perf"):
        return "Refusing to seed demo data into a performance-test database"
    return None


async def seed_demo(settings: Settings) -> None:
    database = Database(settings)
    try:
        async with database.session() as session:
            summary = await CatalogSeeder(session).seed()
    finally:
        await database.dispose()
    logger.info("Demo data seeded", extra=asdict(summary))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.seed", description="Load seed data.")
    parser.add_argument("dataset", choices=["demo"], help="the synthetic demo dataset")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    build_parser().parse_args(argv)  # unknown arguments: usage message, exit code 2
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    reason = refusal_reason(settings)
    if reason:
        logger.error(reason)
        return EXIT_REFUSED
    asyncio.run(seed_demo(settings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
