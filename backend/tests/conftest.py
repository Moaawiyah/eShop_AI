"""Shared fixtures: settings are isolated from the developer's `.env` and shell."""

from __future__ import annotations

import io
import json
import logging
import secrets
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet

from app.core.logging import QUIET_CLIENT_LOGGERS, JsonFormatter
from app.core.settings import SHARED_ENVIRONMENTS, Settings, get_settings
from app.database.engine import Database
from app.database.redis import RedisStore

pytest_plugins = ["tests.no_network", "tests.log_leak_capture"]

# The local fixture server (SHOP-058) lives in the repository-level `tests/fixture_server/`.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))

SETTING_VARIABLES = (
    "APP_ENV",
    "APP_DEBUG",
    "BACKEND_HOST",
    "BACKEND_PORT",
    "SHUTDOWN_TIMEOUT_SECONDS",
    "DRAIN_FILE",
    "ALLOWED_ORIGINS",
    "LOG_LEVEL",
    "LOG_FORMAT",
    "FEATURE_AI_ASSISTANT",
    "FEATURE_EXTERNAL_PRODUCT_SOURCES",
    "FEATURE_EXTERNAL_LLM",
    "FEATURE_NOTIFICATIONS",
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "POSTGRES_DB",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_MIGRATION_USER",
    "POSTGRES_MIGRATION_PASSWORD",
    "DATABASE_POOL_SIZE",
    "DATABASE_MAX_OVERFLOW",
    "DATABASE_CONNECT_TIMEOUT_SECONDS",
    "DATABASE_STATEMENT_TIMEOUT_MS",
    "REDIS_HOST",
    "REDIS_PORT",
    "REDIS_DB",
    "REDIS_USER",
    "REDIS_PASSWORD",
    "REDIS_TIMEOUT_SECONDS",
    "SESSION_COOKIE_SECURE",
    "SESSION_COOKIE_SAMESITE",
    "SESSION_IDLE_TIMEOUT_MINUTES",
    "SESSION_ABSOLUTE_TIMEOUT_HOURS",
    "SESSION_MAX_PER_USER",
    "ADMIN_SESSION_IDLE_TIMEOUT_MINUTES",
    "ADMIN_SESSION_ABSOLUTE_TIMEOUT_HOURS",
    "RATE_LIMIT_SIGNIN_PER_MINUTE",
    "RATE_LIMIT_GUEST_SESSION_PER_MINUTE",
    "RATE_LIMIT_GUEST_CART_WRITE_PER_MINUTE",
    "RATE_LIMIT_SIGNIN_ACCOUNT_PER_HOUR",
    "RATE_LIMIT_REGISTRATION_PER_HOUR",
    "RATE_LIMIT_SEARCH_PER_MINUTE",
    "RATE_LIMIT_SESSION_WRITE_PER_MINUTE",
    "MFA_ENCRYPTION_KEY",
    "REAUTH_WINDOW_MINUTES",
    "ADMIN_MFA_REQUIRED",
    "LOG_PSEUDONYM_KEY",
    "RATE_LIMIT_BACKOFF_MAX_SECONDS",
    "FORWARDED_ALLOW_IPS",
    "CART_MAX_QUANTITY_PER_ITEM",
    "WISHLIST_MAX_ITEMS",
    "SHIPPING_STANDARD_CENTS",
    "SHIPPING_EXPRESS_CENTS",
    "FREE_SHIPPING_THRESHOLD_CENTS",
    "IMPORT_MAX_UPLOAD_BYTES",
    "IMPORT_BATCH_SIZE",
    "IMPORT_REPORT_MAX_ROWS",
    "IMPORT_STAGED_RETENTION_HOURS",
    "IMPORT_STAGED_MAX_PER_USER",
    "IMPORT_FUZZY_THRESHOLD",
    "JOB_POLL_INTERVAL_SECONDS",
    "JOB_LEASE_SECONDS",
    "JOB_MAX_ATTEMPTS",
    "JOB_BACKOFF_BASE_SECONDS",
    "JOB_BACKOFF_CAP_SECONDS",
    "JOB_MAX_TOTAL_DURATION_SECONDS",
    "JOB_SCHEDULE_MISSED_WINDOW_SECONDS",
    "WORKER_HEARTBEAT_FILE",
    "WORKER_HEALTH_MAX_AGE_SECONDS",
    "SCHEDULE_SESSION_CLEANUP_ENABLED",
    "SCHEDULE_SESSION_CLEANUP_INTERVAL_SECONDS",
    "SCHEDULE_GUEST_CART_CLEANUP_ENABLED",
    "SCHEDULE_GUEST_CART_CLEANUP_INTERVAL_SECONDS",
    "GUEST_CART_MAX_AGE_DAYS",
    "SCHEDULE_PRICE_SYNC_ENABLED",
    "SCHEDULE_PRICE_SYNC_INTERVAL_SECONDS",
    "PRICE_SYNC_THRESHOLD_PERCENT",
    "PRICE_SYNC_SOURCES",
    "PRICE_SYNC_PRODUCT_STATUSES",
    "PRICE_SIMULATOR_SEED",
    "PRICE_SYNC_MANUAL_WINDOW_SECONDS",
    "INTEGRATION_ENABLED_PROVIDERS",
    "INTEGRATION_ALLOWED_HOSTS",
    "INTEGRATION_USER_AGENT",
    "HTTP_CONNECT_TIMEOUT_SECONDS",
    "HTTP_READ_TIMEOUT_SECONDS",
    "HTTP_TOTAL_TIMEOUT_SECONDS",
    "HTTP_MAX_CONNECTIONS",
    "HTTP_MAX_KEEPALIVE_CONNECTIONS",
    "HTTP_MAX_RESPONSE_BYTES",
    "HTTP_MAX_REDIRECTS",
    "HTTP_RETRY_MAX_ATTEMPTS",
    "HTTP_RETRY_BASE_DELAY_SECONDS",
    "HTTP_RETRY_MAX_DELAY_SECONDS",
    "HTTP_RETRY_MAX_TOTAL_SECONDS",
    "HTTP_RETRY_MAX_RETRY_AFTER_SECONDS",
    "PRODUCT_DATA_ADAPTER",
    "PRODUCT_DATA_FILE_PATH",
    "STORAGE_ADAPTER",
    "STORAGE_LOCAL_ROOT",
    "STORAGE_MAX_OBJECT_BYTES",
    "INTEGRATION_ALLOW_LOOPBACK_HTTP",
    "EXTERNAL_SOURCE_FIXTURE_BASE_URL",
    "EXTERNAL_SOURCE_CACHE_TTL_SECONDS",
    "EXTERNAL_SOURCE_MAX_RESPONSE_BYTES",
    "EXTERNAL_SOURCE_MAX_PAGES",
    "FEATURE_IMAGE_INGEST",
    "IMAGE_INGEST_ALLOWED_HOSTS",
    "IMAGE_MAX_BYTES",
    "IMAGE_MAX_PIXELS",
    "IMAGE_MAX_DIMENSION",
    "IMAGE_PERMITTED_LICENSES",
    "MAIL_CATCHER_HOST",
    "MAIL_CATCHER_PORT",
    "MAIL_FROM_ADDRESS",
    "MAIL_TIMEOUT_SECONDS",
    "NOTIFICATION_ENCRYPTION_KEY",
    "NOTIFICATION_MAX_AGE_SECONDS",
    "APP_PUBLIC_URL",
    "PASSWORD_RESET_TTL_MINUTES",
    "PASSWORD_RESET_MIN_RESPONSE_MS",
    "RATE_LIMIT_PASSWORD_RESET_ACCOUNT_PER_HOUR",
    "RATE_LIMIT_PASSWORD_RESET_IP_PER_HOUR",
    "GATEKEEPER_PROVIDERS",
    "GATEKEEPER_SLOT_TTL_SECONDS",
    "AI_TOKENS_PER_REQUEST",
    "AI_TOKENS_PER_SESSION",
    "AI_TOKENS_PER_DAY",
    "AI_TOKENS_PER_IP_PER_HOUR",
    "AI_TOKENS_PER_TURN",
    "AI_KEY_SALT",
    "AI_PRIVACY_STRICT",
    "AI_DEGRADED_MAX_CONCURRENCY",
    "AI_DEGRADED_RATE_PER_SECOND",
    "AI_DEGRADED_BURST",
    "AI_DEGRADED_PER_IP_PER_MINUTE",
    "AI_BUDGET_FALLBACK",
    "AI_REAL_PROVIDER_TOKENS_PER_DAY",
    "AI_REAL_PROVIDER_CENTS_PER_DAY",
    "LLM_PRICE_INPUT_CENTS_PER_MTOK",
    "LLM_PRICE_OUTPUT_CENTS_PER_MTOK",
    "RATE_LIMIT_ASSISTANT_PER_SESSION_PER_HOUR",
    "RATE_LIMIT_ASSISTANT_PER_IP_PER_HOUR",
    "RATE_LIMIT_ASSISTANT_GLOBAL_PER_MINUTE",
    "LLM_PROVIDER",
    "LLM_MODEL",
    "LLM_API_KEY",
    "LLM_EFFORT",
    "AI_REQUEST_TIMEOUT_SECONDS",
    "AI_MAX_OUTPUT_TOKENS",
    "AI_MAX_MESSAGE_CHARS",
    "AI_MAX_TOOL_CALLS_PER_TURN",
    "AI_HISTORY_TURNS",
    "AI_CONVERSATION_IDLE_TTL_SECONDS",
    "AI_CONVERSATION_MAX_AGE_SECONDS",
    "FEATURE_EXTERNAL_MCP",
    "MCP_ACCESS_TOKEN",
    "MCP_EXTERNAL_CALLS_PER_MINUTE",
    "MCP_POSTGRES_USER",
    "MCP_POSTGRES_PASSWORD",
    "ESHOP_MCP_CLIENT_TOKEN",
    "METRICS_ENABLED",
    "METRICS_HOST",
    "METRICS_PORT",
    "WORKER_METRICS_PORT",
    "METRICS_SAMPLE_INTERVAL_SECONDS",
    "TRACING_ENABLED",
    "TRACING_OTLP_ENDPOINT",
    "TRACING_SAMPLE_RATIO",
    "WATCHDOG_POSTGRES_USER",
    "WATCHDOG_POSTGRES_PASSWORD",
    "WATCHDOG_REDIS_USER",
    "WATCHDOG_REDIS_PASSWORD",
    "WATCHDOG_API_URL",
    "WATCHDOG_PORT",
    "WATCHDOG_INTERVAL_SECONDS",
    "WATCHDOG_LIMIT_SECONDS",
    "WATCHDOG_ROUNDS_TO_CHANGE",
    "WATCHDOG_SLOW_SECONDS",
    "WATCHDOG_WORKER_SILENT_SECONDS",
    "WATCHDOG_WORKER_START_SECONDS",
    "WATCHDOG_QUEUE_WAIT_SECONDS",
    "WATCHDOG_QUEUE_DEPTH",
    "WATCHDOG_RETRYING_JOBS",
    "WATCHDOG_NEW_DEAD_LETTERS",
    "WATCHDOG_BUDGET_PERCENT",
)


