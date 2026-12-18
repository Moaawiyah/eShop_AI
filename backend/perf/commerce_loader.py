"""Load the synthetic customers and historical orders (SHOP-081, PRD 14.1 dataset).

Library functions only: the caller owns the transaction and the guard (`perf.guard`). Customers
are ordinary active accounts that share ONE password supplied at run time (never stored in the
repository or the dataset files); only its Argon2id hash is written. Orders copy sku, name and
price from the loaded catalog, so `load_dataset` must have run first. Historical orders do not
change stock: they are a read-model baseline for the order-history queries.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.model_registry import metadata
from app.modules.catalog.models import Product
from app.modules.orders.models import Order, OrderItem, OrderStatusEvent
from app.modules.payments.models import SimulatedPayment
from app.modules.users.models import User
from perf.dataset import Dataset
from perf.guard import ensure_clearable
from perf.loader import batches, table
from perf.products import Record

CUSTOMER_EMAIL_SUFFIX = "@example.test"  # RFC 2606: perf customers only; the admin uses `.invalid`
CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
SHIPPING_ADDRESS = {
    "full_name": "Perf Customer",
    "line1": "1 Synthetic Way",
    "city": "Testville",
    "region": "CA",
    "postal_code": "94000",
    "country_code": "US",
}
# Children first; the tables are cleared only in `*_perf` or `*_test` databases.
COMMERCE_TABLES = (
    "inventory_movements",
    "simulated_payments",
    "order_status_events",
    "order_items",
    "orders",
    "cart_items",
    "carts",
    "wishlist_items",
)


def order_number(number: int) -> str:
    """Deterministic number in the production format: `ES-` plus 10 Crockford characters."""
    digest = hashlib.sha256(f"perf-order|{number}".encode()).digest()
    return "ES-" + "".join(CROCKFORD[b % 32] for b in digest[:10])


def moment(value: str) -> datetime:
    return datetime.fromisoformat(value)


async def clear_commerce(session: AsyncSession) -> None:
    """Delete carts, orders, payments, stock movements and the perf customers."""
    await ensure_clearable(session)
    for name in COMMERCE_TABLES:
        await session.execute(delete(metadata.tables[name]))
    await session.execute(delete(User).where(User.email.like(f"%{CUSTOMER_EMAIL_SUFFIX}")))


async def load_customers(
    session: AsyncSession, customers: Sequence[Record], password_hash: str
) -> dict[str, int]:
    """External customer id -> user id."""
    rows = [
        {
            "email": c["email"],
            "display_name": c["display_name"],
            "password_hash": password_hash,
            "created_at": moment(c["created_at"]),
        }
        for c in customers
    ]
    ids: dict[str, int] = {}
    for chunk in batches(rows):
        stmt = insert(table(User)).returning(User.id, User.email)
        by_email = {email: uid for uid, email in (await session.execute(stmt, list(chunk))).all()}
        ids |= by_email
    return {c["id"]: ids[c["email"]] for c in customers}


async def product_index(session: AsyncSession) -> dict[str, tuple[int, str]]:
    """Dataset external id -> (product id, name)."""
    result = await session.execute(select(Product.external_id, Product.id, Product.name))
    return {ext: (pid, name) for ext, pid, name in result.all() if ext}


def order_rows(order: Record, number: int, user_id: int) -> dict[str, Any]:
    key = f"perf-order-{number:06d}"
    request = hashlib.sha256(key.encode()).hexdigest()
    return {
        "order_number": order_number(number),
        "user_id": user_id,
        "status": order["status"],
        "subtotal_cents": order["subtotal_cents"],
        "shipping_cents": 0,
        "total_cents": order["total_cents"],
        "shipping_address": SHIPPING_ADDRESS,
        "shipping_method": "standard",
        "idempotency_key": key,
        "request_hash": request,
        "created_at": moment(order["created_at"]),
    }


async def load_orders(
    session: AsyncSession,
    orders: Sequence[Record],
    customer_ids: dict[str, int],
    products: dict[str, tuple[int, str]],
) -> None:
    """Orders with items, one status event each and an approved simulated payment."""
    for start in range(0, len(orders), 500):
        chunk = orders[start : start + 500]
        rows = [
            order_rows(o, start + i + 1, customer_ids[o["customer_id"]])
            for i, o in enumerate(chunk)
        ]
        stmt = insert(table(Order)).returning(Order.id, Order.order_number)
        returned = {num: oid for oid, num in (await session.execute(stmt, rows)).all()}
        ids = [returned[row["order_number"]] for row in rows]
        items = [
            {
                "order_id": oid,
                "product_id": products[line["product_external_id"]][0],
                "sku": line["sku"],
                "product_name": products[line["product_external_id"]][1],
                "unit_price_cents": line["unit_price_cents"],
                "quantity": line["quantity"],
                "line_total_cents": line["line_total_cents"],
            }
            for oid, order in zip(ids, chunk, strict=True)
            for line in order["lines"]
        ]
        events = [
            {"order_id": oid, "status": o["status"], "occurred_at": moment(o["created_at"])}
            for oid, o in zip(ids, chunk, strict=True)
        ]
        payments = [
            {
                "order_id": oid,
                "outcome": "approved",
                "amount_cents": o["total_cents"],
                "simulator_reference": f"perf-sim-{start + i + 1:06d}",
                "created_at": moment(o["created_at"]),
            }
            for i, (oid, o) in enumerate(zip(ids, chunk, strict=True))
        ]
        for model, values in (
            (OrderItem, items),
            (OrderStatusEvent, events),
            (SimulatedPayment, payments),
        ):
            await session.execute(insert(table(model)), values)


async def load_commerce(
    session: AsyncSession, dataset: Dataset, password_hash: str
) -> dict[str, int]:
    """Replace the perf customers and orders; the products must be loaded already."""
    await clear_commerce(session)
    customer_ids = await load_customers(session, dataset.customers, password_hash)
    await load_orders(session, dataset.orders, customer_ids, await product_index(session))
    return {
        "users": (await session.execute(select(func.count()).select_from(User))).scalar_one(),
        "orders": (await session.execute(select(func.count()).select_from(Order))).scalar_one(),
        "order_items": (
            await session.execute(select(func.count()).select_from(OrderItem))
        ).scalar_one(),
    }
