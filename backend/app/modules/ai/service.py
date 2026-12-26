"""One assistant turn, end to end (SHOP-067): limits, state, graph, degradation.

Order of checks for a message: configured length (422), the per-session rate limit (429 with
`Retry-After`), the feature flag (off: keyword fallback, never 503), the conversation (404 when
unknown, expired or another session's), then the graph. Any failure of the AI path (provider
denied or down, timeout, invalid output after the retry, tool-call cap, a failed catalog call,
Redis partly failing) ends in the keyword fallback with a notice; the storefront never depends on
this endpoint. (With Redis fully down the session check already answered 503.)
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

from redis.exceptions import RedisError

from app.core.redaction import RedactedText, redact_text
from app.integrations.llm.models import LlmScope, LlmUsage
from app.integrations.llm.port import LlmPort
from app.integrations.mcp import Caller, ToolRegistry, TurnCounter, sanitize_text
from app.modules.ai.budget import Budget, read_budget
from app.modules.ai.components import AssistantComponents, AssistantLimits
from app.modules.ai.errors import (
    AssistantDegraded,
    AssistantUnavailableError,
    ConversationNotFoundError,
    MessageTooLongError,
)
from app.modules.ai.fallback import MAX_SEARCHES, keyword_fallback
from app.modules.ai.gateway import CatalogReference, ToolGateway
from app.modules.ai.graph import run_turn
from app.modules.ai.intent import IntentKind
from app.modules.ai.llm_runner import LlmRunner
from app.modules.ai.progress import TurnProgress
from app.modules.ai.refusal import RefusalReason
from app.modules.ai.reply import comparison_view, product_views, refusal_reply
from app.modules.ai.requester import Requester
from app.modules.ai.schemas import AssistantMessageRequest, AssistantReply, FallbackReason
from app.modules.ai.state import (
    MAX_STORED_TEXT,
    Conversation,
    Exchange,
    ShownRef,
    TurnDelta,
)
from app.modules.ai.stream import StreamSettings
from app.modules.ai.stream_slots import StreamSlot, StreamSlots
from app.modules.ai.turn import TurnDeps, TurnState, stored_intent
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
    # Additive (SHOP-071): `outcome` overrides the one derived from `mode` ("cancelled",
    # "error"); `streamed` marks a turn answered over SSE.
    outcome: str | None = None
    streamed: bool = False


@dataclass(frozen=True, slots=True)
class Admitted:
    """A message that passed every pre-flight check (length, rate limits, conversation). Built
    by `admit`; `conversation` is None when the turn is answered without the AI path (flag off
    or Redis down), `reason` and `error_class` then say why."""

    conversation_id: str
    conversation: Conversation | None
    text: RedactedText
    budget_hint: Budget | None
    started: float
    reason: FallbackReason | None = None
    error_class: str | None = None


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
        streaming: bool = False,
        stream_slots: StreamSlots | None = None,
    ) -> None:
        self._stream_slots = stream_slots
        self.streaming = streaming  # the public `ai_assistant_streaming` flag (SHOP-071)
        self._limits, self._enabled, self._components = limits, enabled, components
        self._limiter, self._rules = limiter, rules
        self._llm, self._registry, self._reference = llm, registry, reference
        self._observer = observer
        self._store = components.conversations

    async def reset(
        self, who: Requester, conversation_id: str, *, rate_limited: bool = False
    ) -> None:
        """Forget a conversation. 404 when it is unknown or not this session's (identical for
        both); 503 "try again" when the store is unavailable. With `rate_limited` the request
        is charged to the session and IP assistant limits like a message (no probing for free)."""
        try:
            if rate_limited:
                await enforce(
                    self._limiter,
                    [
                        (self._rules.assistant, who.rate_session),
                        (self._rules.assistant_ip, who.rate_ip),
                    ],
                    route=CONVERSATION_ROUTE,
                )
            deleted = await self._store.delete(who.session_id, conversation_id)
        except RedisError:
            raise AssistantUnavailableError from None
        if not deleted:
            raise ConversationNotFoundError

    def stream_settings(self) -> StreamSettings:
        limits = self._limits
        return StreamSettings(
            max_seconds=limits.stream_max_seconds,
            heartbeat_seconds=limits.stream_heartbeat_seconds,
            pacing_seconds=limits.stream_pacing_ms / 1000,
        )

    async def acquire_stream_slot(self, who: Requester) -> StreamSlot | None:
        """Take a concurrent-stream slot for this session and address (429 when over the cap).
        Taken before `admit`, so a refused stream charges nothing else."""
        if self._stream_slots is None:
            return None
        return await self._stream_slots.acquire(who.budget_key, who.ip_key)

    async def send(self, body: AssistantMessageRequest, who: Requester) -> AssistantReply:
        return await self.complete(await self.admit(body, who), who)

    async def admit(self, body: AssistantMessageRequest, who: Requester) -> Admitted:
        """Every check that precedes the turn, shared by the JSON and the streamed route (so a
        streamed turn consumes exactly the limits of a plain one): configured length (422), the
        rate limits (429), the flag and the conversation (404). Raises the HTTP problems."""
        session_id = who.session_id
        if len(body.message) > self._limits.max_message_chars:
            raise MessageTooLongError(self._limits.max_message_chars)
        started = time.monotonic()
        cleaned = sanitize_text(body.message, self._limits.max_message_chars)
        budget_hint = read_budget(cleaned)  # before redaction can alter any digits
        text = redact_text(cleaned)
        unstored = body.conversation_id or self._store.new_id()
        try:
            # Staged: the global ceiling is only charged by requests the narrower rules
            # allowed, so one flooding client cannot exhaust it for everyone.
            await enforce(
                self._limiter,
                [
                    (self._rules.assistant, who.rate_session),
                    (self._rules.assistant_ip, who.rate_ip),
                ],
                route=ROUTE,
            )
            await enforce(self._limiter, [(self._rules.assistant_global, "all")], route=ROUTE)
            if not self._enabled:
                return Admitted(unstored, None, text, budget_hint, started, "ai_disabled")
            conversation_id, conversation = await self._open(session_id, body.conversation_id)
        except RedisError:  # Redis down: no rate limit, no state; keyword search still works
            return Admitted(
                unstored, None, text, budget_hint, started, "provider_unavailable", "RedisError"
            )
        return Admitted(conversation_id, conversation, text, budget_hint, started)

    async def complete(
        self, admitted: Admitted, who: Requester, *, progress: TurnProgress | None = None
    ) -> AssistantReply:
        """Run an admitted turn. `progress` (streamed turns) receives stage labels only.
        Cancellation (client left, stream deadline) stores nothing unless the turn had already
        finished, records one `cancelled` telemetry event and propagates; the Gatekeeper
        reservation of a provider call in flight is settled by `GatekeptLlm`."""
        streamed = progress is not None
        conversation = admitted.conversation
        scope = LlmScope(who.budget_key, who.ip_key, turn_id=secrets.token_hex(12))
        runner = LlmRunner(
            self._llm, scope, self._limits.max_output_tokens, self._limits.request_timeout_seconds
        )
        tools = ToolGateway(
            self._registry, Caller.anonymous(), TurnCounter(self._limits.max_tool_calls)
        )
        try:
            if conversation is None:  # flag off or Redis down: keyword search, nothing stored
                reply = await self._unstored_reply(admitted, tools, who)
                error_class = admitted.error_class
            else:
                reply, state, error_class = await self._answer(
                    admitted, conversation, runner, tools, progress
                )
                # A finished turn is stored whole, even if the client leaves at this moment.
                await asyncio.shield(
                    self._remember(who.session_id, admitted, conversation, reply, state)
                )
        except asyncio.CancelledError:
            reason = progress.cancel_reason if progress else "cancelled"
            self._observe(admitted, None, runner, tools, reason, streamed, outcome="cancelled")
            raise
        except Exception as error:  # not even the keyword fallback worked: one event, then 500
            self._observe(
                admitted, None, runner, tools, type(error).__name__, streamed, outcome="error"
            )
            raise
        self._observe(admitted, reply, runner, tools, error_class, streamed)
        return reply

    async def _unstored_reply(
        self, admitted: Admitted, tools: ToolGateway, who: Requester
    ) -> AssistantReply:
        """The keyword answer when the assistant is off or Redis is down. Redis down is the
        degraded mode: bounded per process (`DegradedGuard`: refused at once above the
        concurrency or the rate bound, one search at most)."""
        reason = admitted.reason or "ai_disabled"
        if admitted.error_class != "RedisError":
            return await self._fallback_reply(
                admitted.conversation_id, admitted.text, reason, tools
            )
        async with self._components.degraded.search(who.rate_ip):
            return await self._fallback_reply(
                admitted.conversation_id, admitted.text, reason, tools, max_searches=1
            )

    async def _answer(
        self,
        admitted: Admitted,
        conversation: Conversation,
        runner: LlmRunner,
        tools: ToolGateway,
        progress: TurnProgress | None,
    ) -> tuple[AssistantReply, TurnState, str | None]:
        """The graph's reply, or the keyword fallback when the AI path fails."""
        conversation_id, text = admitted.conversation_id, admitted.text
        state: TurnState = {}
        try:
            state = await self._run(admitted, conversation, runner, tools, progress)
            return self._reply_from(conversation_id, state), state, None
        except AssistantDegraded as signal:
            return (
                await self._fallback_reply(conversation_id, text, signal.reason, tools),
                state,
                signal.code,
            )
        except Exception as error:  # an AI-path bug must not become a 500 for the shopper
            logger.warning("Assistant turn failed (%s)", type(error).__name__)
            reply = await self._fallback_reply(conversation_id, text, "provider_unavailable", tools)
            return reply, state, type(error).__name__

    async def _open(self, session_id: str, conversation_id: str | None) -> tuple[str, Conversation]:
        if conversation_id is None:
            return self._store.new_id(), self._store.start()
        conversation = await self._store.load(session_id, conversation_id)
        if conversation is None:
            raise ConversationNotFoundError
        return conversation_id, conversation

    async def _fallback_reply(
        self,
        conversation_id: str,
        text: RedactedText,
        reason: FallbackReason,
        tools: ToolGateway,
        *,
        max_searches: int = MAX_SEARCHES,
    ) -> AssistantReply:
        """Keyword search under the turn's own tool counter (shared with the graph). With Redis
        failing (`max_searches=1`) the open-failing path costs at most one catalog search.
        A message with a secret or a card number is refused instead: nothing is searched, and the
        reply carries no search link with the typed text."""
        if text.card or text.secret:
            refused = RefusalReason.CARD_NUMBER if text.card else RefusalReason.SECRET
            return refusal_reply(conversation_id, refused)
        message, products, notice = await keyword_fallback(
            tools, text.text, reason, max_searches=max_searches
        )
        return AssistantReply(
            conversation_id=conversation_id, mode="keyword_fallback", intent=None,
            message=message, products=products, comparison=None, notice=notice,
            fallback_reason=reason, budget_cents=None, min_budget_cents=None, suggestions=[],
        )  # fmt: skip

    async def _run(
        self,
        admitted: Admitted,
        conversation: Conversation,
        runner: LlmRunner,
        tools: ToolGateway,
        progress: TurnProgress | None,
    ) -> TurnState:
        text = admitted.text
        deps = TurnDeps(
            tools=tools, llm=runner, reference=self._reference,
            canary=self._components.canary, max_message_chars=self._limits.max_message_chars,
            progress=progress,
        )  # fmt: skip
        deadline = self._limits.request_timeout_seconds * TURN_DEADLINE_FACTOR
        try:
            async with asyncio.timeout(deadline):  # whole turn; each provider call has its own
                return await run_turn(
                    deps,
                    {
                        "text": text.text,
                        "card_detected": text.card,
                        "secret_detected": text.secret,
                        "private_detected": self._withheld(text),
                        "conversation": conversation,
                        "budget_hint": admitted.budget_hint,
                    },
                )
        except TimeoutError:
            raise AssistantDegraded("timeout", "turn_deadline") from None

    def _withheld(self, text: RedactedText) -> bool:
        """Strict privacy mode: a message with residual personal-data signals is neither sent
        to a model nor stored (the turn is refused before any provider call)."""
        return self._limits.privacy_strict and text.residual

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
            budget_cents=None if state.get("question") else state.get("budget_cents"),
            min_budget_cents=None if state.get("question") else state.get("min_budget_cents"),
            suggestions=state.get("suggestions", [])[:4],
        )

    async def _remember(
        self,
        session_id: str,
        admitted: Admitted,
        conversation: Conversation,
        reply: AssistantReply,
        state: TurnState,
    ) -> None:
        """Store the redacted exchange and what follow-ups refer to, merged into the latest
        stored state so a parallel turn's exchange is kept (SHOP-082). A refused message and one
        with a card number or a secret are never stored (a placeholder takes their place), so
        they are never replayed to a provider. `ConversationBusyError` (409) when
        the merge keeps losing races; a store failure only loses history, never the reply."""
        conversation_id, text = admitted.conversation_id, admitted.text
        sensitive = text.card or text.secret or self._withheld(text)
        withheld = sensitive or reply.mode == "refusal"
        user = "[message withheld]" if withheld else text.text[:MAX_STORED_TEXT]
        shown = [
            ShownRef(product_id=p.product_id, slug=p.slug, name=p.name, price_cents=p.price_cents)
            for p in reply.products
        ]
        kind = state.get("kind")
        intent = None
        if reply.mode in ("assistant", "no_match") and kind is IntentKind.RECOMMEND:
            intent = stored_intent(kind, state)
        delta = TurnDelta(
            Exchange(user=user, assistant=reply.message[:MAX_STORED_TEXT]),
            self._limits.history_turns,
            shown=shown or None,
            last_intent=intent,
        )
        try:
            if not await self._store.commit(session_id, conversation_id, conversation, delta):
                logger.info("Assistant conversation was reset during the turn; not stored")
        except RedisError:
            logger.warning("Assistant conversation could not be saved")

    def _observe(
        self,
        admitted: Admitted,
        reply: AssistantReply | None,
        runner: LlmRunner | None,
        tools: ToolGateway | None,
        error_class: str | None,
        streamed: bool,
        outcome: str | None = None,
    ) -> None:
        """Hand the turn's metadata to the observer (`reply` is None when no reply was
        produced); telemetry can never break a turn."""
        if self._observer is None:
            return
        meta = TurnMeta(
            mode=reply.mode if reply else outcome or "error",
            intent=reply.intent if reply else None,
            fallback_reason=reply.fallback_reason if reply else None,
            tool_calls=tools.calls if tools else 0,
            llm_calls=runner.calls if runner else 0,
            usage=runner.usage if runner else LlmUsage(),
            latency_ms=int((time.monotonic() - admitted.started) * 1000),
            provider=self._llm.provider,
            model=self._llm.model,
            conversation_id=admitted.conversation_id,
            provider_ms=runner.provider_ms if runner else 0,
            error_class=error_class or (tools.failure if tools else None),
            outcome=outcome,
            streamed=streamed,
        )
        try:
            self._observer(meta)
        except Exception as error:  # telemetry must never break a reply; log the type only
            logger.warning("Assistant turn observer failed (%s)", type(error).__name__)
