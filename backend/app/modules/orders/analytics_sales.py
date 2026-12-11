"""Product and category sales for the analytics page (FR-ADM-013); ARCHITECTURE 8.2.

Only revenue orders in the half-open UTC range count. Product figures use the `order_items`
snapshots (SKU and name at purchase); category figures attribute each line to the product's
CURRENT top-level category (see `category_performance`). `products` and `categories` are reached
through the schema-level table references, never by importing the catalog module.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.base import Base
from app.modules.orders.analytics import revenue_window
from app.modules.orders.models import Order, OrderItem

TOP_LIMIT_MAX = 20
CATEGORY_LIMIT = 50


@dataclass(frozen=True, slots=True)
class ProductSales:
    product_id: int
    sku: str
    name: str
    units: int
    revenue_cents: int


@dataclass(frozen=True, slots=True)
class CategorySales:
    category_id: int
    name: str
    revenue_cents: int
    units: int
    order_count: int


def _latest(column: Any) -> Any:
    """Value from the most recent order line (highest id) of the group."""
    return func.array_agg(aggregate_order_by(column, OrderItem.id.desc()))[1]


def product_statement(start: datetime, end: datetime) -> Select[Any]:
    return (
        select(
            OrderItem.product_id,
            _latest(OrderItem.sku),
            _latest(OrderItem.product_name),
            func.sum(OrderItem.quantity),
            func.sum(OrderItem.line_total_cents),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .where(*revenue_window(start, end))
        .group_by(OrderItem.product_id)
    )


async def top_products(
    session: AsyncSession, start: datetime, end: datetime, limit: int, by: str
) -> list[ProductSales]:
    """Top `limit` (at most 20). Ties break on the other measure, then the lower product id."""
    columns = product_statement(start, end).selected_columns
    units, revenue = columns[3], columns[4]
    order = (revenue.desc(), units.desc()) if by == "revenue" else (units.desc(), revenue.desc())
    statement = product_statement(start, end).order_by(*order, OrderItem.product_id).limit(limit)
    rows = await session.execute(statement)
    return [ProductSales(p, sku, name, int(u), int(r)) for p, sku, name, u, r in rows]


async def category_performance(
    session: AsyncSession, start: datetime, end: datetime
) -> list[CategorySales]:
    """Per top-level (depth 0) category, highest revenue first, then lower category id.

    A line belongs to the root ancestor of the product's category at query time (via
    `product_id`), so a product moved since purchase is reported under its new category.
    """
    categories_table = Base.metadata.tables["categories"]
    products_table = Base.metadata.tables["products"]
    categories, products = categories_table.c, products_table.c
    tree = (
        select(categories.id.label("id"), categories.id.label("root_id"))
        .where(categories.parent_id.is_(None))
        .cte("tree", recursive=True)
    )
    child = categories_table.alias("child")
    tree = tree.union_all(select(child.c.id, tree.c.root_id).where(child.c.parent_id == tree.c.id))
    revenue = func.sum(OrderItem.line_total_cents)
    statement = (
        select(
            tree.c.root_id,
            categories.name,
            revenue,
            func.sum(OrderItem.quantity),
            func.count(OrderItem.order_id.distinct()),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .join(products_table, products.id == OrderItem.product_id)
        .join(tree, tree.c.id == products.category_id)
        .join(categories_table, categories.id == tree.c.root_id)
        .where(*revenue_window(start, end))
        .group_by(tree.c.root_id, categories.name)
        .order_by(revenue.desc(), tree.c.root_id)
        .limit(CATEGORY_LIMIT)
    )
    rows = await session.execute(statement)
    return [CategorySales(c, n, int(r), int(u), int(o)) for c, n, r, u, o in rows]
