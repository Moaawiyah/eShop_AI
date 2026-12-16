"""Read-only import queries (FR-IMP-015): history, detail with attempts, row errors, CSV export.

The status shown in a list is the column the job keeps current; the detail view asks the job
queue, which is authoritative (a crashed worker or an exhausted retry shows there first).
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.csv_safe import write_csv
from app.modules.imports.errors import ImportNotFoundError
from app.modules.imports.presenters import (
    MAX_REASON,
    error_response,
    import_response,
    pagination,
)
from app.modules.imports.repository import ImportRepository
from app.modules.imports.schemas import (
    AttemptResponse,
    ImportDetailResponse,
    ImportErrorListResponse,
    ImportListResponse,
)
from app.platform.jobs import JobQueue, JobStatus

RETRYABLE = frozenset({JobStatus.FAILED, JobStatus.PARTIALLY_SUCCEEDED})


class ImportReader:
    def __init__(self, session: AsyncSession, queue: JobQueue) -> None:
        self._repository = ImportRepository(session)
        self._session = session
        self._queue = queue

    async def history(
        self, status: str | None, source: str | None, page: int, page_size: int
    ) -> ImportListResponse:
        rows, total = await self._repository.page(status, source, page_size, (page - 1) * page_size)
        return ImportListResponse(
            items=[import_response(r) for r in rows], pagination=pagination(page, page_size, total)
        )

    async def detail(self, import_id: int) -> ImportDetailResponse:
        job = await self._repository.job(import_id)
        if job is None:
            raise ImportNotFoundError
        queued = await self._queue.get(self._session, job.job_id)
        base = import_response(job, queued.job.status if queued else None)
        attempts = [
            AttemptResponse(
                attempt_number=a.attempt_number,
                outcome=a.outcome,
                started_at=a.started_at,
                finished_at=a.finished_at,
                error=a.error,
            )
            for a in (queued.attempts if queued else [])
        ]
        return ImportDetailResponse(
            **base.model_dump(),
            attempts=attempts,
            max_attempts=queued.job.max_attempts if queued else 0,
            last_error=queued.job.last_error if queued else None,
            retried_by=await self._repository.retries_of(import_id),
            can_retry=bool(
                queued and queued.job.status in RETRYABLE and not queued.job.discarded_at
            ),
        )

    async def errors(self, import_id: int, page: int, page_size: int) -> ImportErrorListResponse:
        if await self._repository.job(import_id) is None:
            raise ImportNotFoundError
        rows, total = await self._repository.errors(import_id, page_size, (page - 1) * page_size)
        return ImportErrorListResponse(
            items=[error_response(r) for r in rows], pagination=pagination(page, page_size, total)
        )

    async def errors_csv(self, import_id: int) -> str:
        """Every row error as CSV; cells are neutralized against spreadsheet formulas."""
        if await self._repository.job(import_id) is None:
            raise ImportNotFoundError
        rows, _ = await self._repository.errors(import_id)
        return write_csv(
            ["row", "kind", "field", "reason"],
            ([e.row_number, e.kind, e.field, e.reason[:MAX_REASON]] for e in rows),
        )
