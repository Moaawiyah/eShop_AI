"""The `import_products` job handler (SHOP-055, FR-IMP-005/014, AC-022, AC-024, ADR-0016).

Payload: `{"file_id": <import_files.id>}`; the run is found through the queue job ID, so a
retry (a new queue job with the same payload) runs its own `import_jobs` row. The payload holds no
file content or personal data. The handler is
idempotent: a run starts with empty counts and errors, rows are matched on
`(source, external_id)` (then GTIN and brand + MPN duplicates are skipped), so a re-run or a retry
creates no duplicate and changes only what the file still differs on. Rows are written in
batches, one transaction each, so a crash loses at most one batch. Outcome: no failed rows ->
succeeded; some -> partially_succeeded; nothing written and rows failed -> failed.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.errors import InvalidResponse
from app.integrations.product_data.port import ProductDataSource
from app.modules.catalog import CatalogImportWriter
from app.modules.catalog.import_models import ImportAction, ProductUpsert
from app.modules.imports.analysis import analyze, issue_of
from app.modules.imports.issues import IssueKind, RowIssue
from app.modules.imports.repository import ImportRepository
from app.modules.imports.validation import RowValidator
from app.platform.jobs import JobContext, JobHandler, JobResult, PermanentJobError

logger = logging.getLogger(__name__)
JOB_IMPORT_PRODUCTS = "import_products"
Sessions = async_sessionmaker[AsyncSession]


class ImportRun:
    def __init__(
        self,
        sessions: Sessions,
        parser: ProductDataSource,
        batch_size: int,
        image_hosts: Collection[str],
        clock: Callable[[], datetime],
    ) -> None:
        self._sessions = sessions
        self._parser = parser
        self._batch = batch_size
        self._hosts = image_hosts
        self._clock = clock

    async def run(self, job_id: int) -> JobResult:
        """Run the import linked to queue job `job_id`; returns its result."""
        async with self._sessions() as session, session.begin():
            repository = ImportRepository(session)
            job = await repository.job_by_job_id(job_id)
            content = await repository.file_content(job.file_id) if job else None
            if job is None or content is None:
                raise PermanentJobError("The import or its file no longer exists.")
            import_id, filename, source = job.id, job.filename, job.source
            await repository.reset_run(import_id, self._clock())
        try:
            parsed = self._parser.parse_file(filename, content)
        except InvalidResponse as error:
            await self._fail(import_id, str(error))
            raise PermanentJobError("The file could not be parsed.") from None
        async with self._sessions() as session:
            directory = await CatalogImportWriter(session, source).directory()
        analysis = analyze(parsed, RowValidator(source, directory, self._hosts))
        await self._record(
            import_id,
            analysis.issues,
            failed=analysis.invalid_count,
            skipped=analysis.duplicate_count,
        )
        for start in range(0, len(analysis.upserts), self._batch):
            await self._write(import_id, source, analysis.upserts[start : start + self._batch])
        return await self._finish(import_id, analysis.total_rows)

    async def _record(
        self, import_id: int, issues: list[RowIssue], *, failed: int = 0, skipped: int = 0
    ) -> None:
        async with self._sessions() as session, session.begin():
            repository = ImportRepository(session)
            await repository.add_errors(import_id, issues)
            await repository.add_counts(
                import_id, created=0, updated=0, skipped=skipped, failed=failed
            )

    async def _write(self, import_id: int, source: str, batch: list[ProductUpsert]) -> None:
        async with self._sessions() as session, session.begin():
            outcomes = await CatalogImportWriter(session, source).apply(batch, self._clock())
            issues = [i for o in outcomes if (i := issue_of(o)) is not None]
            counted = [o.action for o in outcomes]
            repository = ImportRepository(session)
            await repository.add_errors(import_id, issues)
            await repository.add_counts(
                import_id,
                created=counted.count(ImportAction.CREATED),
                updated=counted.count(ImportAction.UPDATED),
                skipped=counted.count(ImportAction.UNCHANGED)
                + counted.count(ImportAction.DUPLICATE),
                failed=counted.count(ImportAction.FAILED),
            )

    async def _fail(self, import_id: int, reason: str) -> None:
        await self._record(import_id, [RowIssue(0, IssueKind.INVALID, None, reason)], failed=1)
        await self._status(import_id, "failed", total=0)

    async def _status(
        self, import_id: int, status: str, total: int | None = None, *, finished: bool = True
    ) -> None:
        async with self._sessions() as session, session.begin():
            await ImportRepository(session).set_status(
                import_id, status, total_rows=total, finished_at=self._clock() if finished else None
            )

    async def _finish(self, import_id: int, total: int) -> JobResult:
        async with self._sessions() as session, session.begin():
            repository = ImportRepository(session)
            job = await repository.job(import_id, lock=True)
            assert job is not None  # noqa: S101  (locked and read by this run a moment ago)
            done = job.created_count + job.updated_count + job.skipped_count
            counts = {
                "total": total,
                "created": job.created_count,
                "updated": job.updated_count,
                "skipped": job.skipped_count,
                "failed": job.failed_count,
            }
            status = "succeeded" if not job.failed_count else "partially_succeeded"
            if job.failed_count and done == 0:
                status = "failed"
            await repository.set_status(
                import_id, status, total_rows=total, finished_at=self._clock()
            )
        if status == "failed":
            raise PermanentJobError("No row of the file could be imported.")
        return JobResult(partial=status == "partially_succeeded", summary=counts)

    async def release(self, job_id: int, *, final: bool) -> None:
        """After an unexpected error: `failed` when no attempt is left, else back to `queued`."""
        async with self._sessions() as session:
            job = await ImportRepository(session).job_by_job_id(job_id)
        if job is not None:
            await self._status(job.id, "failed" if final else "queued", finished=final)


def import_products_handler(
    sessions: Sessions,
    parser: ProductDataSource,
    *,
    batch_size: int,
    image_hosts: Collection[str],
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> JobHandler:
    run = ImportRun(sessions, parser, batch_size, image_hosts, clock)

    async def handle(context: JobContext) -> JobResult:
        if not isinstance(context.payload.get("file_id"), int):
            raise PermanentJobError("The job payload has no file ID.")
        try:
            return await run.run(context.job_id)
        except PermanentJobError:
            raise
        except Exception:
            logger.exception("Import run failed", extra={"job_id": context.job_id})
            final = 0 < context.max_attempts <= context.attempt
            await run.release(context.job_id, final=final)
            raise

    return handle
