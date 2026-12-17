"""Policy registry built from typed settings (FR-PLAT-004).

The registry is immutable after start-up: no request input can add a provider or raise a
limit. Unknown providers have no policy and are denied by the Gatekeeper.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from app.core.settings import Settings
from app.core.settings_gatekeeper import FallbackKind, ProviderPolicy

Clock = Callable[[], float]  # seconds since the Unix epoch (UTC)


@dataclass(frozen=True, slots=True)
class TokenPrices:
    """Integer cents per million tokens (ADR-0020); 0 until the owner enters prices."""

    input_cents_per_mtok: int = 0
    output_cents_per_mtok: int = 0

    @property
    def known(self) -> bool:
        """Both prices are set (a real provider is never reserved at an unknown price)."""
        return self.input_cents_per_mtok > 0 and self.output_cents_per_mtok > 0

    def ceiling_cents(self, tokens: int) -> int:
        """Cost of `tokens` at the dearer of the two prices, rounded up: a safe estimate
        when the input/output split is unknown."""
        rate = max(self.input_cents_per_mtok, self.output_cents_per_mtok)
        return -(-max(0, tokens) * rate // 1_000_000)

    def cost_cents(self, input_tokens: int, output_tokens: int) -> int:
        """Cost rounded UP to whole cents (never under-reserves)."""
        micro = max(0, input_tokens) * self.input_cents_per_mtok
        micro += max(0, output_tokens) * self.output_cents_per_mtok
        return -(-micro // 1_000_000)


@dataclass(frozen=True, slots=True)
class TokenLimits:
    per_request: int
    per_session: int
    per_day: int
    fallback: FallbackKind
    real_provider_per_day: int = 0  # daily cap of every non-mock provider; 0 denies all
    real_provider_cents_per_day: int = 0  # estimated daily spending cap in cents; 0 denies all
    per_ip_per_hour: int = 0  # tokens per client address per hour (SHOP-067); 0 = no address cap
    per_turn: int = 0  # tokens all calls of one turn reserve together (SHOP-082); 0 = no cap


@dataclass(frozen=True, slots=True)
class PolicyRegistry:
    providers: Mapping[str, ProviderPolicy]

    @classmethod
    def from_settings(cls, settings: Settings) -> PolicyRegistry:
        """A provider is enabled only when its policy says so AND it is listed in
        `INTEGRATION_ENABLED_PROVIDERS` (two independent switches)."""
        listed = set(settings.integration_enabled_providers)
        return cls(
            {
                name: policy.model_copy(update={"enabled": policy.enabled and name in listed})
                for name, policy in settings.gatekeeper_providers.items()
            }
        )

    def get(self, provider: str) -> ProviderPolicy | None:
        return self.providers.get(provider.strip().lower())


@dataclass(frozen=True, slots=True)
class GatekeeperConfig:
    registry: PolicyRegistry
    external_sources_enabled: bool
    slot_ttl_seconds: int
    tokens: TokenLimits
    prices: TokenPrices = TokenPrices()
    external_llm_enabled: bool = False  # FEATURE_EXTERNAL_LLM, applies to `kind: llm` providers

    @classmethod
    def from_settings(cls, settings: Settings) -> GatekeeperConfig:
        return cls(
            registry=PolicyRegistry.from_settings(settings),
            external_sources_enabled=settings.feature_external_product_sources,
            slot_ttl_seconds=settings.gatekeeper_slot_ttl_seconds,
            tokens=TokenLimits(
                per_request=settings.ai_tokens_per_request,
                per_session=settings.ai_tokens_per_session,
                per_day=settings.ai_tokens_per_day,
                fallback=settings.ai_budget_fallback,
                real_provider_per_day=settings.ai_real_provider_tokens_per_day,
                real_provider_cents_per_day=settings.ai_real_provider_cents_per_day,
                per_ip_per_hour=settings.ai_tokens_per_ip_per_hour,
                per_turn=settings.effective_tokens_per_turn,
            ),
            prices=TokenPrices(
                settings.llm_price_input_cents_per_mtok, settings.llm_price_output_cents_per_mtok
            ),
            external_llm_enabled=settings.feature_external_llm,
        )