TEST_ONLY_PASSWORD = "test-only-not-a-secret"  # placeholder, never used to connect
TEST_ONLY_FERNET_KEY = Fernet.generate_key().decode()  # fresh per test process
TEST_ONLY_PSEUDONYM_KEY = secrets.token_urlsafe(48)  # fresh per test process, strong


def random_key_salt() -> str:
    """A fresh random `AI_KEY_SALT` (48 random bytes, URL-safe): never a fixed value."""
    return secrets.token_urlsafe(48)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Ignore the real `.env`, remove backend variables and reset the settings cache."""
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    for name in SETTING_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


TRACING_OFF = ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING")
TRACING_KEYS = ("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY", "LANGSMITH_ENDPOINT")


@pytest.fixture(autouse=True)
def langsmith_tracing_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """LangGraph must never trace to LangSmith (ADR-0020): force it off in every test."""
    for name in TRACING_OFF:
        monkeypatch.setenv(name, "false")
    for name in TRACING_KEYS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def stub_database_ping(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Outside integration tests no PostgreSQL or Redis runs: readiness pings succeed.

    Tests of the not-ready path override it again; integration tests use the
    real ping against the test database.
    """
    if request.node.get_closest_marker("integration") is None:

        async def ping(_: object) -> bool:
            return True

        monkeypatch.setattr(Database, "ping", ping)
        monkeypatch.setattr(RedisStore, "ping", ping)


