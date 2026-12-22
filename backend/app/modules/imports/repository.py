"""Import persistence (SHOP-055): parameterized SQLAlchemy only; never commits."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.imports.issues import RowIssue
from app.modules.imports.models import ImportFile, ImportJob, ImportJobError


class ImportRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_file(self, file: ImportFile) -> ImportFile:
        self._session.add(file)
        await self._session.flush()
        return file

    async def file(self, file_id: int, *, lock: bool = False) -> ImportFile | None:
        query = select(ImportFile).where(ImportFile.id == file_id)
        return (await self._session.scalars(query.with_for_update() if lock else query)).first()

    async def file_content(self, file_id: int) -> bytes | None:
        return await self._session.scalar(
            select(ImportFile.content).where(ImportFile.id == file_id)
        )

    async def purge_expired_staged(self, cutoff: datetime) -> int:
        """Delete unconfirmed uploads created before `cutoff` (every user); returns the count."""
        unconfirmed = ~select(ImportJob.id).where(ImportJob.file_id == ImportFile.id).exists()
        expired = delete(ImportFile).where(unconfirmed, ImportFile.created_at < cutoff)
        return int((await self._session.execute(expired)).rowcount)  # type: ignore[attr-defined]

    async def purge_staged(self, user_id: int, cutoff: datetime, keep: int) -> int:
        """Delete unconfirmed uploads that expired, and all but the newest `keep` of `user_id`."""
        unconfirmed = ~select(ImportJob.id).where(ImportJob.file_id == ImportFile.id).exists()
        removed = await self.purge_expired_staged(cutoff)
        newest = (
            select(ImportFile.id)
            .where(ImportFile.uploaded_by == user_id, unconfirmed)
            .order_by(ImportFile.id.desc())
            .limit(keep)
        )
        surplus = delete(ImportFile).where(
            ImportFile.uploaded_by == user_id, unconfirmed, ImportFile.id.not_in(newest)
        )
        return int(removed + (await self._session.execute(surplus)).rowcount)  # type: ignore[attr-defined]

    async def original_job(self, file_id: int) -> ImportJob | None:
        query = select(ImportJob).where(ImportJob.file_id == file_id, ImportJob.retry_of.is_(None))
        return (await self._session.scalars(query)).first()

    async def add_job(self, job: ImportJob) -> ImportJob:
        self._session.add(job)
        await self._session.flush()
        return job

    async def job(self, import_id: int, *, lock: bool = False) -> ImportJob | None:
        query = select(ImportJob).where(ImportJob.id == import_id)
        query = query.execution_options(populate_existing=True)
        return (await self._session.scalars(query.with_for_update() if lock else query)).first()

    async def job_by_job_id(self, job_id: int) -> ImportJob | None:
        return (
            await self._session.scalars(select(ImportJob).where(ImportJob.job_id == job_id))
        ).first()

    async def page(
        self, status: str | None, source: str | None, limit: int, offset: int
    ) -> tuple[list[ImportJob], int]:
        conditions = []
        if status:
            conditions.append(ImportJob.status == status)
        if source:
            conditions.append(ImportJob.source == source)
        total = await self._session.scalar(
            select(func.count()).select_from(ImportJob).where(*conditions)
        )
        rows = await self._session.scalars(
            select(ImportJob)
            .where(*conditions)
            .order_by(ImportJob.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(rows), int(total or 0)

    async def retries_of(self, import_id: int) -> list[int]:
        rows = await self._session.scalars(
            select(ImportJob.id).where(ImportJob.retry_of == import_id).order_by(ImportJob.id)
        )
        return list(rows)

    async def errors(
        self, import_id: int, limit: int | None = None, offset: int = 0
    ) -> tuple[list[ImportJobError], int]:
        base = select(ImportJobError).where(ImportJobError.import_job_id == import_id)
        total = await self._session.scalar(select(func.count()).select_from(base.subquery()))
        query = base.order_by(ImportJobError.row_number, ImportJobError.id).offset(offset)
        rows = await self._session.scalars(query.limit(limit) if limit else query)
        return list(rows), int(total or 0)

    async def add_errors(self, import_id: int, issues: Sequence[RowIssue]) -> None:
        self._session.add_all(
            ImportJobError(
                import_job_id=import_id,
                row_number=i.row_number,
                kind=i.kind.value,
                field=i.field,
                reason=i.reason,
            )
            for i in issues
        )
        await self._session.flush()

    async def reset_run(self, import_id: int, started_at: datetime) -> None:
        """A (re)started run begins with empty counts and errors."""
        await self._session.execute(
            delete(ImportJobError).where(ImportJobError.import_job_id == import_id)
        )
        await self._session.execute(
            update(ImportJob)
            .where(ImportJob.id == import_id)
            .values(
                status="running",
                started_at=started_at,
                finished_at=None,
                created_count=0,
                updated_count=0,
                skipped_count=0,
                failed_count=0,
            )
        )

    async def lock_source(self, source: str) -> None:
        """One verified import of a source starts or writes at a time (transaction lock)."""
        key = func.hashtextextended(f"verified-import:{source}", 0)
        await self._session.execute(select(func.pg_advisory_xact_lock(key)))

    async def newer_run_exists(self, job: ImportJob) -> bool:
        """Has a later file of the same source started? Retries share the file of their run."""
        found = await self._session.scalar(
            select(ImportJob.id)
            .where(
                ImportJob.source == job.source,
                ImportJob.file_id > job.file_id,
                ImportJob.started_at.is_not(None),
            )
            .limit(1)
        )
        return found is not None

    async def add_counts(
        self, import_id: int, *, created: int, updated: int, skipped: int, failed: int
    ) -> None:
        await self._session.execute(
            update(ImportJob)
            .where(ImportJob.id == import_id)
            .values(
                created_count=ImportJob.created_count + created,
                updated_count=ImportJob.updated_count + updated,
                skipped_count=ImportJob.skipped_count + skipped,
                failed_count=ImportJob.failed_count + failed,
            )
        )

    async def set_status(
        self,
        import_id: int,
        status: str,
        *,
        total_rows: int | None = None,
        finished_at: datetime | None = None,
    ) -> None:
        values: dict[str, object] = {"status": status, "finished_at": finished_at}
        if total_rows is not None:
            values["total_rows"] = total_rows
        await self._session.execute(
            update(ImportJob).where(ImportJob.id == import_id).values(**values)
        )
