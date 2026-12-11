"""Helpers for back-office tests: staff accounts made through SQL and signed-in clients."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from sqlalchemy import Engine, text

from app.core.settings import Settings
from tests.integration.auth_support import (
    GOOD_PASSWORD,
    CsrfClient,
    FakeClock,
    register,
    running_app,
    sign_in,
)

ADMIN = "/api/v1/admin"
ROOT_EMAIL = "root@example.com"


def user_id_of(engine: Engine, email: str) -> int:
    with engine.connect() as conn:
        return int(
            conn.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email}).scalar_one()
        )


def grant_sql(engine: Engine, email: str, role: str = "administrator") -> int:
    """Give the user a role directly (bootstrap without the API); returns the user ID."""
    user_id = user_id_of(engine, email)
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO user_roles (user_id, role) VALUES (:u, :r) ON CONFLICT DO NOTHING"),
            {"u": user_id, "r": role},
        )
    return user_id


def count(engine: Engine, sql: str, **params: Any) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(sql), params).scalar_one())


@asynccontextmanager
async def signed_in(
    settings: Settings,
    engine: Engine,
    email: str = ROOT_EMAIL,
    *,
    role: str | None = "administrator",
    clock: FakeClock | None = None,
) -> AsyncIterator[tuple[FastAPI, CsrfClient, int]]:
    """An app and a client signed in as `email`, registered here and given `role` (or none)."""
    async with running_app(settings, clock) as (app, client):
        assert (await register(client, email)).status_code == 202
        user_id = grant_sql(engine, email, role) if role else user_id_of(engine, email)
        assert (await sign_in(client, email, GOOD_PASSWORD)).status_code == 200
        yield app, client, user_id
