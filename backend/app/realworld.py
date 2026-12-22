"""Operator commands of the `realworld` catalog (SHOP-128): `uv run python -m app.realworld ...`

    check  --manifest DIR                 validate the local manifest; no database, no network
    import --manifest DIR --email ADDRESS dry-run and enqueue the manifest through the import
                                          pipeline, as that back-office user; the worker runs it
    stock                                 give never-stocked products their simulated stock
    audit                                 AC-058/AC-059 report; exit 1 when a rule is broken
    collect --source NAME --out DIR       manifest files from an approved open-data source
    photographs --manifest DIR --decisions FILE
                                          attach reviewed Wikimedia Commons photographs

All but `check` need `CATALOG_PROFILE=realworld`. The manifest is third-party material: it stays
in `.local-data/realworld/`, is never committed and never enters an image. Composition level,
like `manage.py` and `seed.py`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

import app.model_registry  # noqa: F401  (every table must be known to the mapper)
from app.core.logging import configure_logging
from app.core.permissions import Permission, parse_role, permissions_for
from app.core.settings import Settings, get_settings
from app.core.settings_catalog import REALWORLD
from app.database.engine import Database
from app.integrations.product_data import parsing
from app.integrations.product_data.csv_json import CsvJsonProductData
from app.integrations.product_data.realworld import (
    Manifest,
    ManifestError,
    import_document,
    load_manifest,
    simulated_stock,
)
from app.integrations.product_data.realworld.simulation import LOW_STOCK_THRESHOLD
from app.modules.auth.authorization import Actor
from app.modules.catalog.realworld_audit import CatalogAuditor
from app.modules.catalog.realworld_products import unstocked_products
from app.modules.imports.service import ImportService
from app.modules.imports.upload import build_upload
from app.modules.inventory import InventoryService
from app.modules.users import UsersService, normalize_email
from app.platform.jobs import JobQueue, RetryPolicy
from app.realworld_collect import COLLECTORS, attach_photographs, collect

logger = logging.getLogger(__name__)
EXIT_REFUSED = 1
SOURCE = "realworld"  # one source for the whole manifest: `(source, external_id)` is the identity


def manifest_summary(manifest: Manifest) -> dict[str, object]:
    return {
        "products": len(manifest.products),
        "with_photograph": manifest.with_photograph,
        "brands": len({p.brand for p in manifest.products}),
        "with_gtin": sum(p.gtin is not None for p in manifest.products),
        "specifications": sum(len(p.specs) for p in manifest.products),
        "by_category": dict(Counter(p.category for p in manifest.products).most_common()),
    }


async def _actor(session: AsyncSession, email: str) -> Actor | None:
    """The user with this address, when their roles allow imports."""
    users = UsersService(session)
    user = await users.get_by_email(normalize_email(email))
    if user is None:
        return None
    roles = frozenset(r for name in await users.roles.roles_of(user.id) if (r := parse_role(name)))
    permissions = permissions_for(roles)
    if Permission.IMPORTS_WRITE not in permissions:
        return None
    return Actor(user.id, roles, permissions, "")


async def import_manifest(
    session: AsyncSession, settings: Settings, manifest: Manifest, email: str
) -> int:
    actor = await _actor(session, email)
    if actor is None:
        logger.error("No account with this email may import products")
        return EXIT_REFUSED
    content = json.dumps(import_document(manifest), ensure_ascii=False).encode()
    service = ImportService(
        session,
        JobQueue(RetryPolicy(max_attempts=settings.job_max_attempts)),
        CsvJsonProductData(None, max_bytes=parsing.MAX_BYTES),
        settings,
        settings.catalog_image_hosts,
    )
    upload = build_upload("realworld-catalog.json", "application/json", content)
    file, result = await service.stage(actor, upload, SOURCE)
    for issue in result.issues[:50]:
        logger.warning(
            "Import issue",
            extra={"row": issue.row_number, "field": issue.field, "why": issue.reason},
        )
    for held in result.probable_duplicates[:50]:
        logger.warning(
            "Held for review", extra={"row": held.row_number, "similar_to": held.candidate_name}
        )
    if result.invalid_rows:
        logger.error("The manifest has invalid rows; nothing was enqueued")
        return EXIT_REFUSED
    job, _ = await service.confirm(actor, file.id)
    logger.info(
        "Import enqueued",
        extra={
            "import_id": job.id,
            "rows": result.total_rows,
            "would_create": result.would_create,
            "would_update": result.would_update,
            "would_skip": result.would_skip,
            "duplicates": result.duplicate_rows,
        },
    )
    return 0


async def simulate_stock(session: AsyncSession) -> int:
    """Only products nobody stocked or sold yet, so a repeated run changes nothing."""
    products = await unstocked_products(session)
    levels = [(pid, simulated_stock(ext), LOW_STOCK_THRESHOLD) for pid, ext in products]
    await InventoryService(session).set_stock_many(levels)
    await session.commit()
    logger.info("Simulated stock written", extra={"products": len(levels)})
    return 0


async def audit_catalog(session: AsyncSession) -> int:
    audit = await CatalogAuditor(session).run()
    sys.stdout.write(json.dumps(audit.report(), indent=2) + "\n")
    return EXIT_REFUSED if audit.problems else 0


async def _with_session(
    settings: Settings, action: Callable[[AsyncSession], Awaitable[int]]
) -> int:
    database = Database(settings)
    try:
        async with database.session() as session:
            return await action(session)
    finally:
        await database.dispose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.realworld", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="validate the local manifest")
    load = commands.add_parser("import", help="enqueue the manifest through the import pipeline")
    for command in (check, load):
        command.add_argument("--manifest", type=Path, required=True)
    load.add_argument("--email", required=True, help="back-office user the import is audited as")
    fetch = commands.add_parser("collect", help="read an approved open-data source")
    fetch.add_argument("--source", choices=sorted(COLLECTORS), required=True)
    fetch.add_argument("--out", type=Path, required=True)
    photos = commands.add_parser("photographs", help="attach reviewed Commons photographs")
    photos.add_argument("--manifest", type=Path, required=True)
    photos.add_argument("--decisions", type=Path, required=True)
    commands.add_parser("stock", help="write simulated stock for never-stocked products")
    commands.add_parser("audit", help="report sources, credits, reviews and counts")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    if args.command != "check" and settings.catalog_profile != REALWORLD:
        logger.error("Refusing: this command needs CATALOG_PROFILE=realworld")
        return EXIT_REFUSED
    if args.command in ("check", "import"):
        try:
            manifest = load_manifest(args.manifest)
        except ManifestError as error:
            logger.error("Invalid manifest: %s", error)
            return EXIT_REFUSED
        if args.command == "check":
            sys.stdout.write(json.dumps(manifest_summary(manifest), indent=2) + "\n")
            return 0
        return asyncio.run(
            _with_session(settings, lambda s: import_manifest(s, settings, manifest, args.email))
        )
    if args.command == "collect":
        return collect(settings, args.source, args.out)
    if args.command == "photographs":
        return attach_photographs(settings, args.manifest, args.decisions)
    action = simulate_stock if args.command == "stock" else audit_catalog
    return asyncio.run(_with_session(settings, action))


if __name__ == "__main__":
    sys.exit(main())
