"""Conversation state (ADR-0022 decision 1): redacted text in Redis, bound to the session.

Key: `eshop:ai:conv:<HMAC-SHA256(session_hash, conversation_id)>` under `AI_KEY_SALT`. The
conversation ID alone never locates a record, so an ID presented by another session finds
nothing, exactly like an unknown one (no existence oracle). Idle and absolute expiry are
enforced from stored timestamps with the injected clock; the Redis TTL is only garbage
collection. Nothing is written to PostgreSQL.

Concurrent writes (SHOP-082): a turn does not overwrite the record it loaded. `commit` re-reads
the stored record under `WATCH`, applies the turn's exchange (and what follow-ups refer to) to
it and writes with `MULTI`/`EXEC` and a bumped `version`; if another turn wrote in between,
Redis aborts the transaction and the merge is retried on the new state (bounded). Two parallel
messages in one conversation therefore both keep their exchange (in completion order, within the
history bound); only after the retries are spent does the caller get `ConversationBusyError`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from redis.exceptions import WatchError

from app.database.redis import RedisStore, redis_key
from app.modules.ai.errors import ConversationBusyError
from app.modules.ai.intent import AttributeConstraint, IntentKind, Slug
from app.modules.ai.keys import KeyHasher
from app.modules.auth.sessions import utc_now

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]
MAX_STORED_TEXT = 2000
MAX_SHOWN = 6
# Each failed round means another writer's EXEC succeeded, so up to this many parallel turns in
# one conversation always all succeed; a few more may still (the retries are jittered).
COMMIT_ATTEMPTS = 8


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
    min_budget_cents: int | None = None
    brands: list[Slug] = Field(default_factory=list, max_length=5)
    exclude_brands: list[Slug] = Field(default_factory=list, max_length=40)
    # asked about last turn ("Should I leave out X?"); absent in records stored before
    asked_brands: list[Slug] = Field(default_factory=list, max_length=5)
    # asked last turn: "is this the most or the least you want to spend?"
    # a price question is open: its amount, or 0. Left out of the record otherwise, so that
    # code from before this field still reads every conversation without an open question
    asked_price_cents: int | None = Field(default=None, exclude_if=lambda v: v is None)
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
    version: int = 0  # bumped by every write; 0 = never stored (or stored before versions)
    # Set by `load`, never stored: True when this object came from the store, so a record written
    # before versions existed (version 0) still counts as "existed" and is not resurrected.
    loaded: bool = Field(default=False, exclude=True)

    def remember(self, exchange: Exchange, keep: int) -> None:
        self.exchanges = [*self.exchanges, exchange][-keep:]


@dataclass(frozen=True, slots=True)
class TurnDelta:
    """What one finished turn adds to a conversation (applied to the latest stored state)."""

    exchange: Exchange
    keep: int  # history bound
    shown: list[ShownRef] | None = None  # None: keep what is stored
    last_intent: StoredIntent | None = None

    def apply(self, conversation: Conversation) -> None:
        conversation.remember(self.exchange, self.keep)
        if self.shown is not None:
            conversation.shown = list(self.shown)
        if self.last_intent is not None:
            conversation.last_intent = self.last_intent


@dataclass(frozen=True, slots=True)
class ConversationLimits:
    idle_ttl_seconds: int
    max_age_seconds: int


class ConversationStore:
    def __init__(
        self,
        redis: RedisStore,
        limits: ConversationLimits,
        hasher: KeyHasher,
        clock: Clock = utc_now,
    ) -> None:
        self._redis = redis.client
        self._limits = limits
        self._hasher = hasher
        self._clock = clock

    def _now(self) -> float:
        return self._clock().timestamp()

    def _key(self, session_id: str, conversation_id: str) -> str:
        digest = self._hasher.digest("conv", session_id, conversation_id, length=40)
        return redis_key("ai", "conv", digest)

    def _index(self, session_id: str) -> str:
        return redis_key("ai", "sess", self._hasher.digest("conv-index", session_id, length=40))

    def new_id(self) -> str:
        return secrets.token_urlsafe(16)  # 128 random bits

    def start(self) -> Conversation:
        now = self._now()
        return Conversation(created_at=now, touched_at=now)

    def _parse(self, raw: bytes | str | None) -> Conversation | None:
        """The stored conversation, or None when absent, corrupt or past its idle or absolute
        expiry."""
        if raw is None:
            return None
        try:
            conversation = Conversation.model_validate(json.loads(raw))
        except (ValueError, ValidationError):
            return None
        now = self._now()
        if (
            now - conversation.touched_at > self._limits.idle_ttl_seconds
            or now - conversation.created_at > self._limits.max_age_seconds
        ):
            return None
        return conversation

    async def load(self, session_id: str, conversation_id: str) -> Conversation | None:
        """The conversation, or None when unknown, expired or bound to another session."""
        key = self._key(session_id, conversation_id)
        raw = await self._redis.get(key)
        if raw is None:
            return None
        conversation = self._parse(raw)
        if conversation is None:
            await self._redis.delete(key)
        elif conversation is not None:
            conversation.loaded = True
        return conversation

    async def commit(
        self, session_id: str, conversation_id: str, base: Conversation, delta: TurnDelta
    ) -> bool:
        """Add a finished turn to the stored conversation without losing a parallel turn's
        write. False when the conversation was reset or expired while the turn ran (it is not
        brought back); `ConversationBusyError` when `COMMIT_ATTEMPTS` merges all lost a race."""
        key, index = self._key(session_id, conversation_id), self._index(session_id)
        for attempt in range(COMMIT_ATTEMPTS):
            async with self._redis.pipeline(transaction=True) as pipe:
                try:
                    await pipe.watch(key)
                    current = self._parse(await pipe.get(key))
                    if current is None:
                        if base.loaded or base.version > 0:
                            return False  # existed when the turn began: reset or expired since
                        current = base.model_copy(deep=True)  # a new one: this turn creates it
                    delta.apply(current)
                    current.version += 1
                    now = self._now()
                    current.touched_at = now
                    remaining = int(current.created_at + self._limits.max_age_seconds - now)
                    ttl = max(1, min(self._limits.idle_ttl_seconds, remaining))
                    pipe.multi()  # type: ignore[no-untyped-call]
                    pipe.set(key, current.model_dump_json(), ex=ttl)
                    pipe.sadd(index, key)
                    pipe.expire(index, self._limits.max_age_seconds)
                    await pipe.execute()
                    return True
                except WatchError:
                    pass  # another turn wrote: merge again onto its state
            await asyncio.sleep(random.uniform(0, 0.004 * (attempt + 1)))  # noqa: S311 - jitter
        logger.warning("Assistant conversation write lost %d races", COMMIT_ATTEMPTS)
        raise ConversationBusyError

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
