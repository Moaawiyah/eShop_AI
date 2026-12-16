"""Scheduled cleanup handlers (SHOP-052): idempotent, scoped, and wired by the composition root."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from app.database.redis import RedisStore, redis_key
from app.handlers import build_registry, build_schedules
from app.modules.auth.maintenance import (
    JOB_SESSION_CLEANUP,
    purge_dangling_session_index,
    session_cleanup_handler,
)
from app.modules.auth.sessions import SessionStore
from app.modules.cart.maintenance import (
    JOB_GUEST_CART_CLEANUP,
    guest_cart_cleanup_handler,
    purge_stale_guest_carts,
)
from app.platform.jobs import JobContext, JobStatus
from app.platform.notifications import JOB_SEND_NOTIFICATION
from tests.integration.catalog_factories import add_category, add_product
from tests.integration.jobs_support import FakeClock, Harness

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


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


async def add_user(database: Database, email: str) -> int:
    async with database.session() as session:
        user_id = await session.scalar(
            text(
                "INSERT INTO users (email, display_name, password_hash) VALUES (:e, 'U', :h) "
                "RETURNING id"
            ),
            {"e": email, "h": "$argon2id$v=19$m=8,t=1,p=1$c29tZXNhbHQ$b2xkaGFzaG9sZGhhc2hvbGQ"},
        )
        await session.commit()
    return int(user_id or 0)


async def add_cart(
    database: Database, *, updated: datetime, guest: str | None = None, user_id: int | None = None
) -> int:
    async with database.session() as session:
        cart_id = await session.scalar(
            text(
                "INSERT INTO carts (user_id, guest_token_hash, updated_at) "
                "VALUES (:u, :g, :t) RETURNING id"
            ),
            {"u": user_id, "g": guest, "t": updated},
        )
        await session.commit()
    return int(cart_id or 0)


async def cart_count(database: Database) -> int:
    async with database.session() as session:
        return int(await session.scalar(text("SELECT count(*) FROM carts")) or 0)


async def test_stale_guest_carts_are_deleted_and_the_rest_kept(database: Database) -> None:
    user_id = await add_user(database, "keeper@example.test")
    old = NOW - timedelta(days=45)
    await add_cart(database, updated=old, guest="stale-1")
    await add_cart(database, updated=old, guest="stale-2")
    fresh = await add_cart(database, updated=NOW - timedelta(days=2), guest="fresh")
    mine = await add_cart(database, updated=old, user_id=user_id)  # customer carts are never purged
    cutoff = NOW - timedelta(days=30)

    assert await purge_stale_guest_carts(database.sessions, cutoff, batch_size=1) == 2
    assert await purge_stale_guest_carts(database.sessions, cutoff) == 0  # idempotent
    async with database.session() as session:
        remaining = set((await session.scalars(text("SELECT id FROM carts"))).all())
    assert remaining == {fresh, mine}


async def test_guest_cart_items_cascade_with_the_cart(database: Database) -> None:
    async with database.session() as session:
        category = await add_category(session)
        product = (await add_product(session, category)).id
        await session.commit()
    cart = await add_cart(database, updated=NOW - timedelta(days=60), guest="gone")
    async with database.session() as session:
        await session.execute(
            text(
                "INSERT INTO cart_items (cart_id, product_id, quantity, price_cents_when_added) "
                "VALUES (:c, :p, 1, 100)"
            ),
            {"c": cart, "p": product},
        )
        await session.commit()
    assert await purge_stale_guest_carts(database.sessions, NOW - timedelta(days=30)) == 1
    async with database.session() as session:
        assert await session.scalar(text("SELECT count(*) FROM cart_items")) == 0


async def test_dangling_session_index_members_are_removed_live_ones_kept(
    redis: RedisStore, database_settings: Settings
) -> None:
    store = SessionStore(redis, database_settings)
    user_id = 987_650
    live = await store.create(user_id=user_id)
    dead = await store.create(user_id=user_id)
    await redis.client.delete(redis_key("session", dead.record.id_hash))  # idle TTL expiry
    members_before = await store.member_hashes(user_id)
    assert len(members_before) == 2

    first = await purge_dangling_session_index(redis)
    assert first["members_removed"] >= 1
    assert await store.member_hashes(user_id) == [live.record.id_hash]
    assert (await purge_dangling_session_index(redis))["members_removed"] == 0  # idempotent
    assert await store.peek(live.record.id_hash) is not None  # a live session is untouched
    await store.revoke_user(user_id)


async def test_cleanup_handlers_run_through_the_worker(
    database: Database, redis: RedisStore, database_settings: Settings
) -> None:
    harness = Harness(database, FakeClock(NOW))
    await add_cart(database, updated=NOW - timedelta(days=90), guest="old")
    harness.handle(JOB_SESSION_CLEANUP, session_cleanup_handler(redis))
    harness.handle(
        JOB_GUEST_CART_CLEANUP,
        guest_cart_cleanup_handler(database.sessions, timedelta(days=30), lambda: NOW),
    )
    carts = await harness.enqueue(JOB_GUEST_CART_CLEANUP)
    sessions = await harness.enqueue(JOB_SESSION_CLEANUP)
    worker = harness.worker()
    assert await worker.run_once()
    assert await worker.run_once()
    cart_job = (await harness.detail(carts)).job
    assert cart_job.status == JobStatus.SUCCEEDED
    assert cart_job.result == {"guest_carts_removed": 1}
    assert (await harness.detail(sessions)).job.status == JobStatus.SUCCEEDED
    assert await cart_count(database) == 0


async def test_composition_root_registers_both_cleanups(
    database: Database, redis: RedisStore, database_settings: Settings
) -> None:
    settings = database_settings
    registry = build_registry(settings, database, redis)
    # `import_products` (SHOP-055), `ingest_image` (SHOP-062) and `send_notification` are also
    # registered next to the cleanups
    assert registry.job_types() == [
        "auth.revoke_user_sessions",
        JOB_GUEST_CART_CLEANUP,
        "cleanup.import_files",
        JOB_SESSION_CLEANUP,
        "import_products",
        "ingest_image",
        "price_sync",
        JOB_SEND_NOTIFICATION,
    ]
    handler = registry.get(JOB_GUEST_CART_CLEANUP)
    assert handler is not None
    result = await handler(JobContext(1, JOB_GUEST_CART_CLEANUP, {}, 1, "cid"))
    assert result is not None
    assert result.summary == {"guest_carts_removed": 0}


def test_schedules_follow_their_enable_flags() -> None:
    both = {s.name: s for s in build_schedules(Settings(_env_file=None))}
    assert both["session-cleanup"].enabled
    assert both["guest-cart-cleanup"].enabled
    assert both["import-file-cleanup"].enabled
    off = build_schedules(
        Settings(
            _env_file=None,
            schedule_session_cleanup_enabled=False,
            schedule_guest_cart_cleanup_enabled=False,
            schedule_import_file_cleanup_enabled=False,
        )
    )
    assert not any(spec.enabled for spec in off)
