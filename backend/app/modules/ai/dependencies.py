"""FastAPI wiring of the assistant: a service per request (it owns a database session)."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.core.settings import Settings
from app.database.session import SessionDep
from app.integrations.llm.port import LlmPort
from app.modules.ai.bootstrap import build_tool_registry
from app.modules.ai.components import AssistantComponents, AssistantLimits
from app.modules.ai.service import AssistantService, TurnObserver
from app.modules.auth.dependencies import CurrentSession
from app.modules.auth.errors import NotAuthenticatedError
from app.modules.catalog import CatalogService
from app.platform.flags import Flag
from app.platform.rate_limit import RateLimiter, RateRules


class CatalogAttributes:
    """Attribute keys of a category (own and inherited), from the public catalog service."""

    def __init__(self, catalog: CatalogService) -> None:
        self._catalog = catalog

    async def attribute_keys(self, category_slug: str) -> frozenset[str]:
        try:
            detail = await self._catalog.category(category_slug)
        except Exception:  # unknown category: no attribute filter applies
            return frozenset()
        return frozenset(a.key for a in detail.attributes)


def get_assistant_service(request: Request, db: SessionDep) -> AssistantService:
    state = request.app.state
    settings: Settings = state.settings
    llm: LlmPort = state.integrations.llm
    components: AssistantComponents = state.assistant
    limiter: RateLimiter = state.rate_limiter
    rules: RateRules = state.rate_rules
    observer: TurnObserver | None = getattr(state, "assistant_observer", None)
    return AssistantService(
        limits=AssistantLimits.from_settings(settings),
        enabled=state.flags.is_enabled(Flag.AI_ASSISTANT),
        components=components,
        limiter=limiter,
        rate_rule=rules.assistant,
        llm=llm,
        registry=build_tool_registry(db),
        reference=CatalogAttributes(CatalogService(db)),
        observer=observer,
    )


def session_hash(record: CurrentSession) -> str:
    """The caller's session (guests included): conversations are bound to it. CSRF guarantees
    one exists on every unsafe request; reads of other kinds are not offered."""
    if record is None:
        raise NotAuthenticatedError
    return record.id_hash


AssistantServiceDep = Annotated[AssistantService, Depends(get_assistant_service)]
SessionHash = Annotated[str, Depends(session_hash)]
