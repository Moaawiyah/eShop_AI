"""One assistant turn, end to end (SHOP-067): limits, state, graph, degradation.

Order of checks for a message: configured length (422), the per-session rate limit (429 with
`Retry-After`), the feature flag (off: keyword fallback, never 503), the conversation (404 when
unknown, expired or another session's), then the graph. Any failure of the AI path (provider
denied or down, timeout, invalid output after the retry, tool-call cap, Redis down) ends in the
keyword fallback with a notice; the storefront never depends on this endpoint.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from redis.exceptions import RedisError

from app.core.redaction import RedactedText, redact_text
from app.integrations.llm.models import LlmScope, LlmUsage
from app.integrations.llm.port import LlmPort
from app.integrations.mcp import Caller, ToolRegistry, TurnCounter, sanitize_text
from app.modules.ai import resolve
from app.modules.ai.components import AssistantComponents, AssistantLimits
from app.modules.ai.errors import (
    AssistantDegraded,
    AssistantUnavailableError,
    ConversationNotFoundError,
    MessageTooLongError,
)
from app.modules.ai.fallback import keyword_fallback
from app.modules.ai.gateway import CatalogReference, ToolGateway
from app.modules.ai.graph import run_turn
from app.modules.ai.intent import IntentKind
from app.modules.ai.llm_runner import LlmRunner
from app.modules.ai.reply import comparison_view, product_views
from app.modules.ai.requester import Requester
from app.modules.ai.schemas import AssistantMessageRequest, AssistantReply, FallbackReason
from app.modules.ai.state import MAX_STORED_TEXT, Conversation, Exchange, ShownRef, StoredIntent
from app.modules.ai.turn import TurnDeps, TurnState
from app.platform.rate_limit import RateLimiter, RateRules
from app.platform.rate_limit_http import enforce

logger = logging.getLogger(__name__)
ROUTE = "/assistant/messages"
CONVERSATION_ROUTE = "/assistant/conversations"
TURN_DEADLINE_FACTOR = 4  # intent, explanation, one regeneration, and the catalog calls


@dataclass(frozen=True, slots=True)
class TurnMeta:
    """Metadata of a finished turn for telemetry (never content): SHOP-070 consumes it."""

    mode: str
    intent: str | None
    fallback_reason: str | None
    tool_calls: int
    llm_calls: int
    usage: LlmUsage
    latency_ms: int
    provider: str
    model: str
    # Additive (SHOP-070): all metadata, never content.
    conversation_id: str = ""  # hashed by the telemetry, never logged raw
    provider_ms: int = 0  # time spent waiting for the provider (sum of calls)
    error_class: str | None = None  # exception type or degradation label of a failed AI path


TurnObserver = Callable[[TurnMeta], None]


class AssistantService:
    def __init__(
        self,
        *,
        limits: AssistantLimits,
        enabled: bool,
        components: AssistantComponents,
        limiter: RateLimiter,
        rules: RateRules,
        llm: LlmPort,
        registry: ToolRegistry,
        reference: CatalogReference,
        observer: TurnObserver | None = None,
    ) -> None:
        self._limits, self._enabled, self._components = limits, enabled, components
        self._limiter, self._rules = limiter, rules
        self._llm, self._registry, self._reference = llm, registry, reference
        self._observer = observer
        self._store = components.conversations

    async def reset(
        self, session_id: str, conversation_id: str, client_ip: str | None = None
    ) -> None:
        """Forget a conversation. 404 when it is unknown or not this session's (identical for
        both); 503 "try again" when the store is unavailable. With `client_ip` the request is
        charged to the session and IP assistant limits like a message (no probing for free)."""
        try:
            if client_ip is not None:
                await enforce(
                    self._limiter,
                    [(self._rules.assistant, session_id), (self._rules.assistant_ip, client_ip)],
                    route=CONVERSATION_ROUTE,
                )
            deleted = await self._store.delete(session_id, conversation_id)
        except RedisError:
            raise AssistantUnavailableError from None
        if not deleted:
            raise ConversationNotFoundError

    async def send(self, body: AssistantMessageRequest, who: Requester) -> AssistantReply:
        session_id = who.session_id
        if len(body.message) > self._limits.max_message_chars:
            raise MessageTooLongError(self._limits.max_message_chars)
        started = time.monotonic()
        cleaned = sanitize_text(body.message, self._limits.max_message_chars)
        budget_hint = resolve.money_cents(cleaned)  # before redaction can alter any digits
        text = redact_text(cleaned)
        try:
            # Staged: the global ceiling is only charged by requests the narrower rules
            # allowed, so one flooding client cannot exhaust it for everyone.
            await enforce(
                self._limiter,
                [(self._rules.assistant, session_id), (self._rules.assistant_ip, who.client_ip)],
                route=ROUTE,
            )
            await enforce(self._limiter, [(self._rules.assistant_global, "all")], route=ROUTE)
            if not self._enabled:
                return await self._observed_unstored(body, text, "ai_disabled", started)
            conversation_id, conversation = await self._open(session_id, body.conversation_id)
        except RedisError:  # Redis down: no rate limit, no state; keyword search still works
            return await self._observed_unstored(
                body, text, "provider_unavailable", started, "RedisError"
            )
        runner = LlmRunner(
            self._llm, LlmScope(who.budget_key, who.ip_key), self._limits.max_output_tokens,
            self._limits.request_timeout_seconds,
        )  # fmt: skip
        tools = ToolGateway(
            self._registry, Caller.anonymous(), TurnCounter(self._limits.max_tool_calls)
        )
        state: TurnState = {}
        error_class: str | None = None
        try:
            state = await self._run(text, conversation, runner, tools, budget_hint)
            reply = self._reply_from(conversation_id, state)
        except AssistantDegraded as signal:
            error_class = signal.code
            reply = await self._fallback_reply(conversation_id, text.text, signal.reason)
        except Exception as error:  # an AI-path bug must not become a 500 for the shopper
            error_class = type(error).__name__
            logger.warning("Assistant turn failed (%s)", error_class)
            reply = await self._fallback_reply(conversation_id, text.text, "provider_unavailable")
        await self._remember(session_id, conversation_id, conversation, text, reply, state)
        self._observe(reply, runner, tools, started, error_class)
        return reply

    async def _open(self, session_id: str, conversation_id: str | None) -> tuple[str, Conversation]:
        if conversation_id is None:
            return self._store.new_id(), self._store.start()
        conversation = await self._store.load(session_id, conversation_id)
        if conversation is None:
            raise ConversationNotFoundError
        return conversation_id, conversation

    async def _unstored(
        self, body: AssistantMessageRequest, text: RedactedText, reason: FallbackReason
    ) -> AssistantReply:
        """A fallback answer without conversation state (flag off or Redis unavailable)."""
        return await self._fallback_reply(
            body.conversation_id or self._store.new_id(), text.text, reason
        )

    async def _fallback_reply(
        self, conversation_id: str, text: str, reason: FallbackReason
    ) -> AssistantReply:
        message, products, notice = await keyword_fallback(self._registry, text, reason)
        return AssistantReply(
            conversation_id=conversation_id, mode="keyword_fallback", intent=None,
            message=message, products=products, comparison=None, notice=notice,
            fallback_reason=reason, budget_cents=None, suggestions=[],
        )  # fmt: skip

    async def _run(
        self,
        text: RedactedText,
        conversation: Conversation,
        runner: LlmRunner,
        tools: ToolGateway,
        budget_hint: int | None,
    ) -> TurnState:
        deps = TurnDeps(
            tools=tools, llm=runner, reference=self._reference,
            canary=self._components.canary, max_message_chars=self._limits.max_message_chars,
        )  # fmt: skip
        deadline = self._limits.request_timeout_seconds * TURN_DEADLINE_FACTOR
        try:
            async with asyncio.timeout(deadline):  # whole turn; each provider call has its own
                return await run_turn(
                    deps,
                    {
                        "text": text.text,
                        "card_detected": text.card,
                        "conversation": conversation,
                        "budget_hint": budget_hint,
                    },
                )
        except TimeoutError:
            raise AssistantDegraded("timeout", "turn_deadline") from None

    @staticmethod
    def _reply_from(conversation_id: str, state: TurnState) -> AssistantReply:
        comparison = state.get("comparison")
        return AssistantReply(
            conversation_id=conversation_id,
            mode=state["mode"],
            intent=state.get("intent_label"),
            message=state["message"],
            products=product_views(state.get("shown", []), state.get("reasons")),
            comparison=comparison_view(comparison) if comparison is not None else None,
            notice=" ".join(state.get("notices", [])) or None,
            fallback_reason=None,
            budget_cents=state.get("budget_cents"),
            suggestions=state.get("suggestions", [])[:4],
        )

    async def _remember(
        self,
        session_id: str,
        conversation_id: str,
        conversation: Conversation,
        text: RedactedText,
        reply: AssistantReply,
        state: TurnState,
    ) -> None:
        """Store the redacted exchange and what follow-ups refer to. Card-like input is never
        stored (the message is replaced by a placeholder)."""
        user = "[message withheld]" if text.card else text.text[:MAX_STORED_TEXT]
        conversation.remember(
            Exchange(user=user, assistant=reply.message[:MAX_STORED_TEXT]),
            self._limits.history_turns,
        )
        if reply.products:
            conversation.shown = [
                ShownRef(
                    product_id=p.product_id, slug=p.slug, name=p.name, price_cents=p.price_cents
                )
                for p in reply.products
            ]
        kind = state.get("kind")
        if reply.mode == "assistant" and kind is IntentKind.RECOMMEND:
            conversation.last_intent = StoredIntent(
                kind=kind,
                category=state.get("category"),
                budget_cents=state.get("budget_cents"),
                brands=state.get("brands", []),
                attributes=state.get("attributes", []),
            )
        try:
            await self._store.save(session_id, conversation_id, conversation)
        except RedisError:
            logger.warning("Assistant conversation could not be saved")

    async def _observed_unstored(
        self,
        body: AssistantMessageRequest,
        text: RedactedText,
        reason: FallbackReason,
        started: float,
        error_class: str | None = None,
    ) -> AssistantReply:
        reply = await self._unstored(body, text, reason)
        self._observe(reply, None, None, started, error_class)
        return reply

    def _observe(
        self,
        reply: AssistantReply,
        runner: LlmRunner | None,
        tools: ToolGateway | None,
        started: float,
        error_class: str | None = None,
    ) -> None:
        """Hand the turn's metadata to the observer; telemetry can never break a turn."""
        if self._observer is None:
            return
        meta = TurnMeta(
            mode=reply.mode,
            intent=reply.intent,
            fallback_reason=reply.fallback_reason,
            tool_calls=tools.calls if tools else 0,
            llm_calls=runner.calls if runner else 0,
            usage=runner.usage if runner else LlmUsage(),
            latency_ms=int((time.monotonic() - started) * 1000),
            provider=self._llm.provider,
            model=self._llm.model,
            conversation_id=reply.conversation_id,
            provider_ms=runner.provider_ms if runner else 0,
            error_class=error_class,
        )
        try:
            self._observer(meta)
        except Exception as error:  # telemetry must never break a reply; log the type only
            logger.warning("Assistant turn observer failed (%s)", type(error).__name__)
