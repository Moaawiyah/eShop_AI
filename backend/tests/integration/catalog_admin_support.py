"""Helpers for the catalog administration tests: payloads and API shortcuts."""

from __future__ import annotations

from typing import Any

import httpx2 as httpx
from sqlalchemy import Engine, text

from app.api.security_audit_rules import ACTIONS as SECURITY_ACTIONS
from tests.integration.admin_support import ADMIN
from tests.integration.auth_support import CsrfClient

IMAGE = {
    "url": "/demo/placeholders/audio.svg",
    "alt_text": "A product photo",
    "attribution": "eShop_AI synthetic placeholder image",
}
CATEGORIES = f"{ADMIN}/categories"
PRODUCTS = f"{ADMIN}/products"


def product_body(category_id: int, **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "sku": "SKU-1",
        "slug": "widget",
        "name": "Widget",
        "description": "A synthetic widget.",
        "brand": "Acme",
        "category_id": category_id,
        "price_cents": 1999,
        "images": [IMAGE],
    }
    return {**body, **over}


async def make_category(
    client: CsrfClient, slug: str = "audio", parent_id: int | None = None
) -> dict[str, Any]:
    response = await client.post(
        CATEGORIES, json={"slug": slug, "name": slug.title(), "parent_id": parent_id}
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def make_product(client: CsrfClient, category_id: int, **over: Any) -> dict[str, Any]:
    response = await client.post(PRODUCTS, json=product_body(category_id, **over))
    assert response.status_code == 201, response.text
    return dict(response.json())


async def set_status(client: CsrfClient, product: dict[str, Any], status: str) -> httpx.Response:
    return await client.post(
        f"{PRODUCTS}/{product['id']}/status",
        json={"status": status, "updated_at": product["updated_at"]},
    )


async def publish(client: CsrfClient, product: dict[str, Any]) -> dict[str, Any]:
    response = await set_status(client, product, "active")
    assert response.status_code == 200, response.text
    return dict(response.json())


async def set_attributes(
    client: CsrfClient, category: dict[str, Any], attributes: list[dict[str, Any]]
) -> httpx.Response:
    return await client.put(
        f"{CATEGORIES}/{category['id']}/attributes",
        json={"updated_at": category["updated_at"], "attributes": attributes},
    )


def attribute(key: str = "ram_gb", data_type: str = "numeric", **over: Any) -> dict[str, Any]:
    return {"key": key, "name": key, "data_type": data_type, **over}


def audit_rows(engine: Engine, action: str | None = None) -> list[dict[str, Any]]:
    """Entries of one action, or of all back-office writes (security entries of refusals,
    FR-PLAT-011, are not writes and are tested in `test_security_audit*.py`)."""
    sql = "SELECT action, target_type, target_id, actor_label, changes FROM audit_events"
    params: dict[str, Any] = {}
    if action:
        sql += " WHERE action = :a"
        params["a"] = action
    with engine.connect() as conn:
        rows = conn.execute(text(sql + " ORDER BY id"), params).mappings().all()
    return [dict(row) for row in rows if action or row["action"] not in SECURITY_ACTIONS]
