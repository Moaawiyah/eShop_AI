"""Server-side sessions in Redis (ADR-0012, ADR-0004, FR-AUTH-003 to 005, 008).

The cookie carries a 256-bit token; Redis stores the record under
`eshop:session:<SHA-256 hex of the token>`, so a Redis dump never holds a
usable token. The Redis TTL is the smaller of the idle timeout and the time
left until the absolute expiry, but both limits are ALSO checked in code
against an injectable clock (tests control time; a missed expiry never
grants access). To limit writes, `last_seen_at` and the TTL are refreshed at
most once per `TOUCH_INTERVAL`; idle expiry is therefore measured from the
last refresh, matching the TTL exactly (at most one interval earlier than
the true last use). Each signed-in user has a set
`eshop:user-sessions:<user id>` for revocation and a generation counter
`eshop:user-gen:<user id>` (missing = 0, deliberately WITHOUT a TTL so it stays
monotonic; a Redis restart drops every session anyway): a session stores the
generation read before the password was verified, `revoke_user` increments it,
and a session whose generation differs in either direction is invalid. This closes the race where a
sign-in with the OLD password completes after a concurrent password change.

The generation is maintained in Redis, so it cannot be the only guard: a password change that
committed while Redis was unavailable would leave sessions alive until the asynchronous revoke
job runs. Every session therefore also stores the user's `credential_version` (a database
column incremented in the same transaction as the password change). The request dependency
compares it with the database on every authenticated request (`app.modules.auth.dependencies`),
which makes a password change effective synchronously and independently of Redis.

A user holds at most `SESSION_MAX_PER_USER` sessions; signing in beyond that ends the oldest
(`app.modules.auth.session_cap`).
"""

from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from redis.exceptions import WatchError

from app.core.security_events import security_event
from app.core.settings_auth import AuthSettings
from app.database.redis import RedisStore, redis_key
from app.modules.auth.session_cap import CappedWrite, store_capped

Clock = Callable[[], datetime]
TOUCH_INTERVAL = timedelta(seconds=60)
CUSTOMER_ROLE = "customer"
STAFF_ROLE = "staff"  # a user holding any back-office role: stricter timeouts, no shopping
MAX_TOKEN_LENGTH = 128
UNKNOWN_DEVICE = "Unknown device"


def new_public_id() -> str:
    return secrets.token_urlsafe(16)


def legacy_public_id(id_hash: str) -> str:
    """A stable ID for sessions stored before SHOP-048 (at most one session lifetime)."""
    return hashlib.sha256(f"public-id:{id_hash}".encode()).hexdigest()[:22]


def utc_now() -> datetime:
    return datetime.now(UTC)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class SessionRecord:
    """A loaded session. `id_hash` identifies it (never the cookie token).

    Guest sessions have `user_id=None`; SHOP-036 keys the guest cart on `id_hash`.
    """

    id_hash: str
    user_id: int | None
    role: str | None
    csrf_token: str
    created_at: datetime
    last_seen_at: datetime
    absolute_expires_at: datetime
    generation: int = 0
    # Opaque ID shown to the owner for session management (SHOP-048). Random and stored in
    # the record: it is NOT the cookie token and NOT derived from the Redis key.
    public_id: str = ""
    device: str = UNKNOWN_DEVICE  # coarse label (browser and OS family), never an IP address
    # Last password or MFA-code check (SHOP-047): sensitive changes need it to be recent.
    reauthenticated_at: datetime | None = None
    # `users.credential_version` when the password was verified (SHOP-057 closeout).
    credential_version: int = 0

    @property
    def is_authenticated(self) -> bool:
        return self.user_id is not None

    @property
    def is_staff(self) -> bool:
        return self.role == STAFF_ROLE

    def dumps(self) -> str:
        return json.dumps(
            {
                "user_id": self.user_id,
                "role": self.role,
                "csrf_token": self.csrf_token,
                "created_at": self.created_at.isoformat(),
                "last_seen_at": self.last_seen_at.isoformat(),
                "absolute_expires_at": self.absolute_expires_at.isoformat(),
                "generation": self.generation,
                "public_id": self.public_id,
                "device": self.device,
                "credential_version": self.credential_version,
                "reauthenticated_at": (
                    self.reauthenticated_at.isoformat() if self.reauthenticated_at else None
                ),
            }
        )

    @classmethod
    def loads(cls, id_hash: str, raw: bytes | str) -> SessionRecord:
        data: dict[str, Any] = json.loads(raw)
        return cls(
            id_hash=id_hash,
            user_id=data["user_id"],
            role=data["role"],
            csrf_token=str(data["csrf_token"]),
            created_at=datetime.fromisoformat(data["created_at"]),
            last_seen_at=datetime.fromisoformat(data["last_seen_at"]),
            absolute_expires_at=datetime.fromisoformat(data["absolute_expires_at"]),
            generation=int(data.get("generation", 0)),
            public_id=str(data.get("public_id") or legacy_public_id(id_hash)),
            device=str(data.get("device") or UNKNOWN_DEVICE),
            credential_version=int(data.get("credential_version", 0)),
            reauthenticated_at=(
                datetime.fromisoformat(data["reauthenticated_at"])
                if data.get("reauthenticated_at")
                else None
            ),
        )


