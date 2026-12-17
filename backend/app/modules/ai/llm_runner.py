"""The graph's access to the LLM port: limits applied, failures mapped, usage counted.

Every call passes the configured output-token cap and per-call timeout and goes through the
Gatekeeper-guarded port (budgets are reserved before the provider is reached). A failure
becomes `AssistantDegraded` with the public fallback reason; nothing here logs content.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel

from app.integrations.errors import IntegrationError, RateLimited, Timeout
from app.integrations.llm.errors import BudgetDenied, InvalidModelOutput
from app.integrations.llm.models import LlmMessage, LlmScope, LlmUsage
from app.integrations.llm.port import LlmPort
from app.modules.ai.errors import AssistantDegraded
from app.modules.ai.schemas import FallbackReason

BUDGET_REASON_PREFIXES = ("token_budget", "spend_budget")


@dataclass(slots=True)
class LlmRunner:
    llm: LlmPort
    scope: LlmScope
    max_output_tokens: int
    timeout_seconds: float
    usage: LlmUsage = field(default_factory=LlmUsage)
    calls: int = 0
    provider_ms: int = 0  # wall time spent in provider calls (telemetry, SHOP-070)

    async def structured[T: BaseModel](
        self, schema: type[T], system: str, messages: Sequence[LlmMessage]
    ) -> T:
        self.calls += 1
        started = time.monotonic()
        try:
            result = await self.llm.generate_structured(
                schema,
                system,
                messages,
                max_output_tokens=self.max_output_tokens,
                timeout=float(self.timeout_seconds),
                scope=self.scope,
            )
        except InvalidModelOutput as error:
            if error.usage is not None:
                self.usage += error.usage
            raise AssistantDegraded("invalid_output", "invalid_model_output") from None
        except BudgetDenied as error:
            reason: FallbackReason = (
                "budget_exhausted"
                if error.reason.startswith(BUDGET_REASON_PREFIXES)
                else "provider_unavailable"
            )
            raise AssistantDegraded(reason, error.reason[:60]) from None
        except Timeout:
            raise AssistantDegraded("timeout", "provider_timeout") from None
        except RateLimited:
            raise AssistantDegraded("rate_limited", "provider_rate_limited") from None
        except IntegrationError as error:
            raise AssistantDegraded("provider_unavailable", type(error).__name__) from None
        finally:
            self.provider_ms += int((time.monotonic() - started) * 1000)
        self.usage += result.usage
        return result.value
