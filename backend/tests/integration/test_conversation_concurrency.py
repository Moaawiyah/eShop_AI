"""Concurrent writes to one conversation never lose an exchange (SHOP-082): optimistic
`WATCH`/`MULTI` merge with a bounded retry, then a typed 409 `conversation_busy`."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from redis.asyncio.client import Pipeline
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.modules.ai.errors import ConversationBusyError
from app.modules.ai.keys import KeyHasher
from app.modules.ai.state import (
    COMMIT_ATTEMPTS,
    ConversationLimits,
    ConversationStore,
    Exchange,
    ShownRef,
    TurnDelta,
)
from app.modules.auth.sessions import hash_token
from tests.conftest import random_key_salt
from tests.integration.assistant_catalog import build_assistant_catalog
from tests.integration.assistant_support import ask, assistant_app
from tests.integration.auth_support import FakeClock

pytestmark = pytest.mark.anyio
SESSION = "session-hash"
KEEP = 10


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Conversations live in Redis."""


@pytest.fixture
async def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
async def store(database_settings: Settings, clock: FakeClock) -> AsyncIterator[ConversationStore]:
    redis = RedisStore(database_settings)
    hasher = KeyHasher(random_key_salt().encode())
    yield ConversationStore(redis, ConversationLimits(1800, 86_400), hasher, clock)
    await redis.close()


def delta(text: str, **extra: Any) -> TurnDelta:
    return TurnDelta(Exchange(user=text, assistant=f"re: {text}"), KEEP, **extra)


def shown(product_id: int) -> list[ShownRef]:
    return [ShownRef(product_id=product_id, slug=f"p-{product_id}", name="P", price_cents=100)]


async def test_a_first_commit_creates_the_conversation_at_version_one(
    store: ConversationStore,
) -> None:
    cid = store.new_id()
    assert await store.commit(SESSION, cid, store.start(), delta("hello", shown=shown(1)))
    saved = await store.load(SESSION, cid)
    assert saved is not None
    assert (saved.version, [e.user for e in saved.exchanges]) == (1, ["hello"])
    assert [s.product_id for s in saved.shown] == [1]


async def test_two_turns_started_from_the_same_state_both_keep_their_exchange(
    store: ConversationStore,
) -> None:
    cid = store.new_id()
    await store.commit(SESSION, cid, store.start(), delta("first"))
    a = await store.load(SESSION, cid)
    b = await store.load(SESSION, cid)
    assert a is not None
    assert b is not None  # both turns began from version 1
    await asyncio.gather(
        store.commit(SESSION, cid, a, delta("from a", shown=shown(7))),
        store.commit(SESSION, cid, b, delta("from b")),
    )
    saved = await store.load(SESSION, cid)
    assert saved is not None
    users = [e.user for e in saved.exchanges]
    assert users[0] == "first"
    assert sorted(users[1:]) == ["from a", "from b"]  # nothing lost, nothing doubled
    assert saved.version == 3
    assert [s.product_id for s in saved.shown] == [7]  # b did not wipe a's cards


