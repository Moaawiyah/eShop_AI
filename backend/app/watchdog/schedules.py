"""The schedules to watch, from the same settings as the worker's.

Not `app.handlers.build_schedules`: that would load every business module into this process. A test
compares both lists.
"""

from __future__ import annotations

from app.core.settings import Settings
from app.platform.jobs import ScheduleSpec

NOT_NEEDED = ""  # the job type: nothing is enqueued here


def watched_schedules(settings: Settings) -> list[ScheduleSpec]:
    return [
        ScheduleSpec(name, NOT_NEEDED, interval, enabled)
        for name, interval, enabled in (
            (
                "session-cleanup",
                settings.schedule_session_cleanup_interval_seconds,
                settings.schedule_session_cleanup_enabled,
            ),
            (
                "guest-cart-cleanup",
                settings.schedule_guest_cart_cleanup_interval_seconds,
                settings.schedule_guest_cart_cleanup_enabled,
            ),
            (
                "import-file-cleanup",
                settings.schedule_import_file_cleanup_interval_seconds,
                settings.schedule_import_file_cleanup_enabled,
            ),
            (
                "price-sync",
                settings.schedule_price_sync_interval_seconds,
                settings.schedule_price_sync_enabled,
            ),
        )
    ]
