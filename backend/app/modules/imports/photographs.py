"""Photographs of a verified import (SHOP-128, ADR-0018, FR-IMP-022/027).

The storefront never hotlinks: instead of storing the remote URL on the product, the import
enqueues the existing worker job `ingest_image`, which fetches, re-encodes and stores the file
and records its licence, author and source page. The verified file is authoritative: a changed
or withdrawn photograph (for example after a licence recheck) leaves the product in the batch
transaction, and a `sweep` job deletes its file. The product records which photograph is wanted, so
a job queued by an older import stores nothing. Enqueued in the batch transaction; the key names
the import, so a re-executed import enqueues nothing twice and a restored photograph is fetched
again.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog import ProductImageIngest
from app.modules.catalog.import_models import ImportAction, ImportImage, ProductUpsert, RowOutcome
from app.modules.imports.images import JOB_INGEST_IMAGE, photograph_ref
from app.platform.jobs import JobQueue

WRITTEN = frozenset({ImportAction.CREATED, ImportAction.UPDATED, ImportAction.UNCHANGED})


def ingest_payload(product_id: int, image: ImportImage) -> dict[str, Any]:
    return {
        "product_id": product_id,
        "source_url": image.url,
        "license": image.license,
        "attribution": image.attribution,
        "alt_text": image.alt_text,
        "source_page_url": image.source_page_url,
        "replace": True,
    }


async def sync_photographs(
    session: AsyncSession,
    queue: JobQueue,
    import_id: int,
    rows: Sequence[ProductUpsert],
    outcomes: Sequence[RowOutcome],
) -> None:
    """Enqueue or remove the photograph of every product the batch confirmed."""
    images = {row.row_number: row.image for row in rows}
    catalog = ProductImageIngest(session)
    for outcome in outcomes:
        if outcome.product_id is None or outcome.action not in WRITTEN:
            continue
        product_id = outcome.product_id
        image = images[outcome.row_number]
        payload = None if image is None else ingest_payload(product_id, image)
        changed = await catalog.want(product_id, photograph_ref(payload) if payload else None)
        # Gone in this transaction, even when the new photograph can never be downloaded: the
        # old one may have been withdrawn for its licence. The placeholder covers the gap.
        dropped = await catalog.keep_only(product_id, image.url if image else None)
        key = f"photograph:{import_id}:{product_id}"
        if changed or dropped:
            sweep = {"product_id": product_id, "sweep": True}
            await queue.enqueue(session, JOB_INGEST_IMAGE, sweep, f"{key}:sweep")
        if image is None or payload is None or await catalog.is_current(product_id, image):
            continue
        await queue.enqueue(session, JOB_INGEST_IMAGE, payload, key)
