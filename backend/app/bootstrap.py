"""Composition root (ARCHITECTURE 3.1 and 3.6): builds and wires long-lived components.

Components are stored on the application state and released on shutdown.
"""

from __future__ import annotations

from argon2 import PasswordHasher
from fastapi import FastAPI

from app.bootstrap_integrations import close_integrations, wire_integrations
from app.core.readiness import Readiness
from app.core.settings import Settings
from app.core.shipping import ShippingRates
from app.database.engine import Database
from app.database.redis import RedisStore
from app.database.silence import ANSWER_MARGIN_SECONDS
from app.integrations.mcp import ToolAuditLog
from app.modules.ai.components import build_assistant_components
from app.modules.ai.hooks import conversation_eraser
from app.modules.ai.telemetry import (
    CombinedTelemetry,
    MetricsTelemetry,
    StructuredLogTelemetry,
    turn_observer,
)
from app.modules.auth.components import build_auth_components
from app.modules.auth.sessions import Clock, utc_now
from app.modules.cart.hooks import guest_cart_merger
from app.modules.payments import PaymentSimulator
from app.platform.jobs import JobQueue, RetryPolicy
from app.platform.notifications import FernetSealer, NotificationManager
from app.platform.rate_limit import RateLimiter, RateRules


def wire_components(
    app: FastAPI,
    settings: Settings,
    *,
    clock: Clock = utc_now,
    password_hasher: PasswordHasher | None = None,
) -> None:
    """Create the database engine and Redis client (no connections yet) and register
    their readiness checks. Redis is non-critical: without it catalog reads continue
    and session-dependent requests fail with 503 (ARCHITECTURE 12.5, ADR-0012).
    `clock` and `password_hasher` are test injection points."""
    statement_limit = settings.database_statement_timeout_ms / 1000
    database = Database(settings, answer_limit_seconds=statement_limit + ANSWER_MARGIN_SECONDS)
    app.state.database = database
    redis = RedisStore(settings)
    app.state.redis = redis
    app.state.assistant = build_assistant_components(settings, redis, clock=clock)
    app.state.tool_audit = ToolAuditLog()  # shared by every per-request tool registry
    app.state.auth = build_auth_components(
        settings,
        redis,
        clock=clock,
        hasher=password_hasher,
        session_end_hooks=[conversation_eraser(app.state.assistant.conversations)],
        sign_in_hooks=[
            guest_cart_merger(
                database,
                settings.cart_max_quantity_per_item,
                ShippingRates(
                    standard_cents=settings.shipping_standard_cents,
                    express_cents=settings.shipping_express_cents,
                    free_threshold_cents=settings.free_shipping_threshold_cents,
                ),
            )
        ],
    )
    app.state.payment_authorizer = PaymentSimulator()  # the payment port (tests may replace)
    app.state.notifications = NotificationManager(  # emails are sent by the worker's job
        JobQueue(
            RetryPolicy(
                max_attempts=settings.job_max_attempts,
                base_seconds=settings.job_backoff_base_seconds,
                cap_seconds=settings.job_backoff_cap_seconds,
                max_total_seconds=settings.job_max_total_duration_seconds,
            )
        ),
        FernetSealer(settings.notification_keys),
        email_enabled=settings.email_enabled,
        clock=clock,
    )
    app.state.rate_limiter = RateLimiter(redis)
    app.state.rate_rules = RateRules.from_settings(settings)
    readiness: Readiness = app.state.readiness
    readiness.register_check("database", database.ping)
    readiness.register_check("redis", redis.ping, critical=False)
    wire_integrations(app, settings)
    app.state.assistant_observer = turn_observer(  # content-free `ai_turn` events (SHOP-070)
        CombinedTelemetry(StructuredLogTelemetry(), MetricsTelemetry()),
        app.state.gatekeeper.cost_cents,
    )


async def close_components(app: FastAPI) -> None:
    """Release pooled connections; safe to call when nothing was opened."""
    database: Database = app.state.database
    await database.dispose()
    redis: RedisStore = app.state.redis
    await redis.close()
    await close_integrations(app)
