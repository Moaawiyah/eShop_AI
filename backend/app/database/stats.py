"""Connections of the whole PostgreSQL server, for metrics (SHOP-088)."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# `pg_stat_database` needs no extra right and counts client connections of every database;
# `pg_stat_activity` would also list background processes.
_CONNECTIONS = text(
    "SELECT (SELECT coalesce(sum(numbackends), 0) FROM pg_stat_database)::int,"
    " current_setting('max_connections')::int"
)


async def server_connections(session: AsyncSession) -> tuple[int, int]:
    """`(open, limit)`."""
    used, limit = (await session.execute(_CONNECTIONS)).one()
    return used, limit
