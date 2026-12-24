"""Public job API for the admin UI: list, get, retry, discard, cancel (SHOP-052)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from pydantic_core import to_jsonable_python
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.database.engine import Database
from app.platform import audit
from app.platform.jobs import (
    InvalidJobStateError,
    JobContext,
    JobFilters,
    JobNotFoundError,
    JobStatus,
    PermanentJobError,
)
from tests.integration.jobs_support import FakeClock, Harness, insert_user

pytestmark = pytest.mark.anyio


@pytest.fixture
async def harness(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Harness]:
    database = Database(database_settings)
    try:
        yield Harness(database, FakeClock())
    finally:
        await database.dispose()


async def _failing(_: JobContext) -> None:
    raise PermanentJobError("bad payload")


async def _succeeding(_: JobContext) -> None:
    return None


async def test_manual_retry_creates_a_linked_job_and_audits_it(
    harness: Harness, session: AsyncSession
) -> None:
    harness.handle("demo", _failing)
    admin = await insert_user(session)
    original = await harness.enqueue(payload={"file": 7})
    await harness.worker().run_once()

    retried = await harness.queue.retry(session, original, admin)
    await session.commit()
    assert retried.created
    assert retried.job.retry_of == original
    assert retried.job.payload == {"file": 7}
    assert retried.job.status == JobStatus.QUEUED
    assert retried.job.actor_id == admin
    assert retried.job.attempts == 0
    events = (
        await audit.search(session, audit.AuditFilters(action="job.retry"), limit=10, offset=0)
    )[0]
    assert [(e.actor_id, e.target_id) for e in events] == [(admin, str(original))]
    # the original keeps its history and stays dead-lettered
    assert (await harness.detail(original)).job.status == JobStatus.FAILED


async def test_repeated_retry_returns_the_first_retry_job(
    harness: Harness, session: AsyncSession
) -> None:
    harness.handle("demo", _failing)
    admin = await insert_user(session)
    original = await harness.enqueue()
    await harness.worker().run_once()
    first = await harness.queue.retry(session, original, admin)
    second = await harness.queue.retry(session, original, admin)
    await session.commit()
    assert not second.created
    assert second.job.id == first.job.id


async def test_retry_is_refused_unless_the_job_failed(
    harness: Harness, session: AsyncSession
) -> None:
    admin = await insert_user(session)
    queued = await harness.enqueue()
    with pytest.raises(InvalidJobStateError):
        await harness.queue.retry(session, queued, admin)
    with pytest.raises(JobNotFoundError):
        await harness.queue.retry(session, 999_999, admin)


async def test_dead_letter_view_and_discard(harness: Harness, session: AsyncSession) -> None:
    harness.handle("demo", _failing)
    admin = await insert_user(session)
    failed = await harness.enqueue()
    await harness.enqueue("other")  # stays queued
    await harness.worker().run_once()

    page = await harness.queue.list_dead_lettered(session)
    assert [job.id for job in page.items] == [failed]
    assert page.total == 1
    assert page.items[0].is_dead_lettered

    discarded = await harness.queue.discard(session, failed, admin)
    await session.commit()
    assert discarded.discarded_at is not None
    assert not discarded.is_dead_lettered
    assert (await harness.queue.list_dead_lettered(session)).items == []
    with pytest.raises(InvalidJobStateError):
        await harness.queue.discard(session, failed, admin)  # already discarded
    with pytest.raises(InvalidJobStateError):
        await harness.queue.retry(session, failed, admin)  # discarded jobs stay closed
    actions = [
        e.action for e in (await audit.search(session, audit.AuditFilters(), limit=10, offset=0))[0]
    ]
    assert actions == ["job.discard"]
    entry = (await audit.search(session, audit.AuditFilters(), limit=1, offset=0))[0][0]
    assert entry.changes == {
        "discarded_at": {
            "before": None,
            "after": to_jsonable_python(discarded.discarded_at),
        }
    }


async def test_discard_requires_a_dead_lettered_job(
    harness: Harness, session: AsyncSession
) -> None:
    admin = await insert_user(session)
    queued = await harness.enqueue()
    with pytest.raises(InvalidJobStateError):
        await harness.queue.discard(session, queued, admin)


async def test_list_filters_and_pagination(harness: Harness, session: AsyncSession) -> None:
    harness.handle("demo", _failing)
    harness.handle("other", _succeeding)
    for _ in range(3):
        await harness.enqueue("demo")
    await harness.enqueue("other")
    while await harness.worker().run_once():
        pass
    everything = await harness.queue.list_jobs(session)
    assert everything.total == 4
    assert [j.id for j in everything.items] == sorted(
        (j.id for j in everything.items), reverse=True
    )
    assert (await harness.queue.list_jobs(session, JobFilters(job_type="other"))).total == 1
    failed = await harness.queue.list_jobs(session, JobFilters(status="failed"))
    assert failed.total == 3
    page = await harness.queue.list_jobs(session, limit=2, offset=3)
    assert len(page.items) == 1
    assert page.total == 4
    not_dlq = await harness.queue.list_jobs(session, JobFilters(dead_lettered=False))
    assert [j.job_type for j in not_dlq.items] == ["other"]


async def test_cancel_only_before_the_job_starts(harness: Harness, session: AsyncSession) -> None:
    admin = await insert_user(session)
    queued = await harness.enqueue()
    cancelled = await harness.queue.cancel(session, queued, admin)
    await session.commit()
    assert cancelled.status == JobStatus.CANCELLED
    events, _ = await audit.search(
        session, audit.AuditFilters(action="job.cancel"), limit=1, offset=0
    )
    assert events[0].changes == {
        "status": {"before": "queued", "after": "cancelled"},
        "finished_at": {"before": None, "after": to_jsonable_python(cancelled.finished_at)},
    }
    assert await harness.worker().run_once() is False
    with pytest.raises(InvalidJobStateError):
        await harness.queue.cancel(session, queued, admin)


async def test_get_returns_none_for_an_unknown_job(harness: Harness, session: AsyncSession) -> None:
    assert await harness.queue.get(session, 12345) is None
    count = await session.scalar(text("SELECT count(*) FROM jobs"))
    assert count == 0
