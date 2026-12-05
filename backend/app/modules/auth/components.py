"""Long-lived auth components, created by the composition root (`app.bootstrap`)."""

from __future__ import annotations

from dataclasses import dataclass

from argon2 import PasswordHasher
from fastapi import Request

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.modules.auth.passwords import PasswordService
from app.modules.auth.sessions import Clock, SessionStore, utc_now


@dataclass(frozen=True, slots=True)
class AuthComponents:
    passwords: PasswordService
    sessions: SessionStore


def build_auth_components(
    settings: Settings,
    redis: RedisStore,
    *,
    clock: Clock = utc_now,
    hasher: PasswordHasher | None = None,
) -> AuthComponents:
    """`clock` and `hasher` are injection points for tests."""
    return AuthComponents(
        passwords=PasswordService(hasher), sessions=SessionStore(redis, settings, clock)
    )


def get_auth_components(request: Request) -> AuthComponents:
    components: AuthComponents = request.app.state.auth
    return components
