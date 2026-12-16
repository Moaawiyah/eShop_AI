"""Helpers for notification and password reset tests (SHOP-057)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.settings import Settings
from app.integrations.mail.memory import MemoryEmailSender
from app.platform.jobs import JobContext
from app.platform.notifications import FernetSealer, send_notification_handler
from tests.integration.auth_support import API

REQUEST = f"{API}/password-reset/request"
CONFIRM = f"{API}/password-reset/confirm"
NEW_PASSWORD = "a brand new passphrase 42"
TOKEN_IN_BODY = re.compile(r"#token=([A-Za-z0-9_-]+)")


def reset_settings(settings: Settings, **extra: object) -> Settings:
    """Notifications on, a generated sealing key, a local catcher host and no response floor."""
    return settings.model_copy(
        update={
            "feature_notifications": True,
            "notification_encryption_key": SecretStr(Fernet.generate_key().decode()),
            "mail_catcher_host": "localhost",
            "password_reset_min_response_ms": 0,
            # Redis counters outlive tests: ordinary tests get generous limits.
            "rate_limit_password_reset_account_per_hour": 100_000,
            "rate_limit_password_reset_ip_per_hour": 100_000,
            **extra,
        }
    )


async def deliver_pending(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    sender: MemoryEmailSender,
    now: datetime,
) -> int:
    """Run the `send_notification` handler for every pending email, like the worker would."""
    handler = send_notification_handler(
        sessions,
        sender,
        FernetSealer(settings.notification_keys),
        max_age=timedelta(seconds=settings.notification_max_age_seconds),
        clock=lambda: now,
    )
    async with sessions() as session:
        ids = (
            await session.scalars(
                text("SELECT id FROM notifications WHERE status = 'pending' ORDER BY id")
            )
        ).all()
    for notification_id in ids:
        await handler(
            JobContext(1, "send_notification", {"notification_id": notification_id}, 1, "c")
        )
    return len(ids)


def token_from(sender: MemoryEmailSender) -> str:
    match = TOKEN_IN_BODY.search(sender.sent[-1].body)
    assert match is not None
    return match.group(1)


def table_text(engine: Engine, table: str) -> str:
    """Every row of `table` as one string, to prove a secret is stored nowhere in it."""
    with engine.connect() as conn:
        rows = conn.execute(text(f"SELECT t::text FROM {table} t")).scalars().all()  # noqa: S608
    return "\n".join(rows)
