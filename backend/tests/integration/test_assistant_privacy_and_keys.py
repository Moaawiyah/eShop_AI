"""Free-text privacy in strict mode and keyed Redis keys, through the running assistant
(SHOP-082): residual personal-data signals never reach a model, and no assistant key holds a raw
or plain-hashed identifier."""

from __future__ import annotations

import hashlib

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.modules.auth.sessions import hash_token
from app.platform.rate_limit import RateLimiter
from tests.conftest import LogCapture, random_key_salt
from tests.integration.assistant_catalog import build_assistant_catalog
from tests.integration.assistant_stream_support import parse_sse, stream, stream_app
from tests.integration.assistant_support import (
    ask,
    assistant_app,
    prompt_text,
    requester_of,
    second_client,
)
from tests.integration.auth_support import random_ip

pytestmark = pytest.mark.anyio
RESIDUAL = "Ada Lovelace needs a laptop under $900"  # no cue phrase: redaction cannot mask it


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions, conversations and limits need Redis."""


@pytest.fixture
async def catalog(session: AsyncSession) -> None:
    await build_assistant_catalog(session)


async def test_strict_mode_drops_a_message_with_residual_signals_before_any_model_call(
    database_settings: Settings, catalog: None
) -> None:
    async with assistant_app(database_settings, ai_privacy_strict=True) as (app, client, llm):
        body = (await ask(client, RESIDUAL)).json()
        assert llm.requests == []  # type: ignore[attr-defined]  # nothing was sent to a provider
        follow = (await ask(client, "a laptop under $900", body["conversation_id"])).json()
        sent = prompt_text(llm.requests)  # type: ignore[attr-defined]
        conversation = await app.state.assistant.conversations.load(
            hash_token(client.cookies["eshop_session"]), body["conversation_id"]
        )
    assert body["mode"] == "refusal"
    assert "personal details" in body["message"]
    assert body["products"] == []
    assert follow["mode"] == "assistant"  # the conversation continues normally
    assert "Lovelace" not in sent  # not in the follow-up's replayed history either
    assert conversation is not None
    assert conversation.exchanges[0].user == "[message withheld]"
    assert "Lovelace" not in conversation.model_dump_json()


async def test_without_strict_mode_the_same_message_is_sent_redacted_as_before(
    database_settings: Settings, catalog: None
) -> None:
    """Documented limit: a name with no cue phrase passes the heuristics (SECURITY 11)."""
    async with assistant_app(database_settings) as (_, client, llm):
        body = (await ask(client, RESIDUAL)).json()
        sent = prompt_text(llm.requests)  # type: ignore[attr-defined]
    assert body["mode"] == "assistant"
    assert "Lovelace" in sent


@pytest.mark.parametrize("strict", [True, False])
async def test_cued_names_and_addresses_never_reach_the_model_in_either_mode(
    database_settings: Settings, catalog: None, strict: bool
) -> None:
    message = "my name is Ada Lovelace, ship to 12 Baker Street, a laptop under $900"
    async with assistant_app(database_settings, ai_privacy_strict=strict) as (app, client, llm):
        body = (await ask(client, message)).json()
        sent = prompt_text(llm.requests)  # type: ignore[attr-defined]
        stored = await app.state.assistant.conversations.load(
            hash_token(client.cookies["eshop_session"]), body["conversation_id"]
        )
    assert body["mode"] == "assistant"  # masked fully: no residual signal, the turn proceeds
    for secret in ("Ada", "Lovelace", "Baker"):
        assert secret not in sent
        assert stored is not None
        assert secret not in stored.model_dump_json()
    assert "[name]" in sent
    assert "[address]" in sent


async def test_strict_mode_also_covers_streamed_turns(
    database_settings: Settings, catalog: None
) -> None:
    async with stream_app(database_settings, ai_privacy_strict=True) as (_app, client, llm):
        response = await stream(client, RESIDUAL)
        events = parse_sse(response.text)
        assert llm.requests == []  # type: ignore[attr-defined]
    (done,) = events.data("done")
    assert done["mode"] == "refusal"
    assert "Lovelace" not in response.text


async def test_strict_mode_off_by_default_even_for_the_residual_pattern(
    database_settings: Settings,
) -> None:
    assert database_settings.ai_privacy_strict is False


# --- keys -----------------------------------------------------------------------------------


async def assistant_keys(app: object, before: set[str]) -> set[str]:
    redis = app.state.redis.client  # type: ignore[attr-defined]
    found = {k.decode() async for k in redis.scan_iter("eshop:*")} - before
    return {k for k in found if "assistant" in k or k.startswith(("eshop:ai:", "eshop:gk:ai:"))}


async def snapshot(app: object) -> set[str]:
    redis = app.state.redis.client  # type: ignore[attr-defined]
    return {k.decode() async for k in redis.scan_iter("eshop:*")}


async def test_no_assistant_key_contains_a_raw_or_plain_hashed_identifier(
    database_settings: Settings, catalog: None
) -> None:
    ip = random_ip()
    async with assistant_app(database_settings, ai_key_salt=SecretStr(random_key_salt())) as (
        app,
        _client,
        _llm,
    ):
        before = await snapshot(app)
        async with second_client(app, ip) as guest:
            body = (await ask(guest, "a laptop under $1,500")).json()
            session = hash_token(guest.cookies["eshop_session"])
        keys = await assistant_keys(app, before)
    assert keys, "a turn books limit, budget and conversation keys"
    plain = {
        ip,
        session,
        body["conversation_id"],
        hashlib.sha256(ip.encode()).hexdigest()[:32],  # the old unsalted forms
        hashlib.sha256(f"ip:{ip}".encode()).hexdigest()[:32],
        hashlib.sha256(f"session:{session}".encode()).hexdigest()[:32],
        hashlib.sha256(":".join((session, body["conversation_id"])).encode()).hexdigest()[:40],
        hashlib.sha256(session.encode()).hexdigest()[:40],
    }
    legacy_budget = hashlib.sha256(f"session:{session}".encode()).hexdigest()[:32]
    plain.add(hashlib.sha256(legacy_budget.encode()).hexdigest()[:32])
    for key in keys:
        for identifier in plain:
            assert identifier not in key, key


async def test_different_salts_give_different_keys_for_the_same_client(
    database_settings: Settings, catalog: None
) -> None:
    ip, seen = random_ip(), []
    for _ in range(2):
        async with assistant_app(database_settings, ai_key_salt=SecretStr(random_key_salt())) as (
            app,
            _client,
            _llm,
        ):
            before = await snapshot(app)
            async with second_client(app, ip) as guest:
                await ask(guest, "a laptop under $1,500")
                session = hash_token(guest.cookies["eshop_session"])
            keys = await assistant_keys(app, before)
            who = requester_of(app, session, ip)
            rate_key = RateLimiter._keys(app.state.rate_rules.assistant_ip, who.rate_ip)[0]
            assert rate_key in keys
            seen.append((keys, rate_key, who.budget_key))
    assert seen[0][1] != seen[1][1]  # the same address, another salt: another rate-limit key
    assert seen[0][2] != seen[1][2]
    assert not {k for k in seen[0][0] if ":rl:" in k} & {k for k in seen[1][0] if ":rl:" in k}


async def test_the_salt_never_reaches_the_logs_of_a_running_app(
    database_settings: Settings, catalog: None, log_capture: LogCapture
) -> None:
    salt = random_key_salt()
    async with assistant_app(database_settings, ai_key_salt=SecretStr(salt)) as (_a, client, _l):
        await ask(client, "a laptop under $1,500")
    assert salt not in log_capture.text
