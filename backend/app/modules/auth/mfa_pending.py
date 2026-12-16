"""Pre-authentication state between a correct password and the MFA code (SHOP-047).

A correct password for a staff user with MFA creates NO session. It creates a pending record
`eshop:mfa-pending:<SHA-256 of cookie token>` valid for `PENDING_TTL` (Redis TTL plus an
`expires_at` checked against the injectable clock). The record stores the user, the session
generation and credential version read BEFORE the password was verified (so the sign-in vs
password-change race protection still holds) and the device label. `take` is atomic
(GETDEL): one record completes one sign-in, even with concurrent verify requests.
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.database.redis import RedisStore, redis_key
from app.modules.auth.sessions import MAX_TOKEN_LENGTH, Clock, hash_token, utc_now

PENDING_TTL = timedelta(minutes=5)


@dataclass(frozen=True, slots=True)
class PendingSignIn:
    user_id: int
    generation: int
    device: str
    credential_version: int = 0


class PendingSignInStore:
    def __init__(self, redis: RedisStore, clock: Clock = utc_now) -> None:
        self._redis = redis.client
        self._clock = clock

    @staticmethod
    def _key(token: str) -> str:
        return redis_key("mfa-pending", hash_token(token))

    async def create(self, pending: PendingSignIn) -> str:
        """Store the challenge; returns the cookie token (shown once, never stored)."""
        token = secrets.token_urlsafe(32)
        expires = self._clock() + PENDING_TTL
        record = {
            "user_id": pending.user_id,
            "generation": pending.generation,
            "device": pending.device,
            "credential_version": pending.credential_version,
            "expires_at": expires.isoformat(),
        }
        await self._redis.set(self._key(token), json.dumps(record), ex=int(PENDING_TTL.seconds))
        return token

    async def peek(self, token: str) -> PendingSignIn | None:
        """The live challenge without consuming it (a wrong code must not burn it)."""
        if not token or len(token) > MAX_TOKEN_LENGTH:
            return None
        return self._parse(await self._redis.get(self._key(token)))

    async def take(self, token: str) -> PendingSignIn | None:
        """Atomically consume the challenge (None when unknown, used or expired)."""
        if not token or len(token) > MAX_TOKEN_LENGTH:
            return None
        return self._parse(await self._redis.getdel(self._key(token)))

    async def discard(self, token: str) -> None:
        if token and len(token) <= MAX_TOKEN_LENGTH:
            await self._redis.delete(self._key(token))

    def _parse(self, raw: bytes | str | None) -> PendingSignIn | None:
        if raw is None:
            return None
        try:
            data = json.loads(raw)
            expires = datetime.fromisoformat(data["expires_at"])
            if self._clock() >= expires:
                return None
            return PendingSignIn(
                int(data["user_id"]),
                int(data["generation"]),
                str(data["device"]),
                int(data.get("credential_version", 0)),
            )
        except (ValueError, KeyError, TypeError):
            return None
