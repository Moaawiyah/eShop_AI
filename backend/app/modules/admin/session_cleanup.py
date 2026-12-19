"""Deleting a user's Redis sessions after a committed account or role change (SECURITY 5.2).

The commit already ended those sessions: it advanced the user's credential version, which every
signed-in request compares with the database. Deleting the records is cleanup, so a Redis outage
here must not report a failure, or keep the administrator waiting, for a change that is in force.
"""

from __future__ import annotations

import asyncio

from redis.exceptions import RedisError

from app.core.security_events import security_event
from app.modules.auth.sessions import SessionStore

# Below the frontend proxy timeout (10 s), so a hanging Redis does not turn into a 502.
SESSION_CLEANUP_SECONDS = 3.0


async def delete_ended_sessions(sessions: SessionStore, *, actor_id: int, user_id: int) -> None:
    """Best effort; left-over records are refused and deleted when they are used."""
    try:
        async with asyncio.timeout(SESSION_CLEANUP_SECONDS):  # TimeoutError is an OSError
            await sessions.revoke_user(user_id)
    except (RedisError, OSError):
        security_event("sessions_revoke_deferred", actor_id=actor_id, user_id=user_id)
