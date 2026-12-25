"""Helpers for the security-event audit tests (FR-PLAT-011, NFR-SEC-019)."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.platform.audit import SECURITY_ACTIONS


def security_rows(engine: Engine, action: str | None = None) -> list[dict[str, Any]]:
    """Audit entries, oldest first, optionally of one action."""
    sql = "SELECT * FROM audit_events"
    if action is not None:
        sql += " WHERE action = :action"
    with engine.connect() as conn:
        rows = conn.execute(text(sql + " ORDER BY id"), {"action": action}).mappings().all()
    return [dict(row) for row in rows]


async def flush_audit(app: FastAPI) -> None:
    """Write what the requests queued, as the writer task would."""
    await app.state.security_audit.flush()


def write_rows(engine: Engine) -> list[dict[str, Any]]:
    """Entries of back-office writes: what a refused write must not leave behind."""
    return [row for row in security_rows(engine) if row["action"] not in SECURITY_ACTIONS]


async def clear_audit_budgets(settings: Settings, pattern: str = "eshop:rl:*") -> None:
    """Rate limits live in Redis for up to an hour; each test starts with empty ones."""
    redis = RedisStore(settings)
    keys = [key async for key in redis.client.scan_iter(match=pattern)]
    if keys:
        await redis.client.delete(*keys)
    await redis.close()
