"""The Watchdog (SHOP-090, ADR-0028): its own accounts, what it watches and when it speaks up.

Only `python -m app.watchdog` uses these values. The passwords have no default: it refuses to start
without them, or when they belong to another role.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings


class WatchdogSettings(BaseSettings):
    watchdog_postgres_user: str = Field(default="eshop_watchdog", pattern=r"^[a-z][a-z0-9_]{0,62}$")
    watchdog_postgres_password: SecretStr = SecretStr("")
    watchdog_redis_user: str = Field(default="eshop_watchdog", pattern=r"^[a-z][a-z0-9_]{0,62}$")
    watchdog_redis_password: SecretStr = SecretStr("")
    watchdog_api_url: str = "http://127.0.0.1:9464"  # the API's metrics port; `/ready` is added
    watchdog_port: int = Field(default=9466, ge=1, le=65535)  # on METRICS_HOST

    watchdog_interval_seconds: float = Field(default=15.0, ge=0.1, le=300)
    watchdog_limit_seconds: float = Field(default=3.0, ge=0.1, le=30)  # for each check
    # A state changes only after this many rounds in a row; 1 would let it flap.
    watchdog_rounds_to_change: int = Field(default=3, ge=2, le=20)

    watchdog_slow_seconds: float = Field(default=1.0, gt=0, le=30)
    watchdog_worker_silent_seconds: float = Field(default=90.0, ge=1, le=3600)
    # After its own start the Watchdog calls a missing worker `unknown` for this long: both may be
    # starting together.
    watchdog_worker_start_seconds: float = Field(default=120.0, ge=0, le=3600)
    watchdog_queue_wait_seconds: float = Field(default=300.0, ge=1, le=86_400)
    watchdog_queue_depth: int = Field(default=100, ge=1, le=1_000_000)
    watchdog_retrying_jobs: int = Field(default=5, ge=1, le=1_000_000)
    watchdog_new_dead_letters: int = Field(default=1, ge=1, le=1_000_000)  # within an hour
    watchdog_budget_percent: int = Field(default=80, ge=1, le=100)

    @field_validator("watchdog_api_url")
    @classmethod
    def _plain_base_url(cls, value: str) -> str:
        url = value.strip().rstrip("/")
        try:
            parts = urlsplit(url)
            _ = parts.port  # raises ValueError for an invalid port
        except ValueError:
            parts = urlsplit("")
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or url != f"{parts.scheme}://{parts.netloc}"
            or "@" in parts.netloc
        ):
            raise ValueError("WATCHDOG_API_URL must be http(s)://host[:port]")
        return url

    @model_validator(mode="after")
    def _a_check_ends_before_the_next_round(self) -> WatchdogSettings:
        if self.watchdog_limit_seconds >= self.watchdog_interval_seconds:
            raise ValueError("WATCHDOG_LIMIT_SECONDS must be below WATCHDOG_INTERVAL_SECONDS")
        if self.watchdog_slow_seconds >= self.watchdog_limit_seconds:
            raise ValueError("WATCHDOG_SLOW_SECONDS must be below WATCHDOG_LIMIT_SECONDS")
        return self
