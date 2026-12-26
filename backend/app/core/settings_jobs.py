"""Background worker, retry and schedule settings (SHOP-052, ADR-0016).

Schedules that call external sources must default to disabled (FR-PLAT-013); the two local
cleanup schedules are enabled by default because they only touch local data.
"""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings

from app.core.worker_heartbeat import DEFAULT_HEARTBEAT_FILE


class JobSettings(BaseSettings):
    job_poll_interval_seconds: float = Field(default=2.0, ge=0.05, le=60)
    # Below 15 s a single lost renewal could end the lease while its job still runs.
    job_lease_seconds: int = Field(default=60, ge=15, le=3600)
    job_max_attempts: int = Field(default=5, ge=1, le=20)
    job_backoff_base_seconds: float = Field(default=5.0, ge=0.1, le=3600)
    job_backoff_cap_seconds: float = Field(default=900.0, ge=1, le=86_400)
    job_max_total_duration_seconds: int = Field(default=86_400, ge=60, le=604_800)
    # Slots missed while the worker was down are fired only within this window.
    job_schedule_missed_window_seconds: int = Field(default=900, ge=0, le=86_400)
    # Health signal: the worker touches this file each loop and a `.scheduler` file next to it after
    # each schedule tick; `--healthcheck` needs both fresh (app/worker_health.py).
    worker_heartbeat_file: str = Field(default=DEFAULT_HEARTBEAT_FILE, min_length=1)
    worker_health_max_age_seconds: int = Field(default=60, ge=5, le=3600)

    # Local cleanup schedules (see `app.handlers` for exactly what each purges).
    schedule_session_cleanup_enabled: bool = True
    schedule_session_cleanup_interval_seconds: int = Field(default=3600, ge=60, le=604_800)
    schedule_guest_cart_cleanup_enabled: bool = True
    schedule_guest_cart_cleanup_interval_seconds: int = Field(default=86_400, ge=60, le=604_800)
    # Unconfirmed staged import files older than IMPORT_STAGED_RETENTION_HOURS are deleted.
    schedule_import_file_cleanup_enabled: bool = True
    schedule_import_file_cleanup_interval_seconds: int = Field(default=3600, ge=60, le=604_800)
    # Guest carts untouched for this many days are deleted.
    guest_cart_max_age_days: int = Field(default=30, ge=1, le=365)
