"""Helpers for back-office order and customer tests."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, text

from app.core.settings import Settings
from tests.integration.admin_support import ADMIN, count
from tests.integration.commerce_support import customer_client, paid_order

ORDERS_URL = f"{ADMIN}/orders"
CUSTOMERS_URL = f"{ADMIN}/customers"


async def place_paid(settings: Settings, product_id: int, email: str, quantity: int = 2) -> str:
    """Register `email`, buy `quantity` units (approved payment) and return the order number."""
    async with customer_client(settings, email) as (_, client):
        return str((await paid_order(client, product_id, quantity))["order_number"])


def force_status(engine: Engine, order_number: str, status: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE orders SET status = :s WHERE order_number = :n"),
            {"s": status, "n": order_number},
        )


def stock_of(engine: Engine, product_id: int) -> int:
    return count(engine, "SELECT on_hand FROM inventory_items WHERE product_id = :p", p=product_id)


def audit_entries(engine: Engine, action: str) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT actor_id, target_type, target_id, changes FROM audit_events "
                "WHERE action = :a ORDER BY id"
            ),
            {"a": action},
        )
        return [dict(row._mapping) for row in rows]
