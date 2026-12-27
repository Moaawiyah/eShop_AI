"""The one choke point around every provider call (ADR-0020 decision 4, ADR-0022 section 6).

Per provider call, in this order:
1. real providers: `Gatekeeper.check(provider, "generate")` (quota and concurrency slot);
2. `reserve_tokens` (tokens, and cents for a real provider) atomically, before any request;
3. the provider call under an `asyncio` timeout;
4. settle both reservations to the billable usage (`_billable`): the reported usage, except that
   a real provider reporting zero input or zero output is settled to the whole reservation.
Any error, timeout or cancellation releases the reservations and the slot (shielded), so a
denial or failure leaves no budget held and a denial makes ZERO provider requests.
Structured output is validated here: one retry with a fixed correction notice, then
`InvalidModelOutput`. Each attempt is a separate, separately budgeted provider call.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Sequence
from typing import TYPE_CHECKING, Protocol

from pydantic import BaseModel

from app.integrations.errors import InvalidRequest, Timeout
from app.integrations.llm.errors import BudgetDenied, Charge, InvalidModelOutput, charge_of
from app.integrations.llm.models import (
    LlmMessage,
    LlmOutcome,
    LlmRequest,
    LlmResult,
    LlmScope,
    LlmTextResult,
    LlmUsage,
    RawCompletion,
)
from app.integrations.llm.port import LlmProvider
from app.integrations.llm.telemetry import observed_call
from app.integrations.llm.validation import RETRY_NOTICE, estimate_input_tokens, parse_structured
from app.platform.gatekeeper.budget import TokenScope
from app.platform.outbound_policy import Decision

if TYPE_CHECKING:
    from app.platform.gatekeeper.reservation import TokenReservation

OPERATION = "generate"


class LlmGate(Protocol):
    """The Gatekeeper surface used here (`app.platform.gatekeeper.Gatekeeper` satisfies it)."""

    def cost_cents(self, input_tokens: int, output_tokens: int) -> int: ...

    def reserved_cents(self, scope: TokenScope, estimated: int, cents: int = 0) -> int | None: ...

    async def check(self, provider: str, operation: str, cost: int = 1) -> Decision: ...

    async def record(
        self, provider: str, operation: str, cost: int, *, success: bool, slot: str | None = None
    ) -> None: ...

    async def reserve_tokens(
        self, scope: TokenScope, estimated: int, *, cents: int = 0
    ) -> TokenReservation: ...


def _denied(provider: str, decision: Decision) -> BudgetDenied:
    return BudgetDenied(
        f"{provider}.{OPERATION} denied: {decision.reason}",
        provider=provider,
        operation=OPERATION,
        reason=decision.reason,
        retry_after=decision.retry_after_seconds,
        fallback=decision.fallback,
    )


class GatekeptLlm:
    """`LlmPort` over any `LlmProvider` with budgets, timeouts and output validation."""

    def __init__(self, provider: LlmProvider, gate: LlmGate) -> None:
        self._provider = provider
        self._gate = gate
        self.provider = provider.name
        self.model = provider.model

    def __repr__(self) -> str:
        return f"GatekeptLlm(provider={self.provider!r}, model={self.model!r})"

    async def aclose(self) -> None:
        await self._provider.aclose()

    async def generate_structured[T: BaseModel](
        self,
        schema: type[T],
        system: str,
        messages: Sequence[LlmMessage],
        *,
        max_output_tokens: int,
        timeout: float,  # noqa: ASYNC109 - enforced with asyncio.timeout
        scope: LlmScope,
    ) -> LlmResult[T]:
        usage = LlmUsage()
        for attempt in (1, 2):
            notice = RETRY_NOTICE if attempt == 2 else ""
            completion = await self._call(
                LlmRequest(system + notice, tuple(messages), max_output_tokens, timeout, schema),
                scope,
            )
            usage += completion.usage
            try:
                value = parse_structured(schema, completion.text)
            except InvalidModelOutput as invalid:
                if attempt == 2:
                    invalid.usage = usage  # every attempt was settled to its own usage
                    raise
                continue
            outcome = LlmOutcome.OK if attempt == 1 else LlmOutcome.RETRIED
            return LlmResult(value, usage, outcome, self.provider, self.model)
        raise AssertionError("unreachable")  # pragma: no cover

    async def generate_text(
        self,
        system: str,
        messages: Sequence[LlmMessage],
        *,
        max_output_tokens: int,
        timeout: float,  # noqa: ASYNC109 - enforced with asyncio.timeout
        scope: LlmScope,
    ) -> LlmTextResult:
        request = LlmRequest(system, tuple(messages), max_output_tokens, timeout)
        completion = await self._call(request, scope)
        return LlmTextResult(
            completion.text, completion.usage, LlmOutcome.OK, self.provider, self.model
        )

    async def _call(self, request: LlmRequest, scope: LlmScope) -> RawCompletion:
        if not request.messages or request.messages[-1].role != "user":
            raise InvalidRequest("the last message must be a user message", provider=self.provider)
        name = self.provider
        slot: str | None = None
        succeeded = False
        if self._provider.is_real:
            decision = await self._gate.check(name, OPERATION)
            if not decision.allowed:
                raise _denied(name, decision)
            slot = decision.slot
        try:
            estimated_in = estimate_input_tokens(request.system, request.messages, request.schema)
            cents = (
                self._gate.cost_cents(estimated_in, request.max_output_tokens)
                if self._provider.is_real
                else 0
            )
            token_scope = TokenScope(name, scope.session_id, scope.client_key, scope.turn_id)
            reserved = estimated_in + request.max_output_tokens
            reservation = await self._reserve(token_scope, reserved, cents)
            async with reservation:
                if not reservation.decision.allowed:
                    raise _denied(name, reservation.decision)
                try:
                    with observed_call(name, self.model) as call:
                        completion = await self._timed(request)
                        call.usage = completion.usage
                except BaseException as error:
                    held = self._gate.reserved_cents(token_scope, reserved, cents) or cents
                    await self._charge_failure(reservation, error, reserved, held)
                    raise
                await reservation.settle(
                    *self._billable(completion.usage, tokens=reserved, cents=cents)
                )
                succeeded = True
                return completion
        finally:
            if slot is not None:
                await asyncio.shield(
                    self._gate.record(name, OPERATION, 1, success=succeeded, slot=slot)
                )

    def _billable(self, usage: LlmUsage, *, tokens: int, cents: int) -> tuple[int, int]:
        """`(tokens, cents)` to settle for a reported usage. The mock keeps its own accounting.
        A real provider is settled to what it reports, except that a response
        reporting zero input or zero output (a missing or tampered usage block, which every
        normal answer or refusal contradicts) is settled to the whole reservation, so a response
        can never refund what it consumed. The estimate is deliberately pessimistic (three bytes
        per token plus fixed overheads), so it is applied as a floor only for such responses and
        not to every call, which would charge every request roughly its reservation."""
        if not self._provider.is_real:
            return usage.total, 0
        if usage.input_total == 0 or usage.output_tokens == 0:
            return tokens, cents
        return usage.total, self._gate.cost_cents(usage.input_total, usage.output_tokens)

    async def _charge_failure(
        self,
        reservation: TokenReservation,
        error: BaseException,
        tokens: int,
        cents: int,
    ) -> None:
        """Fail closed: a call that may have reached the provider is charged (its reported
        usage, else the reserved estimate); only a call that never left is released."""
        if isinstance(error, asyncio.CancelledError | Timeout):
            charge, usage = Charge.ESTIMATE, None
        else:
            charge, usage = charge_of(error)
        if charge is Charge.USAGE and usage is not None:
            task = reservation.settle(*self._billable(usage, tokens=tokens, cents=cents))
        elif charge is Charge.ESTIMATE:
            task = reservation.settle(tokens, cents)
        else:
            return  # the reservation guard releases it
        await asyncio.shield(task)

    async def _reserve(self, scope: TokenScope, tokens: int, cents: int) -> TokenReservation:
        """Reserve; if cancelled mid-flight, still release what the Gatekeeper granted."""
        task = asyncio.ensure_future(self._gate.reserve_tokens(scope, tokens, cents=cents))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            with contextlib.suppress(Exception):  # the reservation call itself failed: nothing held
                reservation = await task
                await reservation.release()
            raise

    async def _timed(self, request: LlmRequest) -> RawCompletion:
        try:
            async with asyncio.timeout(request.timeout):
                return await self._provider.complete(request)
        except TimeoutError:
            raise Timeout(
                f"{self.provider}.{OPERATION} timed out",
                provider=self.provider,
                operation=OPERATION,
            ) from None
