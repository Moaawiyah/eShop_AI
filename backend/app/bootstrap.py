"""Composition root (ARCHITECTURE 3.1 and 3.6): builds and wires long-lived components.

Components are stored on the application state and released on shutdown.
"""

from __future__ import annotations

from fastapi import FastAPI

from app.core.readiness import Readiness
from app.core.settings import Settings
from app.database.engine import Database
from app.database.redis import RedisStore


def wire_components(app: FastAPI, settings: Settings) -> None:
    """Create the database engine and Redis client (no connections yet) and register
    their readiness checks. Redis is non-critical: without it catalog reads continue
    and session-dependent requests fail with 503 (ARCHITECTURE 12.5, ADR-0012)."""
    database = Database(settings)
    app.state.database = database
    redis = RedisStore(settings)
    app.state.redis = redis
    readiness: Readiness = app.state.readiness
    readiness.register_check("database", database.ping)
    readiness.register_check("redis", redis.ping, critical=False)


async def close_components(app: FastAPI) -> None:
    """Release pooled connections; safe to call when nothing was opened."""
    database: Database = app.state.database
    await database.dispose()
    redis: RedisStore = app.state.redis
    await redis.close()
