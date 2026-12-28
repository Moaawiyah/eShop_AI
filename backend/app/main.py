"""FastAPI application factory and lifespan (ARCHITECTURE sections 3.1 and 3.6)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.telemetry import TelemetryConfig
from starlette.middleware.cors import CORSMiddleware

from app.api.body_limit import BodyLimitMiddleware
from app.api.draining import DrainMiddleware, DrainSignal
from app.api.errors import register_error_handlers
from app.api.middleware import RequestContextMiddleware
from app.api.request_telemetry import route_templates
from app.api.router import API_PREFIX, api_router, prepare_routes, unversioned_routers
from app.api.security import OriginCheckMiddleware, SecurityHeadersMiddleware
from app.api.security_audit import SecurityAuditMiddleware, SecurityAuditQueue
from app.bootstrap import close_components, wire_components
from app.bootstrap_telemetry import ProcessTelemetry, start_tracing
from app.bootstrap_telemetry_api import use_api_metrics
from app.core.logging import configure_logging
from app.core.readiness import Readiness
from app.core.settings import SHARED_ENVIRONMENTS, Settings, get_settings
from app.modules.auth.sessions import Clock, utc_now
from app.platform.flags import FeatureFlags

logger = logging.getLogger(__name__)
# Streams its body under `IMPORT_MAX_UPLOAD_BYTES` instead of the general body limit.
UPLOAD_ROUTES = {("POST", f"{API_PREFIX}/admin/imports/dry-runs")}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create long-lived components on start-up and release them on shutdown.

    Uvicorn stops accepting connections and waits for in-flight requests
    (up to SHUTDOWN_TIMEOUT_SECONDS) before this context exits.
    """
    settings: Settings = app.state.settings
    readiness: Readiness = app.state.readiness
    drain: DrainSignal = app.state.drain
    drain.forget_old()
    logger.info("Backend starting (environment=%s)", settings.app_env)
    security_audit: SecurityAuditQueue = app.state.security_audit
    security_audit.start()
    telemetry: ProcessTelemetry = app.state.telemetry
    telemetry.start()
    readiness.mark_ready()
    logger.info("Readiness established")
    try:
        yield
    finally:
        readiness.mark_not_ready()
        logger.info("Readiness withdrawn")
        await security_audit.close()  # in-flight requests are done: write what they queued
        await telemetry.stop_sampling()
        await close_components(app)
        await telemetry.close()
        logger.info("Backend shutting down")


def _add_middleware(app: FastAPI, settings: Settings, drain: DrainSignal) -> None:
    """Register middleware; `add_middleware` makes the last one added the outermost.

    Request flow: draining (ends connections before a stop) -> security headers ->
    request context (correlation ID, access log, last-resort 500) -> security-event
    audit (queues after the response) -> CORS -> Origin check -> body limit -> routing.
    Headers are outside the context middleware so they also cover its own 500 response;
    CORS answers preflights before the Origin check (which only sees unsafe methods
    anyway). The same-origin proxy is the primary browser path; CORS covers direct calls
    in development.
    """
    app.add_middleware(BodyLimitMiddleware, unlimited=UPLOAD_ROUTES)
    app.add_middleware(OriginCheckMiddleware, allowed_origins=settings.allowed_origins)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
        max_age=600,
    )
    app.add_middleware(SecurityAuditMiddleware)
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        SecurityHeadersMiddleware,
        hsts=settings.app_env in SHARED_ENVIRONMENTS,
        docs_enabled=settings.api_docs_enabled,
    )
    app.add_middleware(DrainMiddleware, signal=drain)


# FastAPI's own spans and logs would hold exception messages, and an environment variable can switch
# their export on. The reviewed ones are in `app.core.telemetry`.
NO_NATIVE_TELEMETRY: TelemetryConfig = {
    "tracing": False,
    "metrics": False,
    "logs": False,
    "operation_spans": False,
    "auto_configure": False,
}


def create_app(
    settings: Settings | None = None,
    *,
    clock: Clock = utc_now,
    password_hasher: PasswordHasher | None = None,
) -> FastAPI:
    """Build the application; tests pass their own settings, clock and password hasher."""
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_format)
    docs = settings.api_docs_enabled
    app = FastAPI(
        title="eShop_AI API",
        version="0.1.0",
        debug=settings.app_debug,
        lifespan=lifespan,
        openapi_url=f"{API_PREFIX}/openapi.json" if docs else None,
        docs_url=f"{API_PREFIX}/docs" if docs else None,
        redoc_url=None,
        telemetry=NO_NATIVE_TELEMETRY,
    )
    app.state.settings = settings
    app.state.readiness = Readiness()
    app.state.flags = FeatureFlags(settings)
    app.state.telemetry = ProcessTelemetry(start_tracing(settings, "eshop-backend"))
    wire_components(app, settings, clock=clock, password_hasher=password_hasher)
    app.state.security_audit = SecurityAuditQueue(app.state.database, app.state.rate_limiter)
    register_error_handlers(app)
    app.state.drain = DrainSignal(Path(settings.drain_file))
    _add_middleware(app, settings, app.state.drain)
    app.include_router(api_router)
    for router in unversioned_routers():
        app.include_router(router)
    if settings.metrics_enabled or settings.tracing_enabled:
        app.state.route_templates = route_templates(app)
    use_api_metrics(app, settings)
    prepare_routes(app)
    return app
