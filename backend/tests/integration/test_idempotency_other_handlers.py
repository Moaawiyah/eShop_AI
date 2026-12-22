"""`ingest_image`, the cleanups and `auth.revoke_user_sessions` under crashes, lease expiry,
retries and concurrency (SHOP-052): the observable effect happens exactly once."""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from app.database.redis import RedisStore
from app.integrations.storage.memory import MemoryStorage
from app.modules.auth.revocation import JOB_REVOKE_USER_SESSIONS, revoke_user_sessions_handler
from app.modules.auth.sessions import SessionStore
from app.modules.cart.maintenance import (
    JOB_GUEST_CART_CLEANUP,
    guest_cart_cleanup_handler,
    purge_stale_guest_carts,
)
from app.modules.catalog import ProductImageIngest
from app.modules.imports.images import ingest_image_handler
from app.platform.jobs import JobContext, JobRegistry, JobStatus, LeaseLostError
from tests.integration.catalog_factories import add_category, add_product
from tests.integration.idempotency_support import (
    LEASE,
    ProcessCrash,
    crash_after,
    expire_and_reclaim,
    take_over,
)
from tests.integration.jobs_support import FakeClock, Harness
from tests.integration.test_image_ingest_job import context, images
from tests.integrations.image_support import make_ingestor, serve_png

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
LICENSES = ["cc0-1.0", "cc-by-4.0"]


@pytest.fixture
async def database(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Database]:
    database = Database(database_settings)
    try:
        yield database
    finally:
        await database.dispose()


@pytest.fixture
async def redis(live_redis: None, database_settings: Settings) -> AsyncIterator[RedisStore]:
    store = RedisStore(database_settings)
    try:
        yield store
    finally:
        await store.close()


async def product(database: Database) -> int:
    async with database.session() as session, session.begin():
        return (await add_product(session, await add_category(session))).id


def image_handler(database: Database, ingestor: Any) -> Any:
    return ingest_image_handler(
        database.sessions,
        ingestor,
        MemoryStorage(),
        permitted_licenses=LICENSES,
        clock=lambda: NOW,
    )


