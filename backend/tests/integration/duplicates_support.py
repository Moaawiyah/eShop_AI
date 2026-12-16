"""Helpers for the probable duplicate review tests (SHOP-061): a catalog with one known product,
a second feed holding a look-alike, an unrelated row and an invalid row."""

from __future__ import annotations

from typing import Any

from app.core.settings import Settings
from app.database.engine import Database
from tests.integration.auth_support import CsrfClient
from tests.integration.imports_support import (
    IMPORTS,
    confirm,
    csv_text,
    make_catalog,
    row,
    upload,
    work,
)

KNOWN = "Acme Pro Laptop 15 Inch"
LOOKALIKE = "Acme Pro Laptop 15 Inch 2026"
UNRELATED = "Zephyr Gaming Notebook"


async def run_import(
    client: CsrfClient, settings: Settings, rows: list[dict[str, Any]], source: str
) -> dict[str, Any]:
    """Dry-run, confirm and work off one file; returns the finished import."""
    report = (await upload(client, csv_text(rows), source=source)).json()
    accepted = await confirm(client, report["upload_id"])
    assert accepted.status_code == 202, accepted.text
    await work(settings)
    detail: dict[str, Any] = (await client.get(f"{IMPORTS}/{accepted.json()['id']}")).json()
    return detail


async def held_import(client: CsrfClient, settings: Settings) -> dict[str, Any]:
    """Feed A creates the known product; feed B holds a look-alike, creates one, fails one."""
    await make_catalog(Database(settings))
    first = await run_import(client, settings, [row(1, name=KNOWN, mpn="A-1")], "feed-a")
    assert first["counts"]["created"] == 1
    rows = [
        row(1, name=LOOKALIKE, mpn="B-1"),
        row(2, name=UNRELATED, mpn="B-2"),
        row(3, name="Bad price", mpn="B-3", price_cents="12.50"),
    ]
    return await run_import(client, settings, rows, "feed-b")


def duplicates_url(import_id: int, suffix: str = "") -> str:
    return f"{IMPORTS}/{import_id}/duplicates{suffix}"
