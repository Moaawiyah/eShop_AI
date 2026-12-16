"""Sign-out hook: the assistant forgets a session's conversations (ADR-0022 decision 1)."""

from __future__ import annotations

import logging

from app.modules.ai.state import ConversationStore
from app.modules.auth.hooks import SessionEndHook

logger = logging.getLogger(__name__)


def conversation_eraser(store: ConversationStore) -> SessionEndHook:
    """Best effort: a failure is logged without content and never blocks sign-out (the
    conversations still expire with their TTL)."""

    async def erase(session_id_hash: str) -> None:
        try:
            await store.delete_all(session_id_hash)
        except Exception as error:
            logger.warning("Assistant conversation cleanup failed (%s)", type(error).__name__)

    return erase
