"""Session cookie attributes (ADR-0004, SECURITY section 6)."""

from __future__ import annotations

from fastapi import Response

from app.core.settings_auth import AuthSettings


def set_session_cookie(response: Response, settings: AuthSettings, token: str) -> None:
    """HttpOnly, SameSite from settings, Path=/, no Domain (required by `__Host-`)."""
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.session_absolute_seconds,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite=settings.session_cookie_samesite,
    )


def clear_session_cookie(response: Response, settings: AuthSettings) -> None:
    response.delete_cookie(
        settings.session_cookie_name,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite=settings.session_cookie_samesite,
    )
