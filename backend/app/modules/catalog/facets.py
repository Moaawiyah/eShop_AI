"""Facet count queries (FR-SRCH-003 to 005, AC-006). Each facet applies every
filter group except its own (ADR-0011); all values are bound parameters."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy import Executable, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.categories import AttributeRow, CategoryTree
from app.modules.catalog.domain import format_spec_value
from app.modules.catalog.filters import FilterSet
from app.modules.catalog.models import Brand, ProductSpec
from app.modules.catalog.schemas import AttributeFacet, Facets, FacetValue, PriceRange
from app.modules.catalog.search_queries import matching_products

MAX_FACET_VALUES = 30
RATING_THRESHOLDS = (4, 3, 2, 1)
AVAILABILITY_LABELS = {
    "in_stock": "In stock",
    "low_stock": "Low stock",
    "out_of_stock": "Out of stock",
}


class FacetQueries:
    def __init__(self, session: AsyncSession, *, ratings: bool = True) -> None:
        self._session = session
        self._ratings = ratings

    async def _rows(self, query: Executable) -> list[Any]:
        return list(await self._session.execute(query))

    async def facets(
        self,
        filters: FilterSet,
        tree: CategoryTree,
        parent_id: int | None,
        attributes: Sequence[AttributeRow],
    ) -> Facets:
        return Facets(
            categories=await self._categories(filters, tree, parent_id),
            brands=await self._brands(filters),
            availability=await self._availability(filters),
            rating=await self._rating(filters) if self._ratings else [],
            price=await self._price(filters),
            attributes=[await self._attribute(filters, a) for a in attributes if a.filterable],
        )

    async def _categories(
        self, filters: FilterSet, tree: CategoryTree, parent_id: int | None
    ) -> list[FacetValue]:
        children = tree.children(parent_id)
        if not children:
            return []
        matching = matching_products(filters.all())
        rows = await self._rows(
            select(matching.c.category_id, func.count()).group_by(matching.c.category_id)
        )
        counts = dict.fromkeys((c.id for c in children), 0)
        depth = len(tree.path(parent_id)) if parent_id is not None else 0
        for category_id, count in rows:
            path = tree.path(category_id)
            if len(path) > depth and path[depth].id in counts:
                counts[path[depth].id] += count
        return [FacetValue(value=c.slug, label=c.name, count=counts[c.id]) for c in children]

    async def _brands(self, filters: FilterSet) -> list[FacetValue]:
        matching = matching_products(filters.excluding("brand"))
        query = (
            select(Brand.slug, Brand.name, func.count())
            .join(matching, matching.c.brand_id == Brand.id)
            .group_by(Brand.slug, Brand.name)
            .order_by(Brand.name, Brand.slug)
        )
        return [FacetValue(value=s, label=n, count=c) for s, n, c in await self._rows(query)]

    async def _availability(self, filters: FilterSet) -> list[FacetValue]:
        matching = matching_products(filters.excluding("availability"))
        column = matching.c.availability
        counts = dict(await self._rows(select(column, func.count()).group_by(column)))
        return [
            FacetValue(value=value, label=label, count=counts.get(value, 0))
            for value, label in AVAILABILITY_LABELS.items()
        ]

    async def _rating(self, filters: FilterSet) -> list[FacetValue]:
        matching = matching_products(filters.excluding("rating"))
        average = matching.c.rating_average
        query = select(*(func.count().filter(average >= n) for n in RATING_THRESHOLDS))
        counts = (await self._rows(query))[0]
        return [
            FacetValue(value=str(n), label=f"{n} {'star' if n == 1 else 'stars'} & up", count=count)
            for n, count in zip(RATING_THRESHOLDS, counts, strict=True)
        ]

    async def _price(self, filters: FilterSet) -> PriceRange:
        matching = matching_products(filters.excluding("price"))
        price = matching.c.price_cents
        low, high = (await self._rows(select(func.min(price), func.max(price))))[0]
        return PriceRange(min_cents=low, max_cents=high)

    async def _attribute(self, filters: FilterSet, attribute: AttributeRow) -> AttributeFacet:
        matching = matching_products(filters.excluding(f"attr.{attribute.key}"))
        column = {
            "numeric": ProductSpec.value_numeric,
            "text": ProductSpec.value_text,
            "boolean": ProductSpec.value_bool,
        }[attribute.data_type]
        query = (
            select(column, func.count())
            .join(matching, matching.c.id == ProductSpec.product_id)
            .where(ProductSpec.attribute_id == attribute.id)
            .group_by(column)
            .order_by(func.count().desc(), column)
            .limit(MAX_FACET_VALUES)
        )
        values = [
            FacetValue(value=_param(v), label=format_spec_value(v, attribute.unit), count=c)
            for v, c in await self._rows(query)
        ]
        if attribute.data_type == "numeric":
            values.sort(key=lambda f: Decimal(f.value))
        return AttributeFacet(
            key=attribute.key,
            name=attribute.name,
            data_type=attribute.data_type,  # type: ignore[arg-type]  # checked by the schema
            unit=attribute.unit,
            values=values,
        )


def _param(value: Decimal | str | bool) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return format(value.normalize(), "f") if isinstance(value, Decimal) else value
