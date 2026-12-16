"""Synthetic, deterministic catalog served by the fixture source (no real products)."""

from __future__ import annotations

from typing import Any

PAGE_SIZE = 2
OBSERVED_AT = "2026-01-01T00:00:00Z"

PRODUCTS: list[dict[str, Any]] = [
    {"id": "fx-1001", "name": "Fixture Laptop 15", "brand": "Fixbrand", "category": "Laptops",
     "price_cents": 129900, "description": "Synthetic laptop", "sku": "FXL-15",
     "gtin": "4006381333931", "mpn": "FL-15"},
    {"id": "fx-1002", "name": "Fixture Phone Pro", "brand": "Fixbrand", "category": "Phones",
     "price_cents": 79900, "description": "Synthetic phone", "sku": "FXP-1"},
    {"id": "fx-1003", "name": "Fixture Earbuds", "brand": "Soundfix", "category": "Audio",
     "price_cents": 7900, "description": "Synthetic earbuds"},
    {"id": "fx-1004", "name": "Fixture Monitor 27", "brand": "Viewfix", "category": "Monitors",
     "price_cents": 24900, "description": "Synthetic monitor", "mpn": "VM-27"},
    {"id": "fx-1005", "name": "Fixture Keyboard", "brand": "Typefix", "category": "Accessories",
     "price_cents": 5900, "description": "Synthetic keyboard"},
]  # fmt: skip


def page(kind: str, cursor: str | None) -> dict[str, Any]:
    """One page of `products` or `prices`; cursors are `p<start index>`."""
    start = int(cursor[1:]) if cursor and cursor[1:].isdigit() else 0
    chunk = PRODUCTS[start : start + PAGE_SIZE]
    if kind == "prices":
        items: list[dict[str, Any]] = [
            {"id": p["id"], "price_cents": p["price_cents"], "observed_at": OBSERVED_AT}
            for p in chunk
        ]
    else:
        items = chunk
    more = start + PAGE_SIZE < len(PRODUCTS)
    return {"items": items, "next_cursor": f"p{start + PAGE_SIZE}" if more else None}
