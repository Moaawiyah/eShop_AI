"""FastAPI wiring of the assistant: a service per request (it owns a database session)."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.core.settings import Settings
from app.database.session import SessionDep
from app.integrations.llm.port import LlmPort
from app.modules.ai.bootstrap import build_tool_registry
from app.modules.ai.components import AssistantComponents, AssistantLimits
from app.modules.ai.reference import CatalogFacts
from app.modules.ai.requester import Requester
from app.modules.ai.service import AssistantService, TurnObserver
from app.modules.ai.stream import CLEANUP_SECONDS
from app.modules.ai.stream_slots import StreamCaps, StreamSlots
from app.modules.auth.dependencies import CurrentSession
from app.modules.auth.errors import NotAuthenticatedError
from app.modules.catalog import CatalogService
from app.modules.catalog.listing import ProductListing
from app.platform.flags import Flag
from app.platform.rate_limit import RateLimiter, RateRules
from app.platform.rate_limit_http import client_ip

SLOT_MARGIN_SECONDS = 10


def get_assistant_service(request: Request, db: SessionDep) -> AssistantService:
    state = request.app.state
    settings: Settings = state.settings
    llm: LlmPort = state.integrations.llm
    components: AssistantComponents = state.assistant
    limiter: RateLimiter = state.rate_limiter
    rules: RateRules = state.rate_rules
    observer: TurnObserver | None = getattr(state, "assistant_observer", None)
    limits = AssistantLimits.from_settings(settings)
    caps = StreamCaps(
        limits.stream_max_per_session,
        limits.stream_max_per_ip,
        # The stream's lifetime, the bounded wait for a cancelled turn, and a margin.
        limits.stream_max_seconds + int(CLEANUP_SECONDS) + SLOT_MARGIN_SECONDS,
    )
    return AssistantService(
        limits=limits,
        enabled=state.flags.is_enabled(Flag.AI_ASSISTANT),
        components=components,
        limiter=limiter,
        rules=rules,
        llm=llm,
        registry=build_tool_registry(db, state.tool_audit),
        reference=CatalogFacts(CatalogService(db), ProductListing(db)),
        observer=observer,
        streaming=state.flags.is_enabled(Flag.AI_ASSISTANT_STREAMING),
        stream_slots=StreamSlots(state.redis.client, caps),
    )


def get_requester(request: Request, record: CurrentSession) -> Requester:
    """The caller (guests included): CSRF guarantees a session on every unsafe request."""
    if record is None:
        raise NotAuthenticatedError
    components: AssistantComponents = request.app.state.assistant
    return Requester.of(record.id_hash, client_ip(request), record.user_id, components.hasher)


AssistantServiceDep = Annotated[AssistantService, Depends(get_assistant_service)]
RequesterDep = Annotated[Requester, Depends(get_requester)]
