"""Synthetic customers and historical orders (files only until M3/M4 create the tables)."""

from __future__ import annotations

import random
from datetime import timedelta

from perf.names import person_name
from perf.products import BASE_DATE, MINUTES_PER_YEAR, Record, iso

ORDER_STATUSES = ("paid", "processing", "shipped", "delivered", "cancelled", "refunded")
ORDER_STATUS_WEIGHTS = (5, 5, 10, 70, 8, 2)
EMAIL_DOMAIN = "example.test"  # reserved by RFC 2606; never routable


def generate_customers(seed: int, count: int) -> list[Record]:
    rng = random.Random(f"{seed}:customers")
    return [
        {
            "id": f"perf-c{number:04d}",
            "display_name": person_name(rng),
            "email": f"customer{number:04d}@{EMAIL_DOMAIN}",
            "created_at": iso(
                BASE_DATE - timedelta(minutes=rng.randrange(1, 2 * MINUTES_PER_YEAR))
            ),
        }
        for number in range(1, count + 1)
    ]


def generate_orders(
    seed: int, count: int, customers: list[Record], products: list[Record]
) -> list[Record]:
    """Orders over purchasable (active) products; totals are integer cents without tax."""
    rng = random.Random(f"{seed}:orders")
    purchasable = [p for p in products if p["status"] == "active"]
    orders: list[Record] = []
    for number in range(1, count + 1):
        lines: list[Record] = []
        for product in rng.sample(purchasable, k=rng.randint(1, 4)):
            quantity = rng.randint(1, 3)
            unit = product["price_cents"]
            lines.append(
                {
                    "product_external_id": product["external_id"],
                    "sku": product["sku"],
                    "quantity": quantity,
                    "unit_price_cents": unit,
                    "line_total_cents": unit * quantity,
                }
            )
        subtotal = sum(line["line_total_cents"] for line in lines)
        orders.append(
            {
                "id": f"perf-o{number:05d}",
                "customer_id": rng.choice(customers)["id"],
                "created_at": iso(
                    BASE_DATE - timedelta(minutes=rng.randrange(1, MINUTES_PER_YEAR))
                ),
                "status": rng.choices(ORDER_STATUSES, weights=ORDER_STATUS_WEIGHTS)[0],
                "currency": "USD",
                "lines": lines,
                "subtotal_cents": subtotal,
                "total_cents": subtotal,
            }
        )
    return orders
