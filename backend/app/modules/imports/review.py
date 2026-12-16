"""Duplicate review and failed-record retry (SHOP-061, FR-IMP-009, FR-IMP-017).

Every decision and every record retry writes its audit entry in the same transaction and then
commits; a repeated identical decision or an idempotent replay records nothing. Nothing here
merges or edits catalog products: "not a duplicate" only releases the row for a retry.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.admin.audit_actions import AuditAction
from app.modules.auth.authorization import Actor
from app.modules.imports.duplicates_repository import DuplicateRepository
from app.modules.imports.errors import (
    DuplicateDecisionLockedError,
    ImportNotFinishedError,
    ImportNotFoundError,
    ImportNotRetryableError,
    NothingToRetryError,
)
from app.modules.imports.handler import JOB_IMPORT_PRODUCTS
from app.modules.imports.models import ImportJob
from app.modules.imports.presenters import pagination
from app.modules.imports.repository import ImportRepository
from app.modules.imports.review_presenters import candidate_response
from app.modules.imports.review_schemas import DuplicateCandidateResponse, DuplicateListResponse
from app.platform import audit
from app.platform.jobs import JobQueue

FINISHED = frozenset({"succeeded", "partially_succeeded", "failed"})


class DuplicateReview:
    def __init__(
        self,
        session: AsyncSession,
        queue: JobQueue,
    ) -> None:
        self._session = session
        self._queue = queue
        self._imports = ImportRepository(session)
        self._duplicates = DuplicateRepository(session)

    async def candidates(
        self, import_id: int, status: str | None, page: int, page_size: int
    ) -> DuplicateListResponse:
        if await self._imports.job(import_id) is None:
            raise ImportNotFoundError
        rows, total = await self._duplicates.page(
            import_id, status, page_size, (page - 1) * page_size
        )
        return DuplicateListResponse(
            items=[candidate_response(r) for r in rows],
            pending=await self._duplicates.pending_count(import_id),
            releasable=await self._duplicates.releasable_count(import_id),
            pagination=pagination(page, page_size, total),
        )

    async def decide(
        self, actor: Actor, import_id: int, candidate_id: int, decision: str
    ) -> DuplicateCandidateResponse:
        """Record a person's decision; the same decision again changes and audits nothing."""
        job = await self._imports.job(import_id)
        candidate = await self._duplicates.get(import_id, candidate_id, lock=True)
        if job is None or candidate is None:
            raise ImportNotFoundError
        if job.status not in FINISHED:
            raise ImportNotFinishedError
        if candidate.retry_job_id is not None:
            raise DuplicateDecisionLockedError
        if candidate.status != decision:
            before = candidate.status
            await self._duplicates.decide(candidate, decision, actor.user_id, datetime.now(UTC))
            changes: dict[str, Any] = {
                "status": {"before": before, "after": decision},
                "import_id": {"before": None, "after": import_id},
                "row": {"before": None, "after": candidate.row_number},
            }
            await self._audit(
                actor,
                AuditAction.IMPORT_DUPLICATE_DECIDED,
                "import_duplicate",
                candidate.id,
                changes,
            )
        response = candidate_response(candidate)
        await self._session.commit()
        return response

    async def retry_records(self, actor: Actor, import_id: int) -> tuple[ImportJob, bool]:
        """Run only the failed rows (first retry) and the rows released by review as a new job."""
        original = await self._imports.job(import_id, lock=True)
        if original is None:
            raise ImportNotFoundError
        detail = await self._queue.get(self._session, original.job_id)
        if original.status not in FINISHED or detail is None:
            raise ImportNotFinishedError
        if detail.job.discarded_at:
            raise ImportNotRetryableError
        earlier = len(await self._imports.retries_of(import_id))
        with_failed = earlier == 0
        failed = await self._duplicates.failed_rows(import_id) if with_failed else set()
        released = await self._duplicates.releasable(import_id)
        if not failed and not released:
            raise NothingToRetryError
        queued = await self._queue.enqueue(
            self._session,
            JOB_IMPORT_PRODUCTS,
            {"file_id": original.file_id, "records_of": import_id, "with_failed": with_failed},
            f"retry-records:{import_id}:{earlier + 1}",
            actor_id=actor.user_id,
            retry_of=original.job_id,
        )
        existing = await self._imports.job_by_job_id(queued.job.id)
        if not queued.created and existing is not None:
            await self._session.commit()  # nothing changed: releases the row lock
            return existing, False
        job = await self._imports.add_job(_retry_job(queued.job.id, original, actor.user_id))
        await self._duplicates.hand_over([c.id for c in released], job.id)
        changes: dict[str, Any] = {
            "retry_of": {"before": None, "after": import_id},
            "job_id": {"before": None, "after": queued.job.id},
            "failed_rows": {"before": None, "after": len(failed)},
            "released_rows": {"before": None, "after": len(released)},
        }
        await self._audit(actor, AuditAction.IMPORT_RECORDS_RETRIED, "import_job", job.id, changes)
        await self._session.commit()
        return job, True

    async def _audit(
        self,
        actor: Actor,
        action: AuditAction,
        target_type: str,
        target_id: int,
        changes: audit.ChangeSet,
    ) -> None:
        who = audit.AuditActor.user(actor.user_id)
        await audit.record(self._session, who, action, target_type, target_id, changes)


def _retry_job(job_id: int, original: ImportJob, user_id: int) -> ImportJob:
    return ImportJob(
        job_id=job_id,
        file_id=original.file_id,
        requested_by=user_id,
        source=original.source,
        filename=original.filename,
        sha256=original.sha256,
        status="queued",
        retry_of=original.id,
    )
