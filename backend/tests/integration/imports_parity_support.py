"""Run one file through the dry run and the import job and compare the two verdicts."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Engine, text

from app.core.settings import Settings
from tests.integration.auth_support import CsrfClient
from tests.integration.imports_support import (
    IMPORTS,
    confirm,
    csv_text,
    fetch,
    scalar,
    upload,
    work,
)

COLUMNS = [
    "external_id",
    "name",
    "brand",
    "category",
    "price_cents",
    "sku",
    "gtin",
    "mpn",
    "status",
    "spec.ram_gb",
]
CODE = "036000291452"  # a valid UPC-A; "0" + CODE is the same item as EAN-13
OTHER_CODE = "4006381333931"
THIRD_CODE = "5901234123457"
Verdict = tuple[dict[str, int], list[tuple[int, str, str]]]


def item(n: int, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "external_id": f"ext-{n}",
        "name": f"Parity Item {n}",
        "brand": "Acme",
        "category": "laptops",
        "price_cents": 10_000,
        "mpn": f"MPN-{n}",
    }
    return {**base, **over}


async def send(
    client: CsrfClient, rows: Sequence[dict[str, Any]], source: str, as_json: bool
) -> Any:
    if as_json:
        body = json.dumps(list(rows))
        return await upload(client, body, "rows.json", "application/json", source=source)
    return await upload(client, csv_text(rows, COLUMNS), source=source)


async def both(
    client: CsrfClient,
    settings: Settings,
    engine: Engine,
    rows: Sequence[dict[str, Any]],
    *,
    source: str = "file-import",
    batch: int = 100,
    as_json: bool = False,
) -> Verdict:
    """The verdict, asserted to be the same from the dry run and from the job."""
    response = await send(client, rows, source, as_json)
    assert response.status_code == 201, response.text
    report = response.json()
    started = (await confirm(client, report["upload_id"])).json()
    assert await work(settings, handler_batch=batch) >= 1
    job = (await client.get(f"{IMPORTS}/{started['id']}")).json()
    errors = (await client.get(f"{IMPORTS}/{started['id']}/errors?page_size=100")).json()
    planned = report["summary"]
    skipped = planned["would_skip"] + planned["duplicate_rows"] + planned["probable_duplicate_rows"]
    assert job["counts"] == {
        "created": planned["would_create"],
        "updated": planned["would_update"],
        "skipped": skipped,
        "failed": planned["invalid_rows"],
    }, (report["issues"], errors["items"])
    seen = [(e["row"], e["kind"], e["field"], e["reason"]) for e in errors["items"]]
    said = [(e["row"], e["kind"], e["field"], e["reason"]) for e in report["issues"]]
    assert sorted(seen, key=str) == sorted(said, key=str)
    counts = {
        "created": planned["would_create"],
        "updated": planned["would_update"],
        "skipped": skipped,
        "failed": planned["invalid_rows"],
    }
    return counts, sorted((e["row"], e["kind"], e["field"] or "") for e in report["issues"])


def verdict(
    created: int = 0, updated: int = 0, skipped: int = 0, failed: int = 0
) -> dict[str, int]:
    return {"created": created, "updated": updated, "skipped": skipped, "failed": failed}


def change(engine: Engine, sql: str, **params: Any) -> None:
    with engine.begin() as conn:
        conn.execute(text(sql), params)


def product(engine: Engine, external_id: str) -> tuple[Any, ...]:
    (found,) = fetch(
        engine,
        "SELECT name, price_cents, list_price_cents, gtin, status FROM products "
        "WHERE external_id = :e",
        e=external_id,
    )
    return found


def history_count(engine: Engine) -> int:
    return int(scalar(engine, "SELECT count(*) FROM price_history"))
