"""Composition root for background jobs (ADR-0016): registers handlers and schedules.

`app.platform` never imports modules; this file is where module handlers meet the runner.
Payloads are empty for the cleanup jobs; each purge is described in its module:
`app.modules.auth.maintenance` (dangling Redis session-index members) and
`app.modules.cart.maintenance` (stale guest carts) and `app.modules.imports.maintenance`
(unconfirmed staged import files past their retention). `import_products` (SHOP-055) is enqueued by
the admin import endpoints and runs `app.modules.imports.handler`. `ingest_image` (SHOP-062) runs
`app.modules.imports.images` with the ingestor the worker builds only when
`FEATURE_IMAGE_INGEST` is on.
"""

from __future__ import annotations

from datetime import timedelta

from app.core.settings import Settings
from app.database.engine import Database
from app.database.redis import RedisStore
from app.integrations.product_data.simulator import SimulatedPriceSource
from app.integrations.registry import build_email_sender, build_product_data, build_storage
from app.integrations.storage.ingest import ImageIngestor
from app.modules.auth.maintenance import JOB_SESSION_CLEANUP, session_cleanup_handler
from app.modules.auth.revocation import JOB_REVOKE_USER_SESSIONS, revoke_user_sessions_handler
from app.modules.auth.sessions import SessionStore
from app.modules.cart.maintenance import JOB_GUEST_CART_CLEANUP, guest_cart_cleanup_handler
from app.modules.catalog.profile import catalog_profile
from app.modules.imports.handler import JOB_IMPORT_PRODUCTS, import_products_handler
from app.modules.imports.images import JOB_INGEST_IMAGE, ingest_image_handler
from app.modules.imports.maintenance import JOB_IMPORT_FILE_CLEANUP, import_file_cleanup_handler
from app.modules.imports.price_sync import (
    JOB_PRICE_SYNC,
    PriceSyncRunner,
    price_sync_handler,
)
from app.modules.imports.price_sync import (
    SCHEDULE_NAME as PRICE_SYNC_SCHEDULE,
)
from app.platform.jobs import JobQueue, JobRegistry, RetryPolicy, ScheduleSpec
from app.platform.notifications import (
    JOB_SEND_NOTIFICATION,
    FernetSealer,
    send_notification_handler,
)


def build_registry(
    settings: Settings,
    database: Database,
    redis: RedisStore,
    image_ingestor: ImageIngestor | None = None,
) -> JobRegistry:
    registry = JobRegistry()
    registry.register(JOB_SESSION_CLEANUP, session_cleanup_handler(redis))
    registry.register(
        JOB_REVOKE_USER_SESSIONS, revoke_user_sessions_handler(SessionStore(redis, settings))
    )
    registry.register(
        JOB_GUEST_CART_CLEANUP,
        guest_cart_cleanup_handler(
            database.sessions, timedelta(days=settings.guest_cart_max_age_days)
        ),
    )
    registry.register(
        JOB_IMPORT_FILE_CLEANUP,
        import_file_cleanup_handler(
            database.sessions, timedelta(hours=settings.import_staged_retention_hours)
        ),
    )
    registry.register(
        JOB_IMPORT_PRODUCTS,
        import_products_handler(
            database.sessions,
            build_product_data(settings),
            batch_size=settings.import_batch_size,
            image_hosts=settings.catalog_image_hosts,
            fuzzy_threshold=settings.import_fuzzy_threshold,
            profile=catalog_profile(settings.catalog_profile),
            photograph_queue=JobQueue(
                RetryPolicy(
                    max_attempts=settings.job_max_attempts,
                    base_seconds=settings.job_backoff_base_seconds,
                    cap_seconds=settings.job_backoff_cap_seconds,
                    max_total_seconds=settings.job_max_total_duration_seconds,
                )
            ),
        ),
    )
    runner = PriceSyncRunner(
        database.sessions,
        lambda slot, baseline: SimulatedPriceSource(settings.price_simulator_seed, slot, baseline),
        threshold_percent=settings.price_sync_threshold_percent,
        sources=settings.price_sync_source_list,
        statuses=settings.price_sync_status_list,
    )
    registry.register(JOB_PRICE_SYNC, price_sync_handler(runner, database.sessions))
    registry.register(
        JOB_INGEST_IMAGE,
        ingest_image_handler(
            database.sessions,
            image_ingestor,  # None unless FEATURE_IMAGE_INGEST: then the job fails, no fetch
            build_storage(settings),
            permitted_licenses=settings.image_permitted_licenses,
        ),
    )
    registry.register(
        JOB_SEND_NOTIFICATION,
        send_notification_handler(
            database.sessions,
            build_email_sender(settings),
            FernetSealer(settings.notification_keys),
            max_age=timedelta(seconds=settings.notification_max_age_seconds),
        ),
    )
    return registry


def build_schedules(settings: Settings) -> list[ScheduleSpec]:
    """Declarative schedule list; every entry has its own enable flag."""
    return [
        ScheduleSpec(
            "session-cleanup",
            JOB_SESSION_CLEANUP,
            settings.schedule_session_cleanup_interval_seconds,
            settings.schedule_session_cleanup_enabled,
        ),
        ScheduleSpec(
            "guest-cart-cleanup",
            JOB_GUEST_CART_CLEANUP,
            settings.schedule_guest_cart_cleanup_interval_seconds,
            settings.schedule_guest_cart_cleanup_enabled,
        ),
        ScheduleSpec(
            "import-file-cleanup",
            JOB_IMPORT_FILE_CLEANUP,
            settings.schedule_import_file_cleanup_interval_seconds,
            settings.schedule_import_file_cleanup_enabled,
        ),
        # Simulated prices only, no network call; off unless enabled (ADR-0017).
        ScheduleSpec(
            PRICE_SYNC_SCHEDULE,
            JOB_PRICE_SYNC,
            settings.schedule_price_sync_interval_seconds,
            settings.schedule_price_sync_enabled,
        ),
    ]
