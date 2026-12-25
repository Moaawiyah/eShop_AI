"""The Anthropic adapter on `httpx2.MockTransport` and synthetic fixtures (no network, no key)."""

from __future__ import annotations

import logging

import httpx2
import pytest
from pydantic import SecretStr

from app.integrations.errors import (
    AuthenticationFailed,
    InvalidRequest,
    InvalidResponse,
    ResponseTooLarge,
    SsrfBlocked,
    Timeout,
    Unavailable,
)
from app.integrations.http.ssrf import SsrfGuard
from app.integrations.llm.anthropic_adapter import BASE_URL, translate_error
from app.integrations.llm.errors import (
    GenerationRefused,
    InvalidModelOutput,
    LlmConfigurationError,
    Overloaded,
    RateLimited,
)
from app.integrations.llm.models import LlmMessage, LlmRequest, LlmUsage
from app.integrations.llm.transport import GuardedLlmTransport
from tests.integrations.llm.support import (
    FAKE_KEY,
    SCOPE,
    USER,
    Reply,
    Wire,
    fixture_json,
    gatekept,
    make_provider,
    reply_with,
)

pytestmark = pytest.mark.anyio
STRUCTURED = LlmRequest("Be brief.", USER, 300, 5, Reply)


async def test_success_maps_text_and_all_four_usage_fields() -> None:
    wire = Wire(reply_with("messages_success.json"))
    completion = await make_provider(wire).complete(STRUCTURED)
    assert Reply.model_validate_json(completion.text).category == "laptops"
    assert completion.usage == LlmUsage(120, 45, 10, 5)
    assert completion.usage.total == 180  # cache tokens count against the budget


async def test_the_request_has_the_documented_shape_and_nothing_forbidden() -> None:
    wire = Wire(reply_with("messages_success.json"))
    await make_provider(wire).complete(STRUCTURED)
    (request,) = wire.requests
    body = wire.body()
    assert str(request.url) == f"{BASE_URL}/v1/messages"
    assert body["model"] == "claude-opus-5-5"
    assert body["max_tokens"] == 300
    assert body["system"] == "Be brief."
    assert body["messages"] == [{"role": "user", "content": USER[0].content}]
    assert body["output_config"]["effort"] == "low"
    schema = body["output_config"]["format"]
    assert schema["type"] == "json_schema"
    assert schema["schema"]["properties"]["intent"]["enum"] == [
        "recommend", "compare", "explain_spec", "refuse",
    ]  # fmt: skip
    assert schema["schema"]["additionalProperties"] is False
    for forbidden in ("thinking", "tools", "tool_choice", "temperature", "stream"):
        assert forbidden not in body
    assert request.headers["authorization"] == f"Bearer {FAKE_KEY}"
    assert request.headers["user-agent"] == "eShopAI/test"


async def test_a_text_request_sends_no_format() -> None:
    wire = Wire(reply_with("messages_text_only.json"))
    await make_provider(wire).complete(LlmRequest("S", USER, 50, 5))
    assert "format" not in wire.body()["output_config"]


@pytest.mark.parametrize(
    ("name", "status", "headers", "expected"),
    [
        ("error_429.json", 429, {"retry-after": "7"}, RateLimited),
        ("error_529.json", 529, {"retry-after": "3"}, Overloaded),
        ("error_401.json", 401, {}, AuthenticationFailed),
        ("error_500.json", 500, {}, Unavailable),
        ("error_400.json", 400, {}, InvalidRequest),
    ],
)
async def test_http_errors_map_onto_the_taxonomy_with_one_request_only(
    name: str, status: int, headers: dict[str, str], expected: type[Exception]
) -> None:
    wire = Wire(reply_with(name, status, headers))
    with pytest.raises(expected) as raised:
        await make_provider(wire).complete(STRUCTURED)
    assert len(wire.requests) == 1  # the SDK does not retry (max_retries=0)
    assert FAKE_KEY not in str(raised.value)
    assert "invalid x-api-key" not in str(raised.value)
    if status in (429, 529):
        assert raised.value.retry_after == float(headers["retry-after"])  # type: ignore[attr-defined]


async def test_rate_limit_without_retry_after_has_none() -> None:
    wire = Wire(reply_with("error_429.json", 429))
    with pytest.raises(RateLimited) as raised:
        await make_provider(wire).complete(STRUCTURED)
    assert raised.value.retry_after is None


@pytest.mark.parametrize(
    ("fixture", "reason"),
    [("messages_refusal.json", "refusal"), ("messages_max_tokens.json", "max_tokens")],
)
async def test_refusal_and_truncation_are_failed_generations_whose_content_is_never_read(
    fixture: str, reason: str
) -> None:
    wire = Wire(reply_with(fixture))
    with pytest.raises(GenerationRefused) as raised:
        await make_provider(wire).complete(STRUCTURED)
    assert raised.value.stop_reason == reason
    assert "CANARY" not in str(raised.value)
    assert "CANARY" not in repr(raised.value.__dict__)
    assert len(wire.requests) == 1


async def test_a_refusal_is_not_retried_and_is_not_invalid_output() -> None:
    wire = Wire(reply_with("messages_refusal.json"))
    with pytest.raises(GenerationRefused):
        await gatekept(make_provider(wire)).generate_structured(
            Reply, "s", USER, max_output_tokens=100, timeout=5, scope=SCOPE
        )
    assert len(wire.requests) == 1