async def test_an_image_crash_before_the_record_commits_leaves_one_object_and_one_row(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    product_id = await product(database)
    ingestor, _, storage = make_ingestor(serve_png)
    run = image_handler(database, ingestor)
    real = ProductImageIngest.record

    async def dying(self: ProductImageIngest, *args: Any) -> bool:
        raise ProcessCrash

    monkeypatch.setattr(ProductImageIngest, "record", dying)
    with pytest.raises(ProcessCrash):  # (a) fetched and stored, record not committed
        await run(context(product_id))
    assert await images(database) == []
    monkeypatch.setattr(ProductImageIngest, "record", real)
    assert (await run(context(product_id))).summary == {"ingested": 1, "unchanged": 0}
    assert len(await images(database)) == 1
    assert len(storage.objects) == 1  # content-addressed: the re-fetch rewrote the same key


async def test_an_image_crash_after_the_commit_does_not_record_or_fetch_again(
    database: Database, clean_tables: Engine
) -> None:
    product_id = await product(database)
    ingestor, harness, _ = make_ingestor(serve_png)
    queue = Harness(database, FakeClock(NOW))
    job = await queue.enqueue("ingest_image", payload=context(product_id).payload)
    queue.handle("ingest_image", crash_after(image_handler(database, ingestor)))
    with pytest.raises(ProcessCrash):  # (b)
        await queue.worker("w1").run_once()
    await expire_and_reclaim(queue)
    queue.registry = JobRegistry()
    queue.handle("ingest_image", image_handler(database, ingestor))
    assert await queue.worker("w2").run_once() is True
    assert (await queue.detail(job)).job.result == {"ingested": 0, "unchanged": 1}
    assert len(await images(database)) == 1
    assert len(harness.requests) == 1


async def test_two_concurrent_image_executions_record_one_image(database: Database) -> None:
    product_id = await product(database)
    ingestor, _, _ = make_ingestor(serve_png)
    real, inside, gate = ingestor.ingest, asyncio.Event(), asyncio.Event()
    entered = 0

    async def gated(*args: Any) -> Any:
        nonlocal entered
        entered += 1
        if entered == 2:
            inside.set()
        await gate.wait()  # both executions have passed the "already ingested" check
        return await real(*args)

    ingestor.ingest = gated  # type: ignore[method-assign]
    run = image_handler(database, ingestor)
    tasks = [asyncio.create_task(run(context(product_id))) for _ in range(2)]
    await inside.wait()
    gate.set()
    results = [await task for task in tasks]
    assert sorted(r.summary["ingested"] for r in results) == [0, 1]
    assert len(await images(database)) == 1


async def test_a_stale_image_execution_records_nothing(database: Database) -> None:
    product_id = await product(database)
    ingestor, _, _ = make_ingestor(serve_png)
    queue = Harness(database, FakeClock(NOW))
    await queue.enqueue("ingest_image", payload=context(product_id).payload)
    stale = await queue.repository.claim("old", LEASE)
    assert stale is not None
    fresh = await take_over(queue, "new")
    run = image_handler(database, ingestor)
    payload = context(product_id).payload
    with pytest.raises(LeaseLostError):
        await run(JobContext(stale.id, "ingest_image", payload, 1, "c", worker_id="old"))
    assert await images(database) == []
    result = await run(JobContext(fresh.id, "ingest_image", payload, 2, "c", worker_id="new"))
    assert result.summary == {"ingested": 1, "unchanged": 0}
    assert len(await images(database)) == 1


async def add_guest_carts(
    database: Database, count: int, updated: datetime, prefix: str = "guest"
) -> None:
    async with database.session() as session:
        for n in range(count):
            await session.execute(
                text("INSERT INTO carts (guest_token_hash, updated_at) VALUES (:g, :t)"),
                {"g": f"{prefix}-{n}", "t": updated},
            )
        await session.commit()


async def test_concurrent_cart_purges_delete_each_cart_once(
    database: Database, clean_tables: Engine
) -> None:
    await add_guest_carts(database, 9, NOW - timedelta(days=45))
    await add_guest_carts(database, 1, NOW, "fresh")  # kept
    cutoff = NOW - timedelta(days=30)
    removed = await asyncio.gather(
        *(purge_stale_guest_carts(database.sessions, cutoff, batch_size=2) for _ in range(3))
    )
    assert sum(removed) == 9  # (d) no cart is counted or deleted twice
    with clean_tables.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM carts")).scalar_one() == 1


async def test_a_cart_cleanup_crash_after_the_commit_is_harmless_when_reclaimed(
    database: Database,
) -> None:
    await add_guest_carts(database, 3, NOW - timedelta(days=45))
    handler = guest_cart_cleanup_handler(database.sessions, timedelta(days=30), lambda: NOW)
    queue = Harness(database, FakeClock(NOW))
    job = await queue.enqueue(JOB_GUEST_CART_CLEANUP)
    queue.handle(JOB_GUEST_CART_CLEANUP, crash_after(handler))
    with pytest.raises(ProcessCrash):
        await queue.worker("w1").run_once()
    await expire_and_reclaim(queue)
    queue.registry = JobRegistry()
    queue.handle(JOB_GUEST_CART_CLEANUP, handler)
    assert await queue.worker("w2").run_once() is True
    detail = await queue.detail(job)
    assert detail.job.status == JobStatus.SUCCEEDED
    assert detail.job.result == {"guest_carts_removed": 0}


def revoke_context(user_id: int, after: int | None, job_id: int = 1) -> JobContext:
    payload: dict[str, Any] = {"user_id": user_id}
    if after is not None:
        payload["after_generation"] = after
    return JobContext(job_id, JOB_REVOKE_USER_SESSIONS, payload, 1, "c")


async def test_a_repeated_revocation_job_keeps_the_session_opened_after_the_reset(
    redis: RedisStore, database_settings: Settings
) -> None:
    store = SessionStore(redis, database_settings)
    run = revoke_user_sessions_handler(store)
    user_id = secrets.randbelow(10**9) + 10**10
    after = await store.current_generation(user_id)
    old = await store.create(user_id=user_id)  # created with the old password in the window
    first = await run(revoke_context(user_id, after))
    assert first.summary == {"sessions_revoked": 1}
    assert await store.load(old.token) is None
    new = await store.create(user_id=user_id)  # the user signs in with the new password
    again = await run(revoke_context(user_id, after))  # (b)/(c): reclaimed or retried
    assert again.summary == {"sessions_revoked": 0, "already_revoked": 1}
    assert await store.load(new.token) is not None
    assert await store.current_generation(user_id) == after + 1
    await store.revoke_user(user_id)


async def test_concurrent_revocation_jobs_advance_the_generation_once(
    redis: RedisStore, database_settings: Settings
) -> None:
    store = SessionStore(redis, database_settings)
    run = revoke_user_sessions_handler(store)
    user_id = secrets.randbelow(10**9) + 2 * 10**10
    after = await store.current_generation(user_id)
    await store.create(user_id=user_id)
    results = await asyncio.gather(*(run(revoke_context(user_id, after)) for _ in range(4)))
    assert sorted(r.summary.get("already_revoked", 0) for r in results) == [0, 1, 1, 1]
    assert await store.current_generation(user_id) == after + 1
    await store.revoke_user(user_id)


async def test_a_job_without_a_recorded_generation_still_revokes(
    redis: RedisStore, database_settings: Settings
) -> None:
    store = SessionStore(redis, database_settings)
    user_id = secrets.randbelow(10**9) + 3 * 10**10
    issued = await store.create(user_id=user_id)
    result = await revoke_user_sessions_handler(store)(revoke_context(user_id, None))
    assert result.summary == {"sessions_revoked": 1}
    assert await store.load(issued.token) is None


async def test_the_session_index_cleanup_is_safe_to_repeat_concurrently(
    redis: RedisStore, database_settings: Settings
) -> None:
    from app.database.redis import redis_key
    from app.modules.auth.maintenance import purge_dangling_session_index

    store = SessionStore(redis, database_settings)
    user_id = secrets.randbelow(10**9) + 4 * 10**10
    live = await store.create(user_id=user_id)
    dead = await store.create(user_id=user_id)
    await redis.client.delete(redis_key("session", dead.record.id_hash))
    await asyncio.gather(*(purge_dangling_session_index(redis) for _ in range(3)))
    assert await store.member_hashes(user_id) == [live.record.id_hash]
    assert await store.load(live.token) is not None
    await store.revoke_user(user_id)