def set_shared_environment_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Environment variables a valid staging or production configuration also needs."""
    monkeypatch.setenv("ADMIN_MFA_REQUIRED", "true")
    monkeypatch.setenv("MFA_ENCRYPTION_KEY", TEST_ONLY_FERNET_KEY)
    monkeypatch.setenv("LOG_PSEUDONYM_KEY", TEST_ONLY_PSEUDONYM_KEY)
    monkeypatch.setenv("AI_KEY_SALT", random_key_salt())


@pytest.fixture
def make_settings() -> Callable[..., Settings]:
    """Build settings without reading any `.env` file."""

    def build(**values: Any) -> Settings:
        # Shared environments require store passwords; tests of that rule pass "".
        if values.get("app_env") in SHARED_ENVIRONMENTS:
            values.setdefault("postgres_password", TEST_ONLY_PASSWORD)
            values.setdefault("redis_password", TEST_ONLY_PASSWORD)
            values.setdefault("session_cookie_secure", True)
            values.setdefault("ai_key_salt", random_key_salt())
            values.setdefault("admin_mfa_required", True)
            values.setdefault("mfa_encryption_key", TEST_ONLY_FERNET_KEY)
            values.setdefault("log_pseudonym_key", TEST_ONLY_PSEUDONYM_KEY)
        return Settings(_env_file=None, **values)

    return build


class LogCapture:
    """JSON log lines written through an extra handler using the app formatter."""

    def __init__(self) -> None:
        self.stream = io.StringIO()

    @property
    def text(self) -> str:
        return self.stream.getvalue()

    @property
    def records(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.text.splitlines() if line]


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    """Undo global logging changes made by configure_logging or create_app."""
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    names = ("uvicorn", "uvicorn.error", "uvicorn.access")
    saved = {n: (logging.getLogger(n).propagate, logging.getLogger(n).disabled) for n in names}
    client_levels = {n: logging.getLogger(n).level for n in QUIET_CLIENT_LOGGERS}
    yield
    for name, client_level in client_levels.items():
        logging.getLogger(name).setLevel(client_level)
    root.handlers[:] = handlers
    root.setLevel(level)
    for name, (propagate, disabled) in saved.items():
        logging.getLogger(name).propagate = propagate
        logging.getLogger(name).disabled = disabled


@pytest.fixture
def log_capture() -> Iterator[LogCapture]:
    """Capture all root log output as JSON (after the app has configured logging)."""
    capture = LogCapture()
    handler = logging.StreamHandler(capture.stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(lambda record: record.name.startswith("app"))  # skip client library logs
    logging.getLogger().addHandler(handler)
    yield capture
    logging.getLogger().removeHandler(handler)
