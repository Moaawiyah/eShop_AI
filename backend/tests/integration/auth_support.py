"""Helpers for auth tests: fake clock, cheap hasher and an app client on real stores."""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2 as httpx
from argon2 import PasswordHasher
from fastapi import FastAPI

from app.core.http import UNSAFE_METHODS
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


def random_ip() -> str:
    """A unique documentation-range-free address so rate-limit counters never collide."""
    return f"10.{secrets.randbelow(256)}.{secrets.randbelow(256)}.{secrets.randbelow(254) + 1}"


class CsrfClient(httpx.AsyncClient):
    """Test client that behaves like the real frontend client: before each unsafe request
    it fetches the session's CSRF token (creating a guest session if needed) and sends it.
    Set `auto_csrf = False` or pass an `X-CSRF-Token` header to control it explicitly."""

    auto_csrf = True

    async def request(self, method: str, url: Any, **kwargs: Any) -> httpx.Response:
        headers = {k.lower(): v for k, v in (kwargs.get("headers") or {}).items()}
        if self.auto_csrf and method.upper() in UNSAFE_METHODS and "x-csrf-token" not in headers:
            token = (await super().request("GET", f"{API}/csrf")).json()["csrf_token"]
            kwargs["headers"] = {**(kwargs.get("headers") or {}), "X-CSRF-Token": token}
        return await super().request(method, url, **kwargs)


@asynccontextmanager
async def running_app(
    settings: Settings,
    clock: FakeClock | None = None,
    *,
    base_url: str = "http://test",
    client_ip: str | None = None,
) -> AsyncIterator[tuple[FastAPI, CsrfClient]]:
    """An app and a cookie-keeping client; releases the stores afterwards."""
    app = create_app(settings, clock=clock or FakeClock(), password_hasher=CHEAP_HASHER)
    transport = httpx.ASGITransport(app=app, client=(client_ip or random_ip(), 4321))
    async with CsrfClient(transport=transport, base_url=base_url) as client:
        yield app, client
    await app.state.security_audit.flush()  # no lifespan here, so no writer task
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
