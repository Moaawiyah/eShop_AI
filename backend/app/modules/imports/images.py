"""The `ingest_image` job handler (SHOP-062, ADR-0018, FR-IMP image rules). Worker-only.

Payload: `{"product_id", "source_url", "license", "attribution", "alt_text"?}`. Checks run in
this order and every failure before the fetch makes NO request: ingestion enabled (an
ingestor was built) -> permitted licence and attribution recorded -> product exists -> not
already ingested for this `(product, source URL hash)`. Only then the shared client fetches
(SSRF guard and Gatekeeper inside), the image is re-encoded and stored, and its provenance
(licence, attribution, source URL, fetch time, sha256) is recorded. Idempotent: a repeated or
retried job records nothing twice (content-addressed key plus a unique index). A crash after the
fetch but before the record commits leaves only the content-addressed object (rewritten
identically by the re-execution); two concurrent executions race on the unique index and the
loser records nothing.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.errors import IntegrationError, PolicyDeniedError, SsrfBlocked, TransientError
from app.integrations.storage.ingest import ImageIngestor
from app.modules.catalog import IngestedImageRecord, ProductImageIngest
from app.platform.jobs import (
    JobContext,
    JobHandler,
    JobResult,
    PermanentJobError,
    TransientJobError,
    hold_lease,
)

logger = logging.getLogger(__name__)
JOB_INGEST_IMAGE = "ingest_image"
MAX_URL_LENGTH = 2048
MAX_TEXT_LENGTH = 300
Sessions = async_sessionmaker[AsyncSession]


def _text(payload: dict[str, Any], name: str, limit: int) -> str:
    value = payload.get(name)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise PermanentJobError(f"The job payload field '{name}' is missing or invalid.")
    return value.strip()


def _failure(error: IntegrationError) -> Exception:
    """Transient network errors retry; policy denials and bad images go to the DLQ."""
    if isinstance(error, TransientError):
        return TransientJobError("The image host was unavailable.")
    if isinstance(error, PolicyDeniedError):
        if error.retry_after is not None and not isinstance(error, SsrfBlocked):
            return TransientJobError("Image ingestion was deferred by the outbound policy.")
        return PermanentJobError(f"Image ingestion was refused ({error.reason}).")
    return PermanentJobError("The image was rejected.")


def ingest_image_handler(
    sessions: Sessions,
    ingestor: ImageIngestor | None,
    *,
    permitted_licenses: Collection[str],
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> JobHandler:
    permitted = frozenset(item.lower() for item in permitted_licenses)

    async def handle(context: JobContext) -> JobResult:
        if ingestor is None:
            raise PermanentJobError("Remote image ingestion is disabled.")
        payload = context.payload
        product_id = payload.get("product_id")
        if not isinstance(product_id, int) or isinstance(product_id, bool) or product_id < 1:
            raise PermanentJobError("The job payload has no product ID.")
        url = _text(payload, "source_url", MAX_URL_LENGTH)
        licence = _text(payload, "license", 40).lower()
        attribution = _text(payload, "attribution", MAX_TEXT_LENGTH)
        alt_text = str(payload.get("alt_text") or "Product image")[:MAX_TEXT_LENGTH]
        if licence not in permitted:
            logger.warning(
                "Image rejected: licence not permitted", extra={"job_id": context.job_id}
            )
            raise PermanentJobError("The image licence is not permitted.")
        async with sessions() as session:
            catalog = ProductImageIngest(session)
            if not await catalog.product_exists(product_id):
                raise PermanentJobError("The product no longer exists.")
            if await catalog.already_ingested(product_id, url):
                return JobResult(summary={"ingested": 0, "unchanged": 1})
        try:
            image = await ingestor.ingest(url, str(product_id))
        except IntegrationError as error:
            raise _failure(error) from None
        record = IngestedImageRecord(
            image.stored.key, image.stored.sha256, url, licence, attribution, alt_text, clock()
        )
        async with sessions() as session, session.begin():
            await hold_lease(session, context)  # a stale execution never records the image
            created = await ProductImageIngest(session).record(product_id, record)
        return JobResult(summary={"ingested": int(created), "unchanged": int(not created)})

    return handle
