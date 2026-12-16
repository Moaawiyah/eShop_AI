"""Probable duplicates found by an import run (SHOP-061, FR-IMP-009): rows held for review.

A held row is counted as skipped and is NEVER merged or imported until a person decides.
This module only turns catalog outcomes into review-queue rows.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from app.modules.catalog.import_models import ImportAction, ProductUpsert, RowOutcome
from app.modules.imports.models import DuplicateCandidate


def candidates_of(
    import_id: int, rows: Sequence[ProductUpsert], outcomes: Sequence[RowOutcome]
) -> list[DuplicateCandidate]:
    by_number = {r.row_number: r for r in rows}
    held: list[DuplicateCandidate] = []
    for outcome in outcomes:
        similar = outcome.similar
        row = by_number.get(outcome.row_number)
        if outcome.action is not ImportAction.PROBABLE_DUPLICATE or similar is None or row is None:
            continue
        held.append(
            DuplicateCandidate(
                import_job_id=import_id,
                row_number=row.row_number,
                incoming_external_id=row.external_id,
                incoming_name=row.name,
                incoming_brand=row.brand,
                incoming_price_cents=row.price_cents,
                candidate_product_id=similar.product_id,
                candidate_sku=similar.sku,
                candidate_name=similar.name,
                candidate_price_cents=similar.price_cents,
                score=Decimal(str(similar.score)),
            )
        )
    return held
