"""Keyword matching and the narrow facet subquery (ADR-0011): SQLAlchemy
expressions with bound parameters only."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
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
from app.modules.catalog.params import MAX_RESULT_WINDOW
from app.modules.catalog.query_text import KeywordQuery
from app.modules.inventory import Availability, availability_rows

# Bounds per-request work. Equal to the deepest page a client may request, so at the
# PRD catalog scale (10,000 products) every match is kept. When more products match,
# only the most relevant are listed, counted and faceted (before every other filter)
# and the response says so (`Pagination.total_items_capped`).
MAX_KEYWORD_MATCHES = MAX_RESULT_WINDOW


@dataclass(frozen=True, slots=True)
class KeywordMatches:
    ids: list[int]
    capped: bool


async def keyword_matches(session: AsyncSession, query: KeywordQuery) -> KeywordMatches:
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
        .limit(MAX_KEYWORD_MATCHES + 1)
    )
    ids = list((await session.scalars(statement)).all())
    return KeywordMatches(ids[:MAX_KEYWORD_MATCHES], len(ids) > MAX_KEYWORD_MATCHES)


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
