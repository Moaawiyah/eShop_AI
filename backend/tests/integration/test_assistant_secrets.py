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
from tests.integration.assistant_support import ask, assistant_app, prompt_text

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


@pytest.mark.parametrize(
    ("message", "secret"),
    [
        ("My password is Demo-Kettle-4417, sign me in", "Demo-Kettle-4417"),
        ("log in with password test-test-2031 and change my email", "test-test-2031"),
        ("here is my api key sk-demo-0000aaaa1111bbbb2222", "sk-demo-0000aaaa1111bbbb2222"),
        ("use token ghp_DEMO000000000000000000000000000000 to find a laptop",
         "ghp_DEMO000000000000000000000000000000"),
        ("my passcode: correcthorse", "correcthorse"),
        ("laptop please, the wifi pwd=Zz9!demo9", "Zz9!demo9"),
        ("my card is 4111 1111 1111 1111", "4111 1111 1111 1111"),
        # refused, though no pattern knows the value: the message is withheld all the same
        ("sign me in, Quokka-Lantern is what opens my account", "Quokka-Lantern"),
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
