"""Request-scoped session dependency (ADR-0011).

Lives in the database layer so module routers can use it without importing
`app.api` (ARCHITECTURE 3.2). Services own transactions; read-only use cases
never commit, and the session is closed when the request ends.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.engine import Database


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    database: Database = request.app.state.database
    async with database.session() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]