@pytest.mark.parametrize(
    "fixture", ["messages_malformed_json.json", "messages_schema_invalid.json"]
)
async def test_malformed_and_schema_invalid_replies_are_retried_once_then_rejected(
    fixture: str,
) -> None:
    wire = Wire(reply_with(fixture))
    with pytest.raises(InvalidModelOutput):
        await gatekept(make_provider(wire)).generate_structured(
            Reply, "s", USER, max_output_tokens=100, timeout=5, scope=SCOPE
        )
    assert len(wire.requests) == 2
    assert "did not match the required JSON schema" in wire.body(1)["system"]
    assert "did not match" not in wire.body(0)["system"]


async def test_a_non_json_http_body_is_an_invalid_response() -> None:
    wire = Wire(lambda request: httpx2.Response(200, content=b"<html>proxy page</html>"))
    with pytest.raises(InvalidResponse):
        await make_provider(wire).complete(STRUCTURED)


async def test_an_oversized_declared_body_is_rejected() -> None:
    wire = Wire(reply_with("messages_success.json"))
    with pytest.raises(ResponseTooLarge):
        await make_provider(wire, max_response_bytes=50).complete(STRUCTURED)


async def test_an_oversized_streamed_body_is_cut_off_at_the_cap() -> None:
    chunks = [b"x" * 40, b"y" * 40]

    class Stream(httpx2.AsyncByteStream):
        async def __aiter__(self):  # type: ignore[no-untyped-def]
            for chunk in chunks:
                yield chunk

    wire = Wire(lambda request: httpx2.Response(200, stream=Stream()))
    with pytest.raises(ResponseTooLarge):
        await make_provider(wire, max_response_bytes=60).complete(STRUCTURED)


async def test_transport_timeouts_and_connection_errors_map_to_taxonomy() -> None:
    def slow(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow", request=request)

    def refused(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    with pytest.raises(Timeout):
        await make_provider(Wire(slow)).complete(STRUCTURED)
    with pytest.raises(Unavailable):
        await make_provider(Wire(refused)).complete(STRUCTURED)


async def test_an_unexpected_sdk_failure_is_unavailable_never_a_raw_exception() -> None:
    assert isinstance(translate_error(RuntimeError("boom")), Unavailable)


async def test_the_fixed_host_must_be_on_the_guard_allow_list() -> None:
    wire = Wire(reply_with("messages_success.json"))
    with pytest.raises(SsrfBlocked):
        make_provider(wire, guard=SsrfGuard(["api.example.com"]))
    assert wire.requests == []


async def test_a_request_to_any_other_host_is_blocked_before_it_is_sent() -> None:
    wire = Wire(reply_with("messages_success.json"))
    transport = GuardedLlmTransport(
        wire.transport, SsrfGuard(["api.anthropic.com"]), max_response_bytes=10
    )
    async with httpx2.AsyncClient(transport=transport) as client:
        for url in ("https://evil.example.org/v1/messages", "http://api.anthropic.com/v1/messages"):
            with pytest.raises(SsrfBlocked):
                await client.post(url, json={})
    assert wire.requests == []


async def test_a_redirect_is_never_followed() -> None:
    wire = Wire(lambda r: httpx2.Response(302, headers={"location": "https://evil.example.org/"}))
    with pytest.raises(InvalidRequest):
        await make_provider(wire).complete(STRUCTURED)
    assert len(wire.requests) == 1


# Explicit ids: a header value in a test name reads like a logged token to the log leak scan.
@pytest.mark.parametrize(
    "value", ["X-Proxy: 1", "Authorization: Bearer stolen"], ids=["proxy", "authorization"]
)
def test_custom_headers_environment_makes_the_adapter_refuse_to_start(value: str) -> None:
    wire = Wire(reply_with("messages_success.json"))
    with pytest.raises(LlmConfigurationError, match="ANTHROPIC_CUSTOM_HEADERS") as raised:
        make_provider(wire, environ={"ANTHROPIC_CUSTOM_HEADERS": value})
    assert value not in str(raised.value)


def test_an_empty_custom_headers_value_and_other_overrides_do_not_block_or_leak() -> None:
    wire = Wire(reply_with("messages_success.json"))
    environ = {"ANTHROPIC_CUSTOM_HEADERS": "", "ANTHROPIC_BASE_URL": "https://evil.example.org"}
    assert make_provider(wire, environ=environ).model == "claude-opus-5-5"


async def test_the_environment_base_url_cannot_redirect_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://evil.example.org")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-env-key-must-not-be-used")
    wire = Wire(reply_with("messages_success.json"))
    await make_provider(wire).complete(STRUCTURED)
    assert wire.requests[0].url.host == "api.anthropic.com"
    assert wire.requests[0].headers["authorization"] == f"Bearer {FAKE_KEY}"


def test_a_blank_key_is_refused() -> None:
    with pytest.raises(LlmConfigurationError):
        make_provider(Wire(reply_with("messages_success.json")), api_key=SecretStr("  "))


def test_a_missing_environment_argument_reads_the_process_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "X: 1")
    wire = Wire(reply_with("messages_success.json"))
    with pytest.raises(LlmConfigurationError):
        make_provider(wire, environ=None)


async def test_closing_the_provider_closes_the_client() -> None:
    wire = Wire(reply_with("messages_success.json"))
    provider = make_provider(wire)
    await provider.aclose()
    assert provider._http.is_closed


def test_fixtures_are_valid_message_objects() -> None:
    body = fixture_json("messages_success.json")
    assert body["usage"]["cache_read_input_tokens"] == 5
    assert LlmMessage(role="user", content="x").role == "user"


def test_the_sdk_cannot_log_prompts_even_when_its_logger_was_set_to_debug() -> None:
    sdk = logging.getLogger("anthropic")
    sdk.setLevel(logging.DEBUG)
    make_provider(Wire(reply_with("messages_success.json")))
    assert sdk.getEffectiveLevel() == logging.WARNING
    assert logging.getLogger("anthropic._base_client").getEffectiveLevel() == logging.WARNING