async def test_a_conflict_is_merged_not_dropped(
    store: ConversationStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Force the race: another writer commits between this turn's WATCH and EXEC, once."""
    cid = store.new_id()
    await store.commit(SESSION, cid, store.start(), delta("first"))
    base = await store.load(SESSION, cid)
    assert base is not None
    original, raced = Pipeline.get, []

    async def racing_get(self: Pipeline, key: str) -> Any:
        value = await original(self, key)
        if not raced:
            raced.append(True)
            await store.commit(SESSION, cid, base.model_copy(deep=True), delta("rival"))
        return value

    monkeypatch.setattr(Pipeline, "get", racing_get)
    assert await store.commit(SESSION, cid, base, delta("mine"))
    monkeypatch.undo()
    saved = await store.load(SESSION, cid)
    assert saved is not None
    assert [e.user for e in saved.exchanges] == ["first", "rival", "mine"]
    assert saved.version == 3


async def test_parallel_writers_up_to_the_attempt_bound_all_succeed_within_the_history_bound(
    store: ConversationStore,
) -> None:
    cid = store.new_id()
    await store.commit(SESSION, cid, store.start(), delta("seed"))
    base = await store.load(SESSION, cid)
    assert base is not None
    writers = COMMIT_ATTEMPTS
    results = await asyncio.gather(
        *(
            store.commit(SESSION, cid, base.model_copy(deep=True), delta(f"w{i}"))
            for i in range(writers)
        )
    )
    assert all(results)
    saved = await store.load(SESSION, cid)
    assert saved is not None
    assert saved.version == 1 + writers
    users = [e.user for e in saved.exchanges]
    assert sorted(users) == sorted(["seed", *(f"w{i}" for i in range(writers))])


async def test_the_history_bound_still_holds_when_merging(store: ConversationStore) -> None:
    cid = store.new_id()
    base = store.start()
    for i in range(KEEP + 5):
        await store.commit(
            SESSION,
            cid,
            base if i == 0 else (await store.load(SESSION, cid)) or base,
            delta(f"t{i}"),
        )
    saved = await store.load(SESSION, cid)
    assert saved is not None
    assert [e.user for e in saved.exchanges] == [f"t{i}" for i in range(5, KEEP + 5)]


async def test_a_turn_that_keeps_losing_races_gets_a_typed_busy_error_and_stores_nothing_of_its_own(
    store: ConversationStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid = store.new_id()
    await store.commit(SESSION, cid, store.start(), delta("first"))
    base = await store.load(SESSION, cid)
    assert base is not None
    original, rival, inside = Pipeline.get, [0], []

    async def always_raced(self: Pipeline, key: str) -> Any:
        value = await original(self, key)
        if inside:  # the rival's own commit runs unhindered
            return value
        inside.append(True)
        try:
            rival[0] += 1
            current = await store.load(SESSION, cid)
            assert current is not None
            await store.commit(SESSION, cid, current, delta(f"rival{rival[0]}"))
        finally:
            inside.clear()
        return value

    monkeypatch.setattr(Pipeline, "get", always_raced)
    with pytest.raises(ConversationBusyError):
        await store.commit(SESSION, cid, base, delta("never stored"))
    monkeypatch.undo()
    saved = await store.load(SESSION, cid)
    assert saved is not None
    assert "never stored" not in [e.user for e in saved.exchanges]
    assert rival[0] == COMMIT_ATTEMPTS  # one rival write per attempt, none of them lost


async def test_a_conversation_reset_during_the_turn_is_not_brought_back(
    store: ConversationStore,
) -> None:
    cid = store.new_id()
    await store.commit(SESSION, cid, store.start(), delta("first"))
    base = await store.load(SESSION, cid)
    assert base is not None
    assert await store.delete(SESSION, cid)  # the shopper pressed "new conversation"
    assert not await store.commit(SESSION, cid, base, delta("late"))
    assert await store.load(SESSION, cid) is None


async def test_a_conversation_stored_before_versions_existed_is_not_resurrected(
    store: ConversationStore,
) -> None:
    """Rollout: a record written by the previous release has no `version` (loads as 0)."""
    cid = store.new_id()
    await store.commit(SESSION, cid, store.start(), delta("old"))
    key = store._key(SESSION, cid)
    redis = store._redis
    legacy = json.loads(await redis.get(key))
    del legacy["version"]
    await redis.set(key, json.dumps(legacy), ex=600)
    base = await store.load(SESSION, cid)
    assert base is not None
    assert (base.version, base.loaded) == (0, True)
    assert await store.delete(SESSION, cid)  # reset while the turn runs
    assert not await store.commit(SESSION, cid, base, delta("late"))
    assert await store.load(SESSION, cid) is None
    assert "loaded" not in json.dumps(legacy)  # the flag is never persisted


async def test_an_expired_conversation_is_not_revived_by_a_late_turn(
    store: ConversationStore, clock: FakeClock
) -> None:
    cid = store.new_id()
    await store.commit(SESSION, cid, store.start(), delta("first"))
    base = await store.load(SESSION, cid)
    assert base is not None
    clock.advance(
        seconds=1801
    )  # past the idle limit (the stored timestamps decide, not the Redis TTL)
    assert not await store.commit(SESSION, cid, base, delta("late"))
    assert await store.load(SESSION, cid) is None


async def test_another_sessions_id_finds_nothing_and_a_commit_cannot_touch_it(
    store: ConversationStore,
) -> None:
    cid = store.new_id()
    await store.commit(SESSION, cid, store.start(), delta("mine"))
    assert await store.load("someone-else", cid) is None
    assert await store.commit("someone-else", cid, store.start(), delta("theirs"))  # their own key
    mine = await store.load(SESSION, cid)
    assert mine is not None
    assert [e.user for e in mine.exchanges] == ["mine"]


# --- through the HTTP API -------------------------------------------------------------------


@pytest.fixture
async def catalog(session: AsyncSession) -> None:
    await build_assistant_catalog(session)


async def stored(app: Any, client: Any, cid: str) -> Any:
    store = app.state.assistant.conversations
    return await store.load(hash_token(client.cookies["eshop_session"]), cid)


async def test_two_parallel_messages_in_one_conversation_keep_both_exchanges(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings) as (app, client, _llm):
        cid = (await ask(client, "a laptop under $1,500")).json()["conversation_id"]
        first, second = await asyncio.gather(
            ask(client, "a phone under $900", cid), ask(client, "a monitor under $400", cid)
        )
        conversation = await stored(app, client, cid)
    assert first.status_code == second.status_code == 200
    users = [e.user for e in conversation.exchanges]
    assert users[0] == "a laptop under $1,500"
    assert sorted(users[1:]) == ["a monitor under $400", "a phone under $900"]
    assert conversation.version == 3


async def test_a_lost_race_is_a_409_with_retry_after_and_the_other_turn_survives(
    database_settings: Settings, catalog: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with assistant_app(database_settings) as (app, client, _llm):
        cid = (await ask(client, "a laptop under $1,500")).json()["conversation_id"]
        store = app.state.assistant.conversations

        async def busy(*_args: object, **_kwargs: object) -> bool:
            raise ConversationBusyError

        monkeypatch.setattr(store, "commit", busy)
        response = await ask(client, "a phone under $900", cid)
        monkeypatch.undo()
        conversation = await stored(app, client, cid)
    assert response.status_code == 409
    problem = response.json()
    assert problem["code"] == "conversation_busy"
    assert response.headers["Retry-After"] == "2"
    assert "stack" not in str(problem).lower()
    assert [e.user for e in conversation.exchanges] == [
        "a laptop under $1,500"
    ]  # not silently kept


async def test_the_openapi_documents_the_409_and_the_503(database_settings: Settings) -> None:
    async with assistant_app(database_settings) as (app, _client, _llm):
        responses = app.openapi()["paths"]["/api/v1/assistant/messages"]["post"]["responses"]
    assert {"409", "503"} <= set(responses)
