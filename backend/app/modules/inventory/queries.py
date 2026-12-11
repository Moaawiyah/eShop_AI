"""Read-only availability selectable for catalog queries (ADR-0011 exception).

Catalog listing and search queries may join this subquery to filter, sort
and facet by availability. It exposes the product ID and the availability
category only, never the stock count; the rule mirrors `availability_of`.
Products without an inventory row are out of stock (use an outer join and
`coalesce` with `Availability.OUT_OF_STOCK`).
"""

from __future__ import annotations

from sqlalchemy import Case, ColumnElement, Subquery, case, select

from app.modules.inventory.domain import Availability
from app.modules.inventory.models import InventoryItem


def availability_case(on_hand: ColumnElement[int], threshold: ColumnElement[int]) -> Case[str]:
    """SQL form of `availability_of` (the single place the rule is expressed in SQL)."""
    return case(
        (on_hand == 0, Availability.OUT_OF_STOCK.value),
        (on_hand <= threshold, Availability.LOW_STOCK.value),
        else_=Availability.IN_STOCK.value,
    )


def availability_rows() -> Subquery:
    """`(product_id, availability)` for every product with an inventory row."""
    item = InventoryItem.__table__.c
    availability = availability_case(item.on_hand, item.low_stock_threshold)
    return select(item.product_id, availability.label("availability")).subquery("availability")
