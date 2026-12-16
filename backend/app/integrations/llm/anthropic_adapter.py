"""Anthropic Messages API provider (ADR-0020): the ONLY module that imports `anthropic`.

Disabled by default: the registry imports this module lazily and only after the start-up
activation checks pass; tests use `httpx2.MockTransport` and never a key or the network.
Request shape (Opus 5.5): `output_config` with effort and a JSON-schema format, a fixed
`base_url`, no thinking override, no tools or tool choice, no prefill, `max_retries=0`.
`stop_reason` is checked BEFORE content is read; `refusal`, `max_tokens` and any other
non-normal stop are failed generations. SDK errors never leave this module.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from typing import Literal, cast

import anthropic
import httpx2
from pydantic import SecretStr

from app.integrations.errors import (
    AuthenticationFailed,
    IntegrationError,
    InvalidResponse,
    ResponseTooLarge,
    Timeout,
    Unavailable,
    error_from_status,
)
from app.integrations.http.retry import parse_retry_after
from app.integrations.http.ssrf import SsrfGuard
from app.integrations.http.transport import build_transport
from app.integrations.llm.errors import (
    Charge,
    GenerationRefused,
    LlmConfigurationError,
    Overloaded,
    RateLimited,
    charged,
)
from app.integrations.llm.models import LlmRequest, LlmUsage, RawCompletion
from app.integrations.llm.transport import GuardedLlmTransport

PROVIDER = "anthropic"
BASE_URL = "https://api.anthropic.com"  # a constant: not configurable (ADR-0020)
HOST = "api.anthropic.com"
# Read by the SDK even when arguments are given, and merged into every request.
FORBIDDEN_ENVIRONMENT = ("ANTHROPIC_CUSTOM_HEADERS",)
DEFAULT_MAX_RESPONSE_BYTES = 1024 * 1024
NORMAL_STOP_REASONS = frozenset({"end_turn", "stop_sequence"})


def _cause_chain(error: BaseException) -> list[BaseException]:
    chain: list[BaseException] = []
    while error is not None and error not in chain:
        chain.append(error)
        error = error.__cause__ or error.__context__  # type: ignore[assignment]
    return chain


def _never_sent(chain: list[BaseException]) -> bool:
    """True when the failure happened while connecting, before any request bytes left."""
    return any(isinstance(c, httpx2.ConnectError | httpx2.ConnectTimeout) for c in chain)


def translate_error(error: Exception) -> IntegrationError:
    translated = _translate(error)
    if not hasattr(translated, "charge"):
        charged(translated, Charge.RELEASE)  # an error envelope, SSRF block or failed connect
    return translated


def _translate(error: Exception) -> IntegrationError:
    """Map an SDK or transport failure onto the integration taxonomy (no body, no headers).

    `translate_error` marks the accounting (`Charge`): an HTTP error envelope, an SSRF block
    or a failed connect never generated anything (release); an oversized or unparsable 2xx
    body, a timeout or a lost connection after the send may have been billed (estimate)."""
    chain = _cause_chain(error)
    for cause in chain:  # SsrfBlocked, ResponseTooLarge raised by our transport
        if isinstance(cause, ResponseTooLarge):
            return charged(cause, Charge.ESTIMATE)
        if isinstance(cause, IntegrationError):
            return cause
    ids = {"provider": PROVIDER, "operation": "generate"}
    late = Charge.RELEASE if _never_sent(chain) else Charge.ESTIMATE
    if isinstance(error, anthropic.APIStatusError):
        retry = parse_retry_after(error.response.headers.get("retry-after"))
        if isinstance(error, anthropic.RateLimitError):
            return RateLimited("anthropic.generate rate limited", retry_after=retry, **ids)
        if isinstance(error, anthropic.OverloadedError):
            return Overloaded("anthropic.generate overloaded", retry_after=retry, **ids)
        if isinstance(error, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
            return AuthenticationFailed("anthropic.generate authentication failed", **ids)
        return error_from_status(
            error.status_code, provider=PROVIDER, operation="generate", retry_after=retry
        )
    if isinstance(error, anthropic.APITimeoutError):
        return charged(
            Timeout("anthropic.generate timed out", provider=PROVIDER, operation="generate"), late
        )
    if isinstance(error, anthropic.APIConnectionError):
        return charged(
            Unavailable(
                "anthropic.generate connection failed", provider=PROVIDER, operation="generate"
            ),
            late,
        )
    if isinstance(error, anthropic.APIResponseValidationError):
        return charged(
            InvalidResponse("anthropic.generate response failed validation", **ids), Charge.ESTIMATE
        )
    return charged(
        Unavailable(
            "anthropic.generate failed unexpectedly", provider=PROVIDER, operation="generate"
        ),
        Charge.ESTIMATE,
    )


def usage_from(raw: anthropic.types.Usage) -> LlmUsage:
    return LlmUsage(
        input_tokens=raw.input_tokens or 0,
        output_tokens=raw.output_tokens or 0,
        cache_creation_input_tokens=raw.cache_creation_input_tokens or 0,
        cache_read_input_tokens=raw.cache_read_input_tokens or 0,
    )


class AnthropicProvider:
    name = PROVIDER
    is_real = True

    def __init__(
        self,
        *,
        api_key: SecretStr,
        model: str,
        effort: Literal["low", "medium", "high"],
        user_agent: str,
        inner_transport: httpx2.AsyncBaseTransport | None = None,
        guard: SsrfGuard | None = None,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        env = os.environ if environ is None else environ
        present = [name for name in FORBIDDEN_ENVIRONMENT if env.get(name)]
        if present:
            raise LlmConfigurationError(
                f"refusing to start with {', '.join(present)} set (it would alter every request)",
                provider=PROVIDER,
            )
        if not api_key.get_secret_value().strip():
            raise LlmConfigurationError("an API key is required", provider=PROVIDER)
        guard = guard or SsrfGuard([HOST])
        guard.check_url(BASE_URL)  # SsrfBlocked if the fixed host is not allow-listed
        inner = inner_transport or build_transport(
            guard, httpx2.Limits(max_connections=10, max_keepalive_connections=5)
        )
        # The SDK logs full request bodies (prompts) at DEBUG; never let that reach our logs.
        logging.getLogger("anthropic").setLevel(logging.WARNING)
        self.model = model
        self._effort = effort
        self._http = httpx2.AsyncClient(
            transport=GuardedLlmTransport(inner, guard, max_response_bytes=max_response_bytes),
            trust_env=False,
            follow_redirects=False,
        )
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key.get_secret_value(),
            base_url=BASE_URL,
            max_retries=0,
            http_client=self._http,
            default_headers={"User-Agent": user_agent},
        )

    def __repr__(self) -> str:
        return f"AnthropicProvider(model={self.model!r})"  # never the key

    async def aclose(self) -> None:
        await self._client.close()

    async def complete(self, request: LlmRequest) -> RawCompletion:
        output_config: anthropic.types.OutputConfigParam = {"effort": self._effort}
        if request.schema is not None:
            output_config["format"] = {
                "type": "json_schema",
                "schema": anthropic.transform_schema(request.schema.model_json_schema()),
            }
        messages = cast(
            "list[anthropic.types.MessageParam]",
            [{"role": m.role, "content": m.content} for m in request.messages],
        )
        try:
            response: object = await self._client.messages.create(
                model=self.model,
                max_tokens=request.max_output_tokens,
                system=request.system,
                messages=messages,
                output_config=output_config,
                timeout=request.timeout,
            )
        except Exception as error:
            raise translate_error(error) from None
        if not isinstance(response, anthropic.types.Message):  # a non-JSON 200 body arrives as str
            raise charged(
                InvalidResponse(
                    "anthropic.generate returned an unexpected body",
                    provider=PROVIDER,
                    operation="generate",
                ),
                Charge.ESTIMATE,
            )
        if response.stop_reason not in NORMAL_STOP_REASONS:  # before any content is read
            raise GenerationRefused(
                "anthropic.generate did not finish normally",
                stop_reason=str(response.stop_reason),
                provider=PROVIDER,
                usage=usage_from(response.usage),
            )
        text = "".join(block.text for block in response.content if block.type == "text")
        return RawCompletion(text, usage_from(response.usage))


def build_anthropic_provider(
    *,
    api_key: SecretStr,
    model: str,
    effort: Literal["low", "medium", "high"],
    user_agent: str,
    inner_transport: httpx2.AsyncBaseTransport | None = None,
) -> AnthropicProvider:
    return AnthropicProvider(
        api_key=api_key,
        model=model,
        effort=effort,
        user_agent=user_agent,
        inner_transport=inner_transport,
    )
