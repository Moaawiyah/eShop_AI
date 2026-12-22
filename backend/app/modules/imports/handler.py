"""The `import_products` job handler (SHOP-055, FR-IMP-005/014, AC-022, AC-024, ADR-0016).

Payload: `{"file_id": <import_files.id>}`; a record retry (SHOP-061) adds `"records_of"` (the
import it continues) and `"with_failed"`: only that import's failed rows (when set) and the rows
released by review are processed, so succeeded rows are never touched again. The run is found
through the queue job ID, so a retry (a new queue job with the same payload) runs its own
`import_jobs` row. The payload holds no file content or personal data. The handler is
idempotent: a run starts with empty counts and errors, rows are matched on
`(source, external_id)` (then GTIN and brand + MPN duplicates are skipped), so a re-run or a retry
creates no duplicate and changes only what the file still differs on. Rows are written in
batches, one transaction each that first verifies the job lease (`hold_lease`) and commits the
batch together with its counts, so a crash loses at most one batch and a stale execution (lease
reclaimed) cannot write one. A re-execution of a run that had already finished (crash before the
queue job was marked) returns the stored outcome and touches nothing. After a crash mid-run the
re-run starts its counts again, so rows the crashed attempt already wrote count as unchanged
(skipped) rather than created; the data itself is never duplicated. Outcome: no failed rows ->
succeeded; some -> partially_succeeded; nothing written and rows failed -> failed. A new product
whose title resembles an existing one is held in the duplicate review queue, never imported or
merged by the run (FR-IMP-009).
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Callable, Collection, Mapping
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.errors import InvalidResponse
from app.integrations.product_data.port import ProductDataSource
from app.modules.catalog import CatalogImportWriter
from app.modules.catalog.import_models import ImportAction, ProductUpsert, SimilarityPolicy
from app.modules.catalog.profile import SYNTHETIC_PROFILE, CatalogProfile
from app.modules.imports.analysis import analyze, issue_of
from app.modules.imports.duplicates_repository import DuplicateRepository
from app.modules.imports.fuzzy import candidates_of
from app.modules.imports.issues import Analysis, IssueKind, RowIssue
from app.modules.imports.models import ImportJob
from app.modules.imports.photographs import sync_photographs
from app.modules.imports.repository import ImportRepository
from app.modules.imports.validation import RowValidator
from app.platform.jobs import (
    JobContext,
    JobHandler,
    JobQueue,
    JobResult,
    LeaseLostError,
    PermanentJobError,
    hold_lease,
)

logger = logging.getLogger(__name__)
JOB_IMPORT_PRODUCTS = "import_products"
Sessions = async_sessionmaker[AsyncSession]


class OutdatedImportError(PermanentJobError):
    def __init__(self) -> None:
        super().__init__("A newer verified import has started; import the current file again.")


class ImportRun:
    def __init__(
        self,
        sessions: Sessions,
        parser: ProductDataSource,
        batch_size: int,
        image_hosts: Collection[str],
        clock: Callable[[], datetime],
        fuzzy_threshold: float,
        profile: CatalogProfile,
        photograph_queue: JobQueue,
    ) -> None:
        self._sessions = sessions
        self._parser = parser
        self._batch = batch_size
        self._hosts = image_hosts
        self._clock = clock
        self._threshold = fuzzy_threshold
        self._profile = profile
        self._queue = photograph_queue

    async def run(self, context: JobContext) -> JobResult:
        """Run the import linked to the queue job of `context`; returns its result."""
        payload = context.payload
        async with self._sessions() as session, session.begin():
            await hold_lease(session, context)
            repository = ImportRepository(session)
            job = await repository.job_by_job_id(context.job_id)
            content = await repository.file_content(job.file_id) if job else None
            if job is None or content is None:
                raise PermanentJobError("The import or its file no longer exists.")
            if job.status in FINISHED:  # a re-execution after a crash before the job was marked
                return _stored_result(job)
            import_id, filename, source = job.id, job.filename, job.source
            await self._refuse_outdated(session, job)
            await repository.reset_run(import_id, self._clock())
            await DuplicateRepository(session).clear(import_id)
            only, released = await self._subset(session, job, payload)
        try:
            parsed = self._parser.parse_file(filename, content)
        except InvalidResponse as error:
            await self._fail(context, import_id, str(error))
            raise PermanentJobError("The file could not be parsed.") from None
        async with self._sessions() as session:
            directory = await CatalogImportWriter(session, source).directory()
        analysis = analyze(parsed, RowValidator(source, directory, self._hosts, self._profile))
        if only is not None:
            analysis = _restrict(analysis, only)
        policy = SimilarityPolicy(self._threshold, released)
        await self._record(
            context,
            import_id,
            analysis.issues,
            failed=analysis.invalid_count,
            skipped=analysis.duplicate_count,
        )
        for start in range(0, len(analysis.upserts), self._batch):
            batch = analysis.upserts[start : start + self._batch]
            await self._write(context, import_id, source, batch, policy)
        return await self._finish(context, import_id, analysis.total_rows)

    async def _record(
        self,
        context: JobContext,
        import_id: int,
        issues: list[RowIssue],
        *,
        failed: int = 0,
        skipped: int = 0,
    ) -> None:
        async with self._sessions() as session, session.begin():
            await hold_lease(session, context)
            repository = ImportRepository(session)
            await repository.add_errors(import_id, issues)
            await repository.add_counts(
                import_id, created=0, updated=0, skipped=skipped, failed=failed
            )

    async def _write(
        self,
        context: JobContext,
        import_id: int,
        source: str,
        batch: list[ProductUpsert],
        policy: SimilarityPolicy,
    ) -> None:
        async with self._sessions() as session, session.begin():
            await hold_lease(session, context)  # the batch and its counts commit with a held lease
            verified = self._profile.sources_required
            job = await ImportRepository(session).job(import_id)
            assert job is not None  # noqa: S101  (this run is writing it)
            await self._refuse_outdated(session, job)
            writer = CatalogImportWriter(session, source, policy, authoritative=verified)
            outcomes = await writer.apply(batch, self._clock())
            if verified:  # stored by the worker, never hotlinked (ADR-0018)
                await sync_photographs(session, self._queue, import_id, batch, outcomes)
            await DuplicateRepository(session).add(candidates_of(import_id, batch, outcomes))
            issues = [i for o in outcomes if (i := issue_of(o)) is not None]
            counted = [o.action for o in outcomes]
            repository = ImportRepository(session)
            await repository.add_errors(import_id, issues)
            await repository.add_counts(
                import_id,
                created=counted.count(ImportAction.CREATED),
                updated=counted.count(ImportAction.UPDATED),
                skipped=counted.count(ImportAction.UNCHANGED)
                + counted.count(ImportAction.DUPLICATE)
                + counted.count(ImportAction.PROBABLE_DUPLICATE),
                failed=counted.count(ImportAction.FAILED),
            )

    async def _refuse_outdated(self, session: AsyncSession, job: ImportJob) -> None:
        """A verified file is authoritative, so an older one that is retried must not undo a newer
        one (it would bring back a withdrawn photograph). The lock orders starts and writes."""
        if not self._profile.sources_required:
            return
        repository = ImportRepository(session)
        await repository.lock_source(job.source)
        if await repository.newer_run_exists(job):
            raise OutdatedImportError

    @staticmethod
    async def _subset(
        session: AsyncSession, job: ImportJob, payload: Mapping[str, object]
    ) -> tuple[set[int] | None, frozenset[int]]:
        """Rows a record retry processes (None: the whole file) and the rows released by review."""
        if job.retry_of is None or not isinstance(payload.get("records_of"), int):
            return None, frozenset()
        repository = DuplicateRepository(session)
        released = await repository.released_rows(job.id)
        failed = await repository.failed_rows(job.retry_of) if payload.get("with_failed") else set()
        return failed | released, frozenset(released)

    async def _fail(self, context: JobContext, import_id: int, reason: str) -> None:
        issues = [RowIssue(0, IssueKind.INVALID, None, reason)]
        await self._record(context, import_id, issues, failed=1)
        await self._status(context, import_id, "failed", total=0)

    async def _status(
        self,
        context: JobContext,
        import_id: int,
        status: str,
        total: int | None = None,
        *,
        finished: bool = True,
    ) -> None:
        async with self._sessions() as session, session.begin():
            await hold_lease(session, context)
            await ImportRepository(session).set_status(
                import_id, status, total_rows=total, finished_at=self._clock() if finished else None
            )

    async def _finish(self, context: JobContext, import_id: int, total: int) -> JobResult:
        async with self._sessions() as session, session.begin():
            await hold_lease(session, context)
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

    async def refuse(self, context: JobContext, reason: str) -> None:
        """Record why the run stopped; batches it had already written stay."""
        async with self._sessions() as session:
            job = await ImportRepository(session).job_by_job_id(context.job_id)
        if job is not None:
            await self._fail(context, job.id, reason)

    async def release(self, context: JobContext, *, final: bool) -> None:
        """After an unexpected error: `failed` when no attempt is left, else back to `queued`."""
        async with self._sessions() as session:
            job = await ImportRepository(session).job_by_job_id(context.job_id)
        if job is not None:
            await self._status(context, job.id, "failed" if final else "queued", finished=final)


FINISHED = ("succeeded", "partially_succeeded")


def _stored_result(job: ImportJob) -> JobResult:
    """The outcome a finished run already recorded (never recomputed against changed data)."""
    counts = {
        "total": job.total_rows,
        "created": job.created_count,
        "updated": job.updated_count,
        "skipped": job.skipped_count,
        "failed": job.failed_count,
    }
    return JobResult(partial=job.status == "partially_succeeded", summary=counts)


def _restrict(analysis: Analysis, only: set[int]) -> Analysis:
    """A record retry looks at the chosen rows only; the whole file was read to validate them."""
    return dataclasses.replace(
        analysis,
        upserts=[u for u in analysis.upserts if u.row_number in only],
        issues=[i for i in analysis.issues if i.row_number in only],
        total_rows=len(only),
    )


def import_products_handler(
    sessions: Sessions,
    parser: ProductDataSource,
    *,
    batch_size: int,
    image_hosts: Collection[str],
    fuzzy_threshold: float = 0.8,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    profile: CatalogProfile = SYNTHETIC_PROFILE,
    photograph_queue: JobQueue | None = None,
) -> JobHandler:
    run = ImportRun(
        sessions,
        parser,
        batch_size,
        image_hosts,
        clock,
        fuzzy_threshold,
        profile,
        photograph_queue or JobQueue(),
    )

    async def handle(context: JobContext) -> JobResult:
        if not isinstance(context.payload.get("file_id"), int):
            raise PermanentJobError("The job payload has no file ID.")
        try:
            return await run.run(context)
        except OutdatedImportError as error:
            await run.refuse(context, str(error))
            raise
        except (PermanentJobError, LeaseLostError):
            raise
        except Exception:
            logger.exception("Import run failed", extra={"job_id": context.job_id})
            final = 0 < context.max_attempts <= context.attempt
            await run.release(context, final=final)
            raise

    return handle
