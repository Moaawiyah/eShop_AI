"""Process-wide Redis client (ADR-0012): server-side sessions and rate-limit counters.

Every key lives under `KEY_PREFIX`; the Redis ACL only allows that prefix.
Creating the client does not connect.

Every Redis client of the application (API, worker, command line) is this one, so this is the
one place for the failure policy. Each attempt is limited by `redis_timeout_seconds` and there is
ONE retry: a dropped connection or a single lost reply is survived, and a server that hangs fails
a call after two timeouts plus the backoff (4.25 s by default; three timeouts when new connections
are not even accepted). The library default (10 retries) took about 26 s, past the 10 s limit of
the frontend proxy. `health_check_interval` stays off: its PING has retries of its own, which
multiply that bound, and the retry already replaces a dead connection.
"""

from __future__ import annotations

import asyncio
import logging

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import ConstantBackoff

from app.core.settings import Settings
from app.core.telemetry import tracing
from app.database.redis_spans import TracedRedis

logger = logging.getLogger(__name__)

KEY_PREFIX = "eshop:"
PING_TIMEOUT_SECONDS = 0.7  # below the readiness limit (app/core/readiness.py)
RETRIES = 1
RETRY_BACKOFF_SECONDS = 0.25


def redis_key(*parts: str) -> str:
    """Namespaced key, e.g. `redis_key("session", sid)` -> `eshop:session:<sid>`."""
    return KEY_PREFIX + ":".join(parts)


class RedisStore:
    def __init__(self, settings: Settings) -> None:
        password = settings.redis_password.get_secret_value()
        client_type = TracedRedis if tracing.enabled() else Redis
        self.client: Redis = client_type(
            host=settings.redis_host,
            port=settings.redis_port,
            db=settings.redis_db,
            username=settings.redis_user,
            password=password or None,
            socket_timeout=settings.redis_timeout_seconds,
            socket_connect_timeout=settings.redis_timeout_seconds,
            retry=Retry(ConstantBackoff(RETRY_BACKOFF_SECONDS), RETRIES),
        )

    async def ping(self) -> bool:
        """True when PING succeeds within the timeout; never raises."""
        try:
            async with asyncio.timeout(PING_TIMEOUT_SECONDS):
                await self.client.ping()
        except Exception:  # any failure means not ready; details stay out of the log
            logger.warning("Redis readiness check failed")
            return False
        return True

    async def close(self) -> None:
        await self.client.aclose()
