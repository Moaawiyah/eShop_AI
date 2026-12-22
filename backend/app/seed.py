"""Seed commands (from backend/): `uv run python -m app.seed demo` (SHOP-025) loads the synthetic
dataset; `uv run python -m app.seed realworld` (SHOP-128) loads the taxonomy of the real catalog.

Composition level, like `bootstrap.py`. Runs as the application role and
refuses production and performance-test databases, and a database of the other catalog profile.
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
from app.core.settings_catalog import REALWORLD
from app.database.engine import Database
from app.modules.catalog.realworld_audit import CatalogAuditor
from app.modules.catalog.realworld_taxonomy import realworld_categories
from app.modules.catalog.seeding import CatalogSeeder, TaxonomySeeder

logger = logging.getLogger(__name__)

EXIT_REFUSED = 1


def refusal_reason(settings: Settings, dataset: str = "demo") -> str | None:
    if (dataset == REALWORLD) != (settings.catalog_profile == REALWORLD):
        return f"Refusing to seed {dataset!r}: CATALOG_PROFILE is {settings.catalog_profile!r}"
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


async def seed_realworld(settings: Settings) -> int:
    """Categories and attribute schemas only; products come from the verified import."""
    database = Database(settings)
    try:
        async with database.session() as session, session.begin():
            if await CatalogAuditor(session).synthetic_products():
                logger.error("Refusing: the database holds synthetic products")
                return EXIT_REFUSED
            categories = realworld_categories()
            category_ids, attribute_ids = await TaxonomySeeder(session, categories).seed()
    finally:
        await database.dispose()
    counts = {"categories": len(category_ids), "attributes": len(attribute_ids)}
    logger.info("Realworld taxonomy seeded", extra=counts)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.seed", description="Load seed data.")
    parser.add_argument(
        "dataset",
        choices=["demo", REALWORLD],
        help="the synthetic products, or the taxonomy of the real catalog",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)  # unknown arguments: usage message, exit code 2
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    reason = refusal_reason(settings, args.dataset)
    if reason:
        logger.error(reason)
        return EXIT_REFUSED
    if args.dataset == REALWORLD:
        return asyncio.run(seed_realworld(settings))
    asyncio.run(seed_demo(settings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
