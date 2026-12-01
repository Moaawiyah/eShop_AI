"""Composition root (ARCHITECTURE 3.1 and 3.6): builds and wires long-lived components.

Components are stored on the application state and released on shutdown.
"""

from __future__ import annotations

from fastapi import FastAPI

from app.core.readiness import Readiness
from app.core.settings import Settings
from app.database.engine import Database


def wire_components(app: FastAPI, settings: Settings) -> None:
    """Create the database engine (no connection yet) and register its readiness check."""
    database = Database(settings)
    app.state.database = database
    readiness: Readiness = app.state.readiness
    readiness.register_check("database", database.ping)


async def close_components(app: FastAPI) -> None:
    """Release pooled connections; safe to call when nothing was opened."""
    database: Database = app.state.database
    await database.dispose()
