"""Helpers for auth tests: fake clock, cheap hasher and an app client on real stores."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import httpx2 as httpx
from argon2 import PasswordHasher
from fastapi import FastAPI

from app.core.settings import Settings
from app.main import create_app

CHEAP_HASHER = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
GOOD_PASSWORD = "correct horse battery staple"
API = "/api/v1/auth"


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@asynccontextmanager
async def running_app(
    settings: Settings, clock: FakeClock | None = None, *, base_url: str = "http://test"
) -> AsyncIterator[tuple[FastAPI, httpx.AsyncClient]]:
    """An app and a cookie-keeping client; releases the stores afterwards."""
    app = create_app(settings, clock=clock or FakeClock(), password_hasher=CHEAP_HASHER)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url=base_url) as client:
        yield app, client
    await app.state.database.dispose()
    await app.state.redis.close()


async def register(
    client: httpx.AsyncClient,
    email: str = "ada@example.com",
    password: str = GOOD_PASSWORD,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    body = {"email": email, "display_name": "Ada", "password": password}
    return await client.post(f"{API}/register", json=body, headers=headers)


async def sign_in(
    client: httpx.AsyncClient,
    email: str = "ada@example.com",
    password: str = GOOD_PASSWORD,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    return await client.post(
        f"{API}/sign-in", json={"email": email, "password": password}, headers=headers
    )


def replace_cookie(client: httpx.AsyncClient, value: str, name: str = "eshop_session") -> None:
    """Make the session cookie exactly `value` (clearing duplicates the jar may hold)."""
    client.cookies.clear()
    client.cookies.set(name, value)
