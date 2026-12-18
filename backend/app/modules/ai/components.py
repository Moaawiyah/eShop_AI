"""Long-lived assistant components created by the composition root, and per-turn limits."""

from __future__ import annotations

from dataclasses import dataclass

from app.core.settings import Settings
from app.database.redis import RedisStore
from app.modules.ai.degraded import DegradedGuard
from app.modules.ai.keys import KeyHasher
from app.modules.ai.prompts import CANARY
from app.modules.ai.state import Clock, ConversationLimits, ConversationStore
from app.modules.auth.sessions import utc_now


@dataclass(frozen=True, slots=True)
class AssistantLimits:
    """Every limit is a setting validated at start-up (NFR-AI-017) and enforced per request."""

    max_message_chars: int
    max_tool_calls: int
    history_turns: int
    request_timeout_seconds: int
    max_output_tokens: int
    privacy_strict: bool = False
    stream_max_seconds: int = 150
    stream_heartbeat_seconds: int = 15
    stream_pacing_ms: int = 20
    stream_max_per_session: int = 2
    stream_max_per_ip: int = 4

    @classmethod
    def from_settings(cls, settings: Settings) -> AssistantLimits:
        return cls(
            max_message_chars=settings.ai_max_message_chars,
            max_tool_calls=settings.ai_max_tool_calls_per_turn,
            history_turns=settings.ai_history_turns,
            request_timeout_seconds=settings.ai_request_timeout_seconds,
            max_output_tokens=settings.ai_max_output_tokens,
            privacy_strict=settings.ai_privacy_strict,
            stream_max_seconds=settings.ai_stream_max_seconds,
            stream_heartbeat_seconds=settings.ai_stream_heartbeat_seconds,
            stream_pacing_ms=settings.ai_stream_pacing_ms,
            stream_max_per_session=settings.ai_stream_max_per_session,
            stream_max_per_ip=settings.ai_stream_max_per_ip,
        )


@dataclass(frozen=True, slots=True)
class AssistantComponents:
    conversations: ConversationStore
    canary: str  # the marker placed in every system prompt; its appearance in output is a leak
    hasher: KeyHasher  # HMAC for every identity-derived key (`AI_KEY_SALT`)
    degraded: DegradedGuard  # per-process bounds on keyword searches while Redis is down


def build_assistant_components(
    settings: Settings, redis: RedisStore, *, clock: Clock = utc_now
) -> AssistantComponents:
    limits = ConversationLimits(
        settings.ai_conversation_idle_ttl_seconds, settings.ai_conversation_max_age_seconds
    )
    hasher = KeyHasher.from_settings(settings)
    return AssistantComponents(
        conversations=ConversationStore(redis, limits, hasher, clock),
        canary=CANARY,
        hasher=hasher,
        degraded=DegradedGuard(
            settings.ai_degraded_max_concurrency,
            settings.ai_degraded_rate_per_second,
            settings.ai_degraded_burst,
            per_client_per_minute=settings.ai_degraded_per_ip_per_minute,
        ),
    )
