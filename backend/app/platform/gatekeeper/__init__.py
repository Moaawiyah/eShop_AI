"""Gatekeeper (SHOP-054, FR-PLAT-004): outbound quotas, AI token budgets, fallbacks."""

from app.platform.gatekeeper.budget import TokenScope
from app.platform.gatekeeper.fallback import FallbackKind, FallbackUnavailableError, apply_fallback
from app.platform.gatekeeper.gatekeeper import Gatekeeper
from app.platform.gatekeeper.inbound import InboundLimits
from app.platform.gatekeeper.policy import GatekeeperConfig, PolicyRegistry, TokenLimits

__all__ = [
    "FallbackKind",
    "FallbackUnavailableError",
    "Gatekeeper",
    "GatekeeperConfig",
    "InboundLimits",
    "PolicyRegistry",
    "TokenLimits",
    "TokenScope",
    "apply_fallback",
]
