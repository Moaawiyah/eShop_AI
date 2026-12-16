"""Conversation state (ADR-0022 decision 1): redacted text in Redis, bound to the session.

Key: `eshop:ai:conv:<sha256(session_hash:conversation_id)>`. The conversation ID alone never
locates a record, so an ID presented by another session finds nothing, exactly like an unknown
one (no existence oracle). Idle and absolute expiry are enforced from stored timestamps with
the injected clock; the Redis TTL is only garbage collection. Nothing is written to PostgreSQL.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.database.redis import RedisStore, redis_key
from app.modules.ai.intent import AttributeConstraint, IntentKind, Slug
from app.modules.auth.sessions import utc_now

Clock = Callable[[], datetime]
MAX_STORED_TEXT = 2000
MAX_SHOWN = 6


class StateModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ShownRef(StateModel):
    """A product shown earlier (catalog data, no personal data): follow-ups refer to it."""

    product_id: int
    slug: Slug
    name: str = Field(max_length=160)
    price_cents: int


class StoredIntent(StateModel):
    kind: IntentKind
    category: Slug | None = None
    budget_cents: int | None = None
    brands: list[Slug] = Field(default_factory=list, max_length=3)
    attributes: list[AttributeConstraint] = Field(default_factory=list, max_length=3)


class Exchange(StateModel):
    user: str = Field(max_length=MAX_STORED_TEXT)
    assistant: str = Field(max_length=MAX_STORED_TEXT)


class Conversation(StateModel):
    created_at: float
    touched_at: float
    exchanges: list[Exchange] = Field(default_factory=list)
    last_intent: StoredIntent | None = None
    shown: list[ShownRef] = Field(default_factory=list, max_length=MAX_SHOWN)

    def remember(self, exchange: Exchange, keep: int) -> None:
        self.exchanges = [*self.exchanges, exchange][-keep:]


@dataclass(frozen=True, slots=True)
class ConversationLimits:
    idle_ttl_seconds: int
    max_age_seconds: int


def _digest(*parts: str) -> str:
    return hashlib.sha256(":".join(parts).encode()).hexdigest()[:40]


class ConversationStore:
    def __init__(
        self, redis: RedisStore, limits: ConversationLimits, clock: Clock = utc_now
    ) -> None:
        self._redis = redis.client
        self._limits = limits
        self._clock = clock

    def _now(self) -> float:
        return self._clock().timestamp()

    @staticmethod
    def _key(session_id: str, conversation_id: str) -> str:
        return redis_key("ai", "conv", _digest(session_id, conversation_id))

    @staticmethod
    def _index(session_id: str) -> str:
        return redis_key("ai", "sess", _digest(session_id))

    def new_id(self) -> str:
        return secrets.token_urlsafe(16)  # 128 random bits

    def start(self) -> Conversation:
        now = self._now()
        return Conversation(created_at=now, touched_at=now)

    async def load(self, session_id: str, conversation_id: str) -> Conversation | None:
        """The conversation, or None when unknown, expired or bound to another session."""
        key = self._key(session_id, conversation_id)
        raw = await self._redis.get(key)
        if raw is None:
            return None
        try:
            conversation = Conversation.model_validate(json.loads(raw))
        except (ValueError, ValidationError):
            await self._redis.delete(key)
            return None
        now = self._now()
        if (
            now - conversation.touched_at > self._limits.idle_ttl_seconds
            or now - conversation.created_at > self._limits.max_age_seconds
        ):
            await self._redis.delete(key)
            return None
        return conversation

    async def save(self, session_id: str, conversation_id: str, conversation: Conversation) -> None:
        now = self._now()
        conversation.touched_at = now
        remaining = int(conversation.created_at + self._limits.max_age_seconds - now)
        ttl = max(1, min(self._limits.idle_ttl_seconds, remaining))
        key, index = self._key(session_id, conversation_id), self._index(session_id)
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.set(key, conversation.model_dump_json(), ex=ttl)
            pipe.sadd(index, key)
            pipe.expire(index, self._limits.max_age_seconds)
            await pipe.execute()

    async def delete(self, session_id: str, conversation_id: str) -> bool:
        """Forget one conversation; True when it existed for this session."""
        key = self._key(session_id, conversation_id)
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.delete(key)
            pipe.srem(self._index(session_id), key)
            deleted, _ = await pipe.execute()
        return bool(deleted)

    async def delete_all(self, session_id: str) -> int:
        """Forget every conversation of a session (sign-out, session end)."""
        index = self._index(session_id)
        keys = [
            k.decode() if isinstance(k, bytes) else k for k in await self._redis.smembers(index)
        ]
        async with self._redis.pipeline(transaction=True) as pipe:
            for key in keys:
                pipe.delete(key)
            pipe.delete(index)
            await pipe.execute()
        return len(keys)
