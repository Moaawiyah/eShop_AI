"""Shared FastAPI dependencies."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.engine import Database
from app.platform.flags import FeatureFlags


def get_flags(request: Request) -> FeatureFlags:
    """The application's feature flags (created in `create_app`)."""
    flags: FeatureFlags = request.app.state.flags
    return flags


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """One database session per request (ADR-0011); services own transactions."""
    database: Database = request.app.state.database
    async with database.session() as session:
        yield session


FlagsDep = Annotated[FeatureFlags, Depends(get_flags)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
