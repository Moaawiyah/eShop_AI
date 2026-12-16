"""Job administration use cases (SHOP-056): read history and the dead-letter queue, retry, discard.

Everything goes through the public `app.platform.jobs.JobQueue`. Retry and discard record
exactly one audit entry (`job.retry`, `job.discard`) in the same transaction as the change; a
replayed retry or a refusal records nothing (AC-020, AC-047). Retrying an `import_products` job
delegates to the import use case so the new job gets its own `import_jobs` row and the retry
link (`import.retried` is the single audit entry then).
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.authorization import Actor
from app.modules.imports.errors import (
    JobNotDiscardableError,
    JobNotFoundError,
    JobNotRetryableError,
)
from app.modules.imports.handler import JOB_IMPORT_PRODUCTS
from app.modules.imports.jobs_presenters import (
    can_retry,
    job_detail_response,
    job_response,
    pagination,
)
from app.modules.imports.jobs_schemas import JobDetailResponse, JobListResponse, JobResponse
from app.modules.imports.repository import ImportRepository
from app.modules.imports.service import ImportService
from app.platform.jobs import InvalidJobStateError, JobFilters, JobQueue, JobView
from app.platform.jobs import JobNotFoundError as QueueJobNotFoundError


class JobAdministration:
    def __init__(self, session: AsyncSession, queue: JobQueue, imports: ImportService) -> None:
        self._session = session
        self._queue = queue
        self._imports = imports

    async def history(self, filters: JobFilters, page: int, page_size: int) -> JobListResponse:
        found = await self._queue.list_jobs(
            self._session, filters, limit=page_size, offset=(page - 1) * page_size
        )
        return JobListResponse(
            items=[job_response(j) for j in found.items],
            pagination=pagination(page, page_size, found.total),
        )

    async def detail(self, job_id: int) -> JobDetailResponse:
        found = await self._queue.get(self._session, job_id)
        if found is None:
            raise JobNotFoundError
        retried_by = await self._queue.retries_of(self._session, job_id)
        link = None
        if found.job.job_type == JOB_IMPORT_PRODUCTS:
            link = await ImportRepository(self._session).job_by_job_id(job_id)
        return job_detail_response(
            found.job, found.attempts, retried_by, None if link is None else link.id
        )

    async def retry(self, actor: Actor, job_id: int) -> tuple[JobResponse, bool]:
        """A new job linked to `job_id`; False when that job was already retried."""
        found = await self._queue.get(self._session, job_id)
        if found is None:
            raise JobNotFoundError
        if not can_retry(found.job):
            raise JobNotRetryableError
        if found.job.job_type == JOB_IMPORT_PRODUCTS:
            return await self._retry_import(actor, job_id)
        try:
            result = await self._queue.retry(self._session, job_id, actor.user_id)
        except InvalidJobStateError:
            raise JobNotRetryableError from None
        await self._session.commit()
        return job_response(result.job), result.created

    async def _retry_import(self, actor: Actor, job_id: int) -> tuple[JobResponse, bool]:
        link = await ImportRepository(self._session).job_by_job_id(job_id)
        if link is None:
            raise JobNotRetryableError  # an import job without its import record cannot run
        retry, created = await self._imports.retry(actor, link.id)  # commits
        return job_response(await self._view(retry.job_id)), created

    async def discard(self, actor: Actor, job_id: int) -> JobResponse:
        try:
            job = await self._queue.discard(self._session, job_id, actor.user_id)
        except QueueJobNotFoundError:
            raise JobNotFoundError from None
        except InvalidJobStateError:
            raise JobNotDiscardableError from None
        await self._session.commit()
        return job_response(job)

    async def _view(self, job_id: int) -> JobView:
        found = await self._queue.get(self._session, job_id)
        assert found is not None  # noqa: S101  (just created by the retry)
        return found.job
