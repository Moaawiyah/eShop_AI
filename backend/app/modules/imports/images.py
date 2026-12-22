"""The `ingest_image` job handler (SHOP-062, ADR-0018, FR-IMP image rules). Worker-only.

Payload: `{"product_id", "source_url", "license", "attribution", "alt_text"?,
"source_page_url"?, "replace"?}`. `replace` (a verified import, SHOP-128) stores nothing when a
newer import wants another photograph or none. `{"product_id", "sweep": true}` only deletes the
product's files that no image record uses (after a withdrawal or replacement); no download.

Checks run in this order and every failure before the fetch makes NO request: ingestion enabled
(an ingestor was built) -> permitted licence and attribution recorded -> product exists -> not
already ingested for this `(product, source URL hash)`. Only then the shared client fetches (SSRF
guard and Gatekeeper inside), the image is re-encoded and stored, and its provenance (licence,
attribution, source URL, fetch time, sha256) is recorded. Idempotent: a repeated or retried job
records nothing twice (content-addressed key plus a unique index). A crash after the fetch but
before the record commits leaves only the content-addressed object (rewritten identically by the
re-execution); two concurrent executions race on the unique index and the loser records nothing.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.errors import IntegrationError, PolicyDeniedError, SsrfBlocked, TransientError
from app.integrations.storage.ingest import ImageIngestor
from app.integrations.storage.port import ObjectStorage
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


def has_page(payload: dict[str, Any]) -> bool:
    return payload.get("source_page_url") is not None


def photograph_ref(payload: dict[str, Any]) -> str:
    """Identifies one photograph with its credit (`products.photograph_ref`)."""
    text = "\x00".join(f"{name}={payload[name]}" for name in sorted(payload))
    return hashlib.sha256(text.encode()).hexdigest()


async def _sweep(storage: ObjectStorage, catalog: ProductImageIngest, product_id: int) -> int:
    """Delete the product's files that no image record uses, whoever stored them (also a job that
    crashed before recording). Needs the product row lock; runs before the commit, so after a
    crash the job repeats."""
    try:
        keys = await storage.list_keys(f"products/{product_id}")
        unused = await catalog.unreferenced(keys)
        for key in unused:
            await storage.delete_object(key)
    except IntegrationError as error:
        raise _failure(error) from None
    return len(unused)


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
    storage: ObjectStorage,
    *,
    permitted_licenses: Collection[str],
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> JobHandler:
    permitted = frozenset(item.lower() for item in permitted_licenses)

    async def handle(context: JobContext) -> JobResult:
        payload = context.payload
        product_id = payload.get("product_id")
        if not isinstance(product_id, int) or isinstance(product_id, bool) or product_id < 1:
            raise PermanentJobError("The job payload has no product ID.")
        if payload.get("sweep") is True:  # needs no network: works with downloads switched off
            async with sessions() as session, session.begin():
                await hold_lease(session, context)
                catalog = ProductImageIngest(session)
                await catalog.lock_wanted(product_id)
                deleted = await _sweep(storage, catalog, product_id)
            return JobResult(summary={"ingested": 0, "deleted": deleted})
        if ingestor is None:
            raise PermanentJobError("Remote image ingestion is disabled.")
        url = _text(payload, "source_url", MAX_URL_LENGTH)
        licence = _text(payload, "license", 40).lower()
        attribution = _text(payload, "attribution", MAX_TEXT_LENGTH)
        replace = payload.get("replace") is True
        page_url = _text(payload, "source_page_url", MAX_URL_LENGTH) if has_page(payload) else None
        alt_text = str(payload.get("alt_text") or "Product image")[:MAX_TEXT_LENGTH]
        if licence not in permitted:
            logger.warning(
                "Image rejected: licence not permitted", extra={"job_id": context.job_id}
            )
            raise PermanentJobError("The image licence is not permitted.")
        superseded = JobResult(summary={"ingested": 0, "superseded": 1})
        async with sessions() as session:
            catalog = ProductImageIngest(session)
            if not await catalog.product_exists(product_id):
                raise PermanentJobError("The product no longer exists.")
            if replace and await catalog.lock_wanted(product_id) != photograph_ref(payload):
                # A newer import withdrew or changed the photograph. An earlier attempt of this
                # job may have stored the file and crashed before recording it.
                await _sweep(storage, catalog, product_id)
                await session.commit()
                return superseded
            if await catalog.already_ingested(product_id, url):
                if replace:  # a verified import corrected the credit, not the file
                    await catalog.update_credit(
                        product_id,
                        url,
                        license=licence,
                        attribution=attribution,
                        alt_text=alt_text,
                        source_page_url=page_url,
                    )
                    await session.commit()
                return JobResult(summary={"ingested": 0, "unchanged": 1})
        try:
            image = await ingestor.ingest(url, str(product_id))
        except IntegrationError as error:
            raise _failure(error) from None
        record = IngestedImageRecord(
            image.stored.key,
            image.stored.sha256,
            url,
            licence,
            attribution,
            alt_text,
            clock(),
            page_url,
        )
        async with sessions() as session, session.begin():
            await hold_lease(session, context)  # a stale execution never records the image
            catalog = ProductImageIngest(session)
            if replace:
                if await catalog.lock_wanted(product_id) != photograph_ref(payload):
                    await _sweep(storage, catalog, product_id)
                    return superseded
                if not await storage.exists(record.storage_key):
                    raise TransientJobError("The stored file was withdrawn meanwhile.")
            created = await catalog.record(product_id, record)
        return JobResult(summary={"ingested": int(created), "unchanged": int(not created)})

    return handle
