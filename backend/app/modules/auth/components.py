"""Long-lived auth components, created by the composition root (`app.bootstrap`)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from argon2 import PasswordHasher
from fastapi import Request

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.modules.auth.hooks import SessionEndHook, SignInHook
from app.modules.auth.mfa_crypto import SecretBox
from app.modules.auth.mfa_pending import PendingSignInStore
from app.modules.auth.passwords import PasswordService
from app.modules.auth.sessions import Clock, SessionStore, utc_now


@dataclass(frozen=True, slots=True)
class AuthComponents:
    passwords: PasswordService
    sessions: SessionStore
    pending: PendingSignInStore
    secret_box: SecretBox
    sign_in_hooks: Sequence[SignInHook] = ()
    session_end_hooks: Sequence[SessionEndHook] = ()


def build_auth_components(
    settings: Settings,
    redis: RedisStore,
    *,
    clock: Clock = utc_now,
    hasher: PasswordHasher | None = None,
    sign_in_hooks: Sequence[SignInHook] = (),
    session_end_hooks: Sequence[SessionEndHook] = (),
) -> AuthComponents:
    """`clock` and `hasher` are injection points for tests; `sign_in_hooks` are registered
    by the composition root (the auth module itself imports no other feature module)."""
    return AuthComponents(
        passwords=PasswordService(hasher),
        sessions=SessionStore(redis, settings, clock),
        pending=PendingSignInStore(redis, clock),
        secret_box=SecretBox(settings.mfa_keys),
        sign_in_hooks=sign_in_hooks,
        session_end_hooks=session_end_hooks,
    )


def get_auth_components(request: Request) -> AuthComponents:
    components: AuthComponents = request.app.state.auth
    return components
