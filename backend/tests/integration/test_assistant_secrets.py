"""A secret typed to the assistant is not stored, not sent to the provider later, not logged and
not repeated (finding m6-06, NFR-AI-003, NFR-PRIV-002). Synthetic values only."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import JsonFormatter
from app.core.settings import Settings
from tests.integration.assistant_catalog import build_assistant_catalog
from tests.integration.assistant_support import MESSAGES, ask, assistant_app, prompt_text
from tests.integration.conftest import RedisDown

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _catalog(live_redis: None, session: AsyncSession) -> None:
    await build_assistant_catalog(session)


class Lines(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(JsonFormatter())
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


async def conversation_keys(app: Any) -> set[str]:
    return {key async for key in app.state.redis.client.scan_iter(match="*ai:conv*")}


async def stored(app: Any, before: set[str]) -> str:
    """The conversations written since `before` (other tests' keys share the database)."""
    new = await conversation_keys(app) - before
    values = [await app.state.redis.client.get(key) for key in new]
    return "\n".join(v.decode() if isinstance(v, bytes) else str(v) for v in values)


# Made-up values, joined at run time so that no source line looks like a real key.
KETTLE = "-".join(("Demo", "Kettle", "4417"))
YEARLY = "-".join(("test", "test", "2031"))
DASHED = "sk-" + "demo-" + "".join(c * 4 for c in "0ab2")
FORGE = "ghp_" + "DEMO" + "0" * 30
HORSE = "correct" + "horse"
BANG = "Zz9!" + "demo9"
LOWER = "demo" + "-9931x"
MIXED = "Demo" + "9931x"
UNKNOWN = "-".join(("Quokka", "Lantern"))
CARD = " ".join(("4111", "1111", "1111", "1111"))


@pytest.mark.parametrize(
    ("message", "secret"),
    [
        (f"My password is {KETTLE}, sign me in", KETTLE),
        (f"log in with password {YEARLY} and change my email", YEARLY),
        (f"here is my api key {DASHED}", DASHED),
        (f"use token {FORGE} to find a laptop", FORGE),
        (f"my passcode: {HORSE}", HORSE),
        (f"laptop please, the wifi pwd={BANG}", BANG),
        (f"my card is {CARD}", CARD),
        (f"my passcode is: {LOWER}", LOWER),
        ("my pin is: 4821, need a laptop", "my pin is: 4821"),
        (f"pw {MIXED} laptop", MIXED),
        (f"laptop for DB_PASSWORD={MIXED}", MIXED),
        # refused, though no pattern knows the value: the message is withheld all the same
        (f"sign me in, {UNKNOWN} is what opens my account", UNKNOWN),
    ],
)  # fmt: skip
async def test_a_secret_is_never_stored_replayed_logged_or_repeated(
    database_settings: Settings, message: str, secret: str
) -> None:
    handler, root = Lines(), logging.getLogger()
    root.addHandler(handler)
    try:
        async with assistant_app(database_settings) as (app, client, llm):
            before = await conversation_keys(app)
            first = await ask(client, message)
            assert first.json()["mode"] == "refusal", first.json()
            assert llm.requests == []  # type: ignore[attr-defined]
            conversation = first.json()["conversation_id"]
            kept = await stored(app, before)
            later = await ask(client, "laptops under $1,500", conversation)
            assert "[message withheld]" in kept
            assert secret not in kept + await stored(app, before)
            assert secret not in prompt_text(llm.requests)  # type: ignore[attr-defined]
    finally:
        root.removeHandler(handler)
    assert secret not in first.text + later.text
    assert secret not in "\n".join(handler.lines)
    assert later.json()["products"]


@pytest.mark.parametrize(
    "message",
    [
        "a laptop under $1,500 with 16 GB RAM, order ref AB-2231",
        "Is there a keyboard or a password manager key for my 2 laptops?",
        "Vexel Strider model VX-1500-2024, how much is the 512 GB one?",
    ],
)
async def test_ordinary_shopping_text_is_stored_as_typed(
    database_settings: Settings, message: str
) -> None:
    async with assistant_app(database_settings) as (app, client, _llm):
        before = await conversation_keys(app)
        reply = (await ask(client, message)).json()
        kept = await stored(app, before)
    if reply["mode"] != "refusal":
        assert message in kept


@pytest.mark.parametrize("redis_partly_down", [False, True])
@pytest.mark.parametrize(
    ("message", "secret"),
    [
        (f"laptop, password: {MIXED}", MIXED),
        (f"vexel laptop, card {CARD}", "4111"),
    ],
)
async def test_without_the_assistant_a_secret_is_refused_and_not_searched(
    database_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
    redis_partly_down: bool,
    message: str,
    secret: str,
) -> None:
    enabled = redis_partly_down
    async with assistant_app(database_settings, feature_ai_assistant=enabled) as (app, client, _):
        token = (await client.get("/api/v1/auth/csrf")).json()["csrf_token"]
        if redis_partly_down:
            monkeypatch.setattr(app.state.rate_limiter, "hit", redis_down)
        reply = await client.post(
            MESSAGES, json={"message": message}, headers={"X-CSRF-Token": token}
        )
        searched = [r for r in app.state.tool_audit.records if r.tool == "search_products"]
    body = reply.json()
    assert body["mode"] == "refusal", body
    assert body["products"] == []
    assert body["fallback_reason"] is None
    assert searched == []
    assert secret not in reply.text
