"""Probable-duplicate lookup for the catalog import (SHOP-061, FR-IMP-009; ADR-0011 `pg_trgm`).

Finds the existing product whose normalised title is most similar to an imported row's title.
Scope: the same brand and the same category, and only products of ANOTHER source (a source's own
products are told apart by their external IDs, which the import already matches). The result is
a hint for a person to review; nothing is merged here.
"""

from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.import_models import SimilarProduct
from app.modules.catalog.models import Product

_NON_WORD = re.compile(r"[^a-z0-9]+")


def normalise_title(title: str) -> str:
    """Lower case, punctuation and repeated spaces folded: `Acme  X-1 (Pro)` -> `acme x 1 pro`."""
    return _NON_WORD.sub(" ", title.casefold()).strip()


async def most_similar(
    session: AsyncSession,
    *,
    title: str,
    brand_id: int,
    category_id: int,
    source: str,
    threshold: float,
) -> SimilarProduct | None:
    """The best match with `similarity >= threshold`, ties broken by the lowest product ID."""
    wanted = normalise_title(title)
    if not wanted:
        return None
    normalised = func.btrim(func.regexp_replace(func.lower(Product.name), "[^a-z0-9]+", " ", "g"))
    score = func.similarity(normalised, wanted).label("score")
    row = (
        await session.execute(
            select(Product.id, Product.sku, Product.name, Product.price_cents, score)
            .where(
                Product.brand_id == brand_id,
                Product.category_id == category_id,
                Product.source != source,
                func.similarity(normalised, wanted) >= threshold,
            )
            .order_by(score.desc(), Product.id)
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    return SimilarProduct(row.id, row.sku, row.name, row.price_cents, round(float(row.score), 4))
