"""Read-only availability selectable for catalog queries (ADR-0011 exception).

Catalog listing and search queries may join this subquery to filter, sort
and facet by availability. It exposes the product ID and the availability
category only, never the stock count; the rule mirrors `availability_of`.
Products without an inventory row are out of stock (use an outer join and
`coalesce` with `Availability.OUT_OF_STOCK`).
"""

from __future__ import annotations

from sqlalchemy import Case, ColumnElement, Integer, Subquery, Text, case, column, select, table

from app.modules.inventory.domain import Availability


def availability_case(on_hand: ColumnElement[int], threshold: ColumnElement[int]) -> Case[str]:
    """SQL form of `availability_of` (the single place the rule is expressed in SQL)."""
    return case(
        (on_hand == 0, Availability.OUT_OF_STOCK.value),
        (on_hand <= threshold, Availability.LOW_STOCK.value),
        else_=Availability.IN_STOCK.value,
    )


# The view of migration 0023: the same rule in SQL, without the stock count. Catalog reads use it
# (not `inventory_items`) so the SELECT-only MCP database role needs no access to stock rows.
# Not part of the ORM metadata (Alembic owns it).
AVAILABILITY_VIEW = table(
    "product_availability", column("product_id", Integer), column("availability", Text)
)


def availability_rows() -> Subquery:
    """`(product_id, availability)` for every product with an inventory row."""
    view = AVAILABILITY_VIEW.c
    return select(view.product_id, view.availability).subquery("availability")