@dataclass(frozen=True, slots=True)
class IssuedSession:
    """A new session: the cookie `token` is shown once and never stored."""

    token: str
    record: SessionRecord


class SessionStore:
    def __init__(self, redis: RedisStore, settings: AuthSettings, clock: Clock = utc_now) -> None:
        self._redis = redis.client
        self._idle = timedelta(seconds=settings.session_idle_seconds)
        self._absolute = timedelta(seconds=settings.session_absolute_seconds)
        self._staff_idle = timedelta(seconds=settings.admin_session_idle_seconds)
        self._staff_absolute = timedelta(seconds=settings.admin_session_absolute_seconds)
        self._max_per_user = settings.session_max_per_user
        self._clock = clock

    def _idle_for(self, role: str | None) -> timedelta:
        return self._staff_idle if role == STAFF_ROLE else self._idle

    def _absolute_for(self, role: str | None) -> timedelta:
        return self._staff_absolute if role == STAFF_ROLE else self._absolute

    @staticmethod
    def _key(id_hash: str) -> str:
        return redis_key("session", id_hash)

    @staticmethod
    def _user_key(user_id: int) -> str:
        return redis_key("user-sessions", str(user_id))

    def _ttl_seconds(self, record: SessionRecord, now: datetime) -> int:
        remaining = min(self._idle_for(record.role), record.absolute_expires_at - now)
        return max(1, int(remaining.total_seconds()))

    @staticmethod
    def _generation_key(user_id: int) -> str:
        return redis_key("user-gen", str(user_id))

    async def current_generation(self, user_id: int) -> int:
        raw = await self._redis.get(self._generation_key(user_id))
        return int(raw) if raw is not None else 0

    async def create(
        self,
        *,
        user_id: int | None = None,
        role: str | None = None,
        generation: int | None = None,
        credential_version: int = 0,
        device: str = UNKNOWN_DEVICE,
        replaces: str | None = None,
    ) -> IssuedSession:
        """Create a guest (no user), customer or staff (`role=STAFF_ROLE`) session.

        The session gets a fresh token and CSRF token.

        Sign-in passes the `generation` it read BEFORE verifying the password; when None
        the current generation is read here (password change, tests). Likewise it passes the
        `credential_version` of the user row it verified the password against.
        `replaces` is the caller's current session, which the new one rotates out.
        """
        if user_id is not None and generation is None:
            generation = await self.current_generation(user_id)
        now = self._clock()
        token = secrets.token_urlsafe(32)
        record = SessionRecord(
            id_hash=hash_token(token),
            user_id=user_id,
            role=role,
            csrf_token=secrets.token_urlsafe(32),
            created_at=now,
            last_seen_at=now,
            absolute_expires_at=now + self._absolute_for(role),
            generation=generation or 0,
            credential_version=credential_version,
            public_id=new_public_id(),
            device=device,
            reauthenticated_at=now if user_id is not None else None,  # sign-in checked a password
        )
        await self._save(record, now, replaces)
        return IssuedSession(token=token, record=record)

    async def _save(self, record: SessionRecord, now: datetime, replaces: str | None) -> None:
        ttl = self._ttl_seconds(record, now)
        if record.user_id is None:  # guests have no index
            await self._redis.set(self._key(record.id_hash), record.dumps(), ex=ttl)
            return
        write = CappedWrite(
            index_key=self._user_key(record.user_id),
            generation_key=self._generation_key(record.user_id),
            # The customer limit is the longest: it bounds the set for every session kind.
            index_ttl_seconds=int(self._absolute.total_seconds()),
            id_hash=record.id_hash,
            value=record.dumps(),
            ttl_seconds=ttl,
            generation=record.generation,
            cap=self._max_per_user,
            replaces=replaces,
        )
        ended = await store_capped(
            self._redis, write, session_key=self._key, created_if_live=self._created_if_live
        )
        if ended:
            security_event("sessions_capped", user_id=record.user_id, count=ended)

    def _created_if_live(
        self, id_hash: str, raw: bytes | str | None, generation: int
    ) -> datetime | None:
        if raw is None:
            return None
        try:
            record = SessionRecord.loads(id_hash, raw)
        except (ValueError, KeyError, TypeError):
            return None
        live = record.generation == generation and not self._expired(record, self._clock())
        return record.created_at if live else None

    def _expired(self, record: SessionRecord, now: datetime) -> bool:
        idle = now - record.last_seen_at >= self._idle_for(record.role)
        return idle or now >= record.absolute_expires_at

    async def load(self, token: str) -> SessionRecord | None:
        """The live session for a cookie token, refreshed on use; None if unknown or expired."""
        if not token or len(token) > MAX_TOKEN_LENGTH:
            return None
        record = await self.peek(hash_token(token))
        if record is None:
            return None
        now = self._clock()
        if now - record.last_seen_at >= TOUCH_INTERVAL:
            record = replace(record, last_seen_at=now)
            # XX: never resurrect a record that was revoked in the meantime.
            await self._redis.set(
                self._key(record.id_hash),
                record.dumps(),
                ex=self._ttl_seconds(record, now),
                xx=True,
            )
        return record

    def now(self) -> datetime:
        return self._clock()

    async def mark_reauthenticated(self, record: SessionRecord) -> SessionRecord:
        """Stamp a password or code check on the session (never resurrects a revoked one)."""
        now = self._clock()
        record = replace(record, reauthenticated_at=now)
        await self._redis.set(
            self._key(record.id_hash), record.dumps(), ex=self._ttl_seconds(record, now), xx=True
        )
        return record

    async def peek(self, id_hash: str) -> SessionRecord | None:
        """The valid session stored under `id_hash`, WITHOUT refreshing it.

        Corrupt, revoked-generation and expired records are deleted and reported as None.
        """
        return await self._validate(id_hash, await self._redis.get(self._key(id_hash)))

    async def _validate(self, id_hash: str, raw: bytes | str | None) -> SessionRecord | None:
        if raw is None:
            return None
        try:
            record = SessionRecord.loads(id_hash, raw)
        except (ValueError, KeyError, TypeError):
            await self.delete_hash(id_hash)
            return None
        if record.user_id is not None and record.generation != await self.current_generation(
            record.user_id
        ):
            await self.delete_hash(id_hash)  # issued before a revoke-all
            return None
        if self._expired(record, self._clock()):
            await self.delete_hash(id_hash)
            return None
        return record

    async def member_hashes(self, user_id: int) -> list[str]:
        """Key hashes in the user's session set (may include stale ones; see `peek`)."""
        members = await self._redis.smembers(self._user_key(user_id))
        return sorted(m.decode() if isinstance(m, bytes) else m for m in members)

    async def forget_member(self, user_id: int, id_hash: str) -> None:
        await self._redis.srem(self._user_key(user_id), id_hash)

    async def delete_hash(self, id_hash: str) -> None:
        """Delete one session and drop it from its user's set."""
        raw = await self._redis.get(self._key(id_hash))
        user_id: int | None = None
        if raw is not None:
            try:
                user_id = SessionRecord.loads(id_hash, raw).user_id
            except (ValueError, KeyError, TypeError):
                user_id = None
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.delete(self._key(id_hash))
            if user_id is not None:
                pipe.srem(self._user_key(user_id), id_hash)
            await pipe.execute()

    async def revoke_user(self, user_id: int) -> int:
        """Delete every session of a user (password change, FR-AUTH-008); returns the count.

        The generation is incremented first (after the caller committed the new password),
        so sessions created concurrently with an
        older generation are rejected on load even if they miss the indexed deletion.
        """
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(self._generation_key(user_id))  # no TTL: must never reset downwards
            await pipe.execute()
        return await self._delete_indexed(user_id)

    async def revoke_user_after(self, user_id: int, generation: int) -> int | None:
        """Revoke only if no revocation newer than `generation` happened yet (idempotent).

        The durable revocation job carries the generation seen when the password changed. The
        increment and the check run in one WATCH transaction, so a repeated or concurrent
        execution finds the generation already advanced and does nothing: it must not end the
        session the user opened with the new password. Returns the number of sessions deleted,
        or None when a revocation had already happened (older sessions are rejected on load by
        their generation; the Redis TTL and the index cleanup remove them).
        """
        key = self._generation_key(user_id)
        while True:
            async with self._redis.pipeline(transaction=True) as pipe:
                await pipe.watch(key)
                raw = await pipe.get(key)
                if (int(raw) if raw is not None else 0) > generation:
                    return None
                pipe.multi()  # type: ignore[no-untyped-call]
                pipe.incr(key)
                try:
                    await pipe.execute()
                except WatchError:
                    continue  # the generation moved meanwhile: look again
            return await self._delete_indexed(user_id)

    async def _delete_indexed(self, user_id: int) -> int:
        members = await self._redis.smembers(self._user_key(user_id))
        keys = [self._key(m.decode() if isinstance(m, bytes) else m) for m in members]
        async with self._redis.pipeline(transaction=True) as pipe:
            if keys:
                pipe.delete(*keys)
            pipe.delete(self._user_key(user_id))
            await pipe.execute()
        return len(keys)
