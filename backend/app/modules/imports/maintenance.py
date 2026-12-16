"""Scheduled purge of unconfirmed staged uploads (SHOP-055, ADR-0016).

A dry run keeps the uploaded file until it is confirmed. Files that were never confirmed are
deleted once older than `IMPORT_STAGED_RETENTION_HOURS` (confirming one is refused with 409
`import_file_expired` from the same moment). Confirmed files are never touched. Idempotent: a
second run finds nothing older than the cutoff.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.imports.repository import ImportRepository
from app.platform.jobs import JobContext, JobHandler, JobResult

JOB_IMPORT_FILE_CLEANUP = "cleanup.import_files"


async def purge_expired_staged_files(
    sessions: async_sessionmaker[AsyncSession], cutoff: datetime
) -> int:
    async with sessions() as session, session.begin():
        return await ImportRepository(session).purge_expired_staged(cutoff)


def import_file_cleanup_handler(
    sessions: async_sessionmaker[AsyncSession],
    retention: timedelta,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> JobHandler:
    async def handle(_: JobContext) -> JobResult:
        removed = await purge_expired_staged_files(sessions, clock() - retention)
        return JobResult(summary={"staged_files_removed": removed})

    return handle
