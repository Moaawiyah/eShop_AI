"""Helpers for MFA tests (SHOP-047): keys generated at runtime, enrollment and TOTP codes."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2 as httpx
from cryptography.fernet import Fernet
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.modules.auth import totp
from tests.integration.admin_support import ROOT_EMAIL, signed_in
from tests.integration.auth_support import (
    API,
    GOOD_PASSWORD,
    CsrfClient,
    FakeClock,
    random_ip,
    sign_in,
)

MFA = f"{API}/mfa"
REAUTH = f"{API}/reauthenticate"


def with_mfa_key(settings: Settings, **extra: object) -> Settings:
    """Settings with a freshly generated encryption key (never a committed literal)."""
    return settings.model_copy(
        update={"mfa_encryption_key": SecretStr(Fernet.generate_key().decode()), **extra}
    )


def code_for(secret: str, clock: FakeClock, offset: int = 0) -> str:
    return totp.code_at(secret, totp.step_at(clock.now.timestamp()) + offset)


async def enroll(client: CsrfClient, clock: FakeClock) -> tuple[str, list[str]]:
    """Enroll and confirm MFA; returns the secret and the recovery codes."""
    started = await client.post(f"{MFA}/enroll", json={"password": GOOD_PASSWORD})
    assert started.status_code == 200, started.text
    secret = started.json()["secret"]
    confirmed = await client.post(f"{MFA}/confirm", json={"code": code_for(secret, clock)})
    assert confirmed.status_code == 200, confirmed.text
    return secret, confirmed.json()["recovery_codes"]


@asynccontextmanager
async def staff_with_mfa(
    settings: Settings, engine: Engine, clock: FakeClock, *, enrolled: bool = True
) -> AsyncIterator[tuple[FastAPI, CsrfClient, int, str, list[str]]]:
    """A signed-in administrator; with MFA enrolled unless `enrolled` is false."""
    async with signed_in(with_mfa_key(settings), engine, clock=clock) as (app, client, user_id):
        secret, codes = await enroll(client, clock) if enrolled else ("", [])
        yield app, client, user_id, secret, codes


@asynccontextmanager
async def fresh_client(app: FastAPI, agent: str = "pytest") -> AsyncIterator[CsrfClient]:
    transport = httpx.ASGITransport(app=app, client=(random_ip(), 4321))
    async with CsrfClient(
        transport=transport, base_url="http://test", headers={"User-Agent": agent}
    ) as client:
        yield client


async def start_sign_in(client: CsrfClient, email: str = ROOT_EMAIL) -> httpx.Response:
    return await sign_in(client, email, GOOD_PASSWORD)


async def clear_redis(settings: Settings) -> None:
    """Emptied tables restart user IDs at 1: drop state earlier tests left under those IDs."""
    redis = RedisStore(settings)
    patterns = ("session:*", "user-sessions:*", "mfa-pending:*", "rl:*")
    for pattern in patterns:
        keys = [key async for key in redis.client.scan_iter(match=f"eshop:{pattern}")]
        if keys:
            await redis.client.delete(*keys)
    await redis.close()
