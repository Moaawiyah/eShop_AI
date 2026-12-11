"""Listing and revoking a user's own sessions (SHOP-048, FR-AUTH-004).

Everything is scoped to the user's own `eshop:user-sessions:<id>` set, so a public ID
that belongs to another user can never match: the caller learns nothing (404).
"""

from __future__ import annotations

from app.modules.auth.sessions import SessionRecord, SessionStore


async def list_sessions(store: SessionStore, user_id: int) -> list[SessionRecord]:
    """The user's live sessions, oldest first; stale members of the set are pruned."""
    live: list[SessionRecord] = []
    for id_hash in await store.member_hashes(user_id):
        record = await store.peek(id_hash)
        if record is None or record.user_id != user_id:
            await store.forget_member(user_id, id_hash)
        else:
            live.append(record)
    return sorted(live, key=lambda r: (r.created_at, r.public_id))


async def revoke_one(store: SessionStore, user_id: int, public_id: str) -> SessionRecord | None:
    """Revoke the user's session with this public ID; None when there is no such session."""
    for record in await list_sessions(store, user_id):
        if record.public_id == public_id:
            await store.delete_hash(record.id_hash)
            return record
    return None


async def revoke_others(store: SessionStore, user_id: int, keep: SessionRecord) -> int:
    """Revoke every session of the user except `keep`; returns how many were revoked."""
    revoked = 0
    for record in await list_sessions(store, user_id):
        if record.id_hash != keep.id_hash:
            await store.delete_hash(record.id_hash)
            revoked += 1
    return revoked
