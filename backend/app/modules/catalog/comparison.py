"""Product comparison read model (FR-CMP, SHOP-065): aligned specification rows.

Public interface for the AI tools (`CatalogService.compare`); no HTTP endpoint uses it.
Availability is a category, never a stock count (FR-CAT-010, AC-029): the models carry
no numeric stock field at all.
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import Field

from app.modules.catalog.schemas import Model, ProductSummary, Specification

MAX_COMPARE = 4  # FR-CMP-001


class ComparisonRow(Model):
    key: str
    name: str
    unit: str | None
    cells: list[Specification | None] = Field(
        description="One cell per product, in product order; null when it lacks the attribute."
    )
    differs: bool = Field(description="True when the products do not all show the same value.")


class ProductComparison(Model):
    products: list[ProductSummary] = Field(description="Active products, in the requested order.")
    rows: list[ComparisonRow] = Field(
        description="Union of the products' attributes; first appearance sets the order."
    )


def align(
    products: Sequence[ProductSummary], specs: Sequence[Sequence[Specification]]
) -> ProductComparison:
    """Align each product's specifications by attribute key (category order kept)."""
    order: list[str] = []
    first: dict[str, Specification] = {}
    for product_specs in specs:
        for spec in product_specs:
            if spec.key not in first:
                first[spec.key] = spec
                order.append(spec.key)
    rows: list[ComparisonRow] = []
    for key in order:
        cells = [next((s for s in product if s.key == key), None) for product in specs]
        shown = {cell.display if cell else None for cell in cells}
        rows.append(
            ComparisonRow(
                key=key,
                name=first[key].name,
                unit=first[key].unit,
                cells=cells,
                differs=len(shown) > 1,
            )
        )
    return ProductComparison(products=list(products), rows=rows)
