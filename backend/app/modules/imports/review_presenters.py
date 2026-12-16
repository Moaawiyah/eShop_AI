"""Review queue rows to API models (SHOP-061). Text is plain, bounded data."""

from __future__ import annotations

from app.modules.imports.models import DuplicateCandidate
from app.modules.imports.presenters import MAX_REASON
from app.modules.imports.review_schemas import (
    DuplicateCandidateResponse,
    ExistingProduct,
    IncomingRow,
)


def candidate_response(c: DuplicateCandidate) -> DuplicateCandidateResponse:
    return DuplicateCandidateResponse(
        id=c.id,
        row=c.row_number,
        status=c.status,  # type: ignore[arg-type]
        score=float(c.score),
        incoming=IncomingRow(
            external_id=c.incoming_external_id[:MAX_REASON],
            name=c.incoming_name[:MAX_REASON],
            brand=c.incoming_brand[:MAX_REASON],
            price_cents=c.incoming_price_cents,
        ),
        existing=ExistingProduct(
            product_id=c.candidate_product_id,
            sku=c.candidate_sku,
            name=c.candidate_name[:MAX_REASON],
            price_cents=c.candidate_price_cents,
        ),
        decided_by=c.decided_by,
        decided_at=c.decided_at,
        retried_by=c.retry_job_id,
    )
