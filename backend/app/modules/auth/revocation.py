"""Durable session revocation after a password reset (SHOP-057, ADR-0012, ADR-0016).

The reset enqueues this job in the same transaction as the new password hash. If the
post-commit revocation in the request fails (Redis outage), the job runner retries with its
bounded backoff until the sessions of the user are gone, so no session that was created with
the old password during the reset window stays in Redis. It cleans storage only: those sessions
are already rejected by the credential version check. Idempotent: revoking twice is harmless.
"""

from __future__ import annotations

from app.modules.auth.sessions import SessionStore
from app.platform.jobs import JobContext, JobHandler, JobResult

JOB_REVOKE_USER_SESSIONS = "auth.revoke_user_sessions"


def revoke_user_sessions_handler(sessions: SessionStore) -> JobHandler:
    async def handle(context: JobContext) -> JobResult:
        user_id = int(context.payload["user_id"])
        return JobResult(summary={"sessions_revoked": await sessions.revoke_user(user_id)})

    return handle
