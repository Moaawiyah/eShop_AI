"""Durable session revocation after a password reset (SHOP-057, ADR-0012, ADR-0016).

The reset enqueues this job in the same transaction as the new password hash, with the session
generation seen after its first revocation (`after_generation`). If the post-commit revocation in
the request fails (Redis outage), the job runner retries with its bounded backoff until the
sessions of the user are gone from Redis (they are already rejected by the credential version
check; this is storage cleanup). Idempotent (SHOP-052): the job revokes only while the generation has
not advanced past `after_generation`, so a retry, a re-execution after a crash or a second
worker never ends the session the user opened with the new password. A payload without
`after_generation` (queued before this guard existed) revokes unconditionally.
"""

from __future__ import annotations

from app.modules.auth.sessions import SessionStore
from app.platform.jobs import JobContext, JobHandler, JobResult

JOB_REVOKE_USER_SESSIONS = "auth.revoke_user_sessions"


def revoke_user_sessions_handler(sessions: SessionStore) -> JobHandler:
    async def handle(context: JobContext) -> JobResult:
        user_id = int(context.payload["user_id"])
        after = context.payload.get("after_generation")
        if isinstance(after, int) and not isinstance(after, bool):
            revoked = await sessions.revoke_user_after(user_id, after)
            if revoked is None:
                return JobResult(summary={"sessions_revoked": 0, "already_revoked": 1})
            return JobResult(summary={"sessions_revoked": revoked})
        return JobResult(summary={"sessions_revoked": await sessions.revoke_user(user_id)})

    return handle
