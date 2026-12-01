"""Keyword matching and the narrow facet subquery (ADR-0011): SQLAlchemy
expressions with bound parameters only."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.domain import ProductStatus
from app.modules.catalog.filters import (
    CANDIDATE_THRESHOLD,
    keyword_candidates,
    keyword_match,
    keyword_rank,
)
from app.modules.catalog.models import Product
from app.modules.catalog.query_text import KeywordQuery
from app.modules.inventory import Availability, availability_rows

# Only the most relevant matches are listed, counted and faceted. The cap is applied
# before every other filter, so facet counts still equal the filtered results.
MAX_KEYWORD_MATCHES = 1_000


async def keyword_matches(session: AsyncSession, query: KeywordQuery) -> list[int]:
    """IDs of the most relevant active products matching the keywords, best first.

    Evaluated once per request: whole-query trigram similarity cannot use an
    index, so it runs only on rows the index-backed prefilter selects."""
    threshold = func.set_config("pg_trgm.word_similarity_threshold", str(CANDIDATE_THRESHOLD), True)
    await session.execute(select(threshold))
    statement = (
        select(Product.id)
        .where(
            Product.status == ProductStatus.ACTIVE.value,
            keyword_candidates(query),
            keyword_match(query),
        )
        .order_by(keyword_rank(query).desc(), Product.id.asc())
        .limit(MAX_KEYWORD_MATCHES)
    )
    return list((await session.scalars(statement)).all())


def matching_products(conditions: Sequence[ColumnElement[bool]]) -> Any:
    """Narrow subquery of active products passing the conditions (for facets)."""
    availability = availability_rows()
    return (
        select(
            Product.id,
            Product.brand_id,
            Product.category_id,
            Product.price_cents,
            Product.rating_average,
            func.coalesce(availability.c.availability, Availability.OUT_OF_STOCK.value).label(
                "availability"
            ),
        )
        .outerjoin(availability, availability.c.product_id == Product.id)
        .where(Product.status == ProductStatus.ACTIVE.value, *conditions)
        .subquery()
    )
