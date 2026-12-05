"""Process-wide Redis client (ADR-0012): server-side sessions and rate-limit counters.

Every key lives under `KEY_PREFIX`; the Redis ACL only allows that prefix.
Creating the client does not connect.
"""

from __future__ import annotations

import asyncio
import logging

from redis.asyncio import Redis

from app.core.settings import Settings

logger = logging.getLogger(__name__)

KEY_PREFIX = "eshop:"
PING_TIMEOUT_SECONDS = 2.0


def redis_key(*parts: str) -> str:
    """Namespaced key, e.g. `redis_key("session", sid)` -> `eshop:session:<sid>`."""
    return KEY_PREFIX + ":".join(parts)


class RedisStore:
    def __init__(self, settings: Settings) -> None:
        password = settings.redis_password.get_secret_value()
        self.client: Redis = Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            db=settings.redis_db,
            username=settings.redis_user,
            password=password or None,
            socket_timeout=settings.redis_timeout_seconds,
            socket_connect_timeout=settings.redis_timeout_seconds,
            health_check_interval=30,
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
