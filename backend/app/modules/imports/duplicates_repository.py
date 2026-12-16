"""Persistence of the duplicate review queue and the record-retry subset (SHOP-061).
Parameterized SQLAlchemy only; never commits."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.imports.models import DuplicateCandidate, ImportJobError

RETRYABLE_KINDS = ("invalid", "conflict")  # row problems a retry may resolve; duplicates stay


class DuplicateRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, candidates: Sequence[DuplicateCandidate]) -> None:
        self._session.add_all(candidates)
        await self._session.flush()

    async def clear(self, import_id: int) -> None:
        await self._session.execute(
            delete(DuplicateCandidate).where(DuplicateCandidate.import_job_id == import_id)
        )

    async def page(
        self, import_id: int, status: str | None, limit: int, offset: int
    ) -> tuple[list[DuplicateCandidate], int]:
        conditions = [DuplicateCandidate.import_job_id == import_id]
        if status:
            conditions.append(DuplicateCandidate.status == status)
        total = await self._session.scalar(
            select(func.count()).select_from(DuplicateCandidate).where(*conditions)
        )
        rows = await self._session.scalars(
            select(DuplicateCandidate)
            .where(*conditions)
            .order_by(DuplicateCandidate.row_number)
            .limit(limit)
            .offset(offset)
        )
        return list(rows), int(total or 0)

    async def pending_count(self, import_id: int) -> int:
        return int(
            await self._session.scalar(
                select(func.count())
                .select_from(DuplicateCandidate)
                .where(
                    DuplicateCandidate.import_job_id == import_id,
                    DuplicateCandidate.status == "pending",
                )
            )
            or 0
        )

    async def releasable_count(self, import_id: int) -> int:
        """Rows reviewed as "not a duplicate" that await a record retry."""
        return int(
            await self._session.scalar(
                select(func.count())
                .select_from(DuplicateCandidate)
                .where(
                    DuplicateCandidate.import_job_id == import_id,
                    DuplicateCandidate.status == "not_duplicate",
                    DuplicateCandidate.retry_job_id.is_(None),
                )
            )
            or 0
        )

    async def get(
        self, import_id: int, candidate_id: int, *, lock: bool = False
    ) -> DuplicateCandidate | None:
        query = select(DuplicateCandidate).where(
            DuplicateCandidate.import_job_id == import_id, DuplicateCandidate.id == candidate_id
        )
        query = query.execution_options(populate_existing=True)
        return (await self._session.scalars(query.with_for_update() if lock else query)).first()

    async def failed_rows(self, import_id: int) -> set[int]:
        """Rows that failed validation or hit a conflict (the file-level row 0 is excluded)."""
        rows = await self._session.scalars(
            select(ImportJobError.row_number).where(
                ImportJobError.import_job_id == import_id,
                ImportJobError.kind.in_(RETRYABLE_KINDS),
                ImportJobError.row_number > 0,
            )
        )
        return set(rows)

    async def releasable(self, import_id: int) -> list[DuplicateCandidate]:
        """Rows reviewed as "not a duplicate" that no retry has taken over yet."""
        rows = await self._session.scalars(
            select(DuplicateCandidate)
            .where(
                DuplicateCandidate.import_job_id == import_id,
                DuplicateCandidate.status == "not_duplicate",
                DuplicateCandidate.retry_job_id.is_(None),
            )
            .order_by(DuplicateCandidate.row_number)
            .with_for_update()
        )
        return list(rows)

    async def hand_over(self, candidate_ids: Sequence[int], retry_job_id: int) -> None:
        await self._session.execute(
            update(DuplicateCandidate)
            .where(DuplicateCandidate.id.in_(candidate_ids))
            .values(retry_job_id=retry_job_id)
        )

    async def released_rows(self, retry_job_id: int) -> set[int]:
        """Rows a retry job must import without the similarity check."""
        rows = await self._session.scalars(
            select(DuplicateCandidate.row_number).where(
                DuplicateCandidate.retry_job_id == retry_job_id
            )
        )
        return set(rows)

    async def decide(
        self, candidate: DuplicateCandidate, status: str, user_id: int, at: datetime
    ) -> None:
        candidate.status = status
        candidate.decided_by = user_id
        candidate.decided_at = at
        await self._session.flush()
