"""Import use cases that write (SHOP-055): stage and dry-run a file, confirm it, retry a job.

Each use case writes its change and its audit entry in ONE transaction and then commits
(AC-020: exactly one entry per write; a replay or refusal records nothing). The catalog is
only read here; the job writes it later through the public catalog interface.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.integrations.errors import InvalidResponse
from app.integrations.product_data.port import ProductDataSource
from app.modules.admin.audit_actions import AuditAction
from app.modules.auth.authorization import Actor
from app.modules.catalog.profile import catalog_profile
from app.modules.imports.dry_run import DryRunResult, dry_run
from app.modules.imports.errors import (
    ImportFileExpiredError,
    ImportNotFoundError,
    ImportNotRetryableError,
    InvalidImportFileError,
    InvalidImportRequestError,
)
from app.modules.imports.handler import JOB_IMPORT_PRODUCTS
from app.modules.imports.models import ImportFile, ImportJob
from app.modules.imports.repository import ImportRepository
from app.modules.imports.upload import Upload
from app.modules.imports.validation import valid_source
from app.platform import audit
from app.platform.jobs import JobQueue, JobStatus


def _change(after: object) -> dict[str, Any]:
    return {"before": None, "after": after}


class ImportService:
    def __init__(
        self,
        session: AsyncSession,
        queue: JobQueue,
        parser: ProductDataSource,
        settings: Settings,
        image_hosts: Collection[str] = (),
    ) -> None:
        self._session = session
        self._queue = queue
        self._parser = parser
        self._settings = settings
        self._hosts = image_hosts
        self._repository = ImportRepository(session)

    async def stage(
        self, actor: Actor, upload: Upload, source: str
    ) -> tuple[ImportFile, DryRunResult]:
        """Dry-run `upload` and keep it for confirmation. Writes only import tables and audit."""
        if not valid_source(source):
            raise InvalidImportRequestError(
                "source must be 2-40 characters (a-z, 0-9, - or _) and not a reserved name."
            )
        try:
            parsed = self._parser.parse_file(upload.filename, upload.content)
        except InvalidResponse as error:
            raise InvalidImportFileError(str(error)) from None
        result = await dry_run(
            self._session,
            source,
            parsed,
            self._hosts,
            self._settings.import_fuzzy_threshold,
            catalog_profile(self._settings.catalog_profile),
        )
        cutoff = datetime.now(UTC) - timedelta(hours=self._settings.import_staged_retention_hours)
        keep = self._settings.import_staged_max_per_user
        await self._repository.purge_staged(actor.user_id, cutoff, keep - 1)
        summary = {
            "total_rows": result.total_rows,
            "invalid_rows": result.invalid_rows,
            "duplicate_rows": result.duplicate_rows,
            "probable_duplicate_rows": len(result.probable_duplicates),
        }
        file = await self._repository.add_file(
            ImportFile(
                sha256=upload.sha256,
                filename=upload.filename,
                file_format=upload.file_format,
                source=source,
                size_bytes=len(upload.content),
                content=upload.content,
                uploaded_by=actor.user_id,
                summary=summary,
            )
        )
        changes = {
            "filename": _change(upload.filename),
            "source": _change(source),
            "sha256": _change(upload.sha256),
            "rows": _change(summary),
        }
        await self._audit(actor, AuditAction.IMPORT_REQUESTED, "import_file", file.id, changes)
        await self._session.commit()
        return file, result

    async def confirm(self, actor: Actor, upload_id: int) -> tuple[ImportJob, bool]:
        """Enqueue the import of a staged file; a second confirmation returns the first job."""
        file = await self._repository.file(upload_id, lock=True)
        if file is None or file.uploaded_by != actor.user_id:
            raise ImportNotFoundError
        existing = await self._repository.original_job(file.id)
        if existing is not None:
            await self._session.commit()  # nothing changed: releases the row lock
            return existing, False
        retention = timedelta(hours=self._settings.import_staged_retention_hours)
        if file.created_at < datetime.now(UTC) - retention:
            await self._session.commit()  # releases the row lock; the cleanup job removes it
            raise ImportFileExpiredError
        queued = await self._queue.enqueue(
            self._session,
            JOB_IMPORT_PRODUCTS,
            {"file_id": file.id},
            f"import-file:{file.id}",
            actor_id=actor.user_id,
        )
        job = await self._repository.add_job(
            self._new_job(queued.job.id, file, actor.user_id, None)
        )
        changes = {"upload_id": _change(file.id), "job_id": _change(queued.job.id)}
        await self._audit(actor, AuditAction.IMPORT_CONFIRMED, "import_job", job.id, changes)
        await self._session.commit()
        return job, True

    async def retry(self, actor: Actor, import_id: int) -> tuple[ImportJob, bool]:
        """Link a new attempt to a failed or partially succeeded import (FR-IMP-016, AC-024)."""
        original = await self._repository.job(import_id, lock=True)
        if original is None:
            raise ImportNotFoundError
        detail = await self._queue.get(self._session, original.job_id)
        retryable = {JobStatus.FAILED, JobStatus.PARTIALLY_SUCCEEDED}
        if detail is None or detail.job.status not in retryable or detail.job.discarded_at:
            raise ImportNotRetryableError
        queued = await self._queue.enqueue(
            self._session,
            JOB_IMPORT_PRODUCTS,
            detail.job.payload,
            f"retry-of:{original.job_id}",
            actor_id=actor.user_id,
            retry_of=original.job_id,
        )
        if not queued.created:  # the same job was already retried: that attempt is the answer
            existing = await self._repository.job_by_job_id(queued.job.id)
            assert existing is not None  # noqa: S101  (created together with its queue job)
            await self._session.commit()  # nothing changed: releases the row lock
            return existing, False
        file = await self._repository.file(original.file_id)
        assert file is not None  # noqa: S101  (import_jobs.file_id is a foreign key)
        job = await self._repository.add_job(
            self._new_job(queued.job.id, file, actor.user_id, original.id)
        )
        changes = {"retry_of": _change(original.id), "job_id": _change(queued.job.id)}
        await self._audit(actor, AuditAction.IMPORT_RETRIED, "import_job", job.id, changes)
        await self._session.commit()
        return job, True

    @staticmethod
    def _new_job(job_id: int, file: ImportFile, user_id: int, retry_of: int | None) -> ImportJob:
        return ImportJob(
            job_id=job_id,
            file_id=file.id,
            requested_by=user_id,
            source=file.source,
            filename=file.filename,
            sha256=file.sha256,
            status="queued",
            retry_of=retry_of,
        )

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
