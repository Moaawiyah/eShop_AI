"""The reservation estimate is an upper bound for non-ASCII text too (SHOP-082).

Reference: a byte-level BPE tokenizer never needs more than one token per UTF-8 byte (rare code
points fall back to single bytes), and published ratios sit below that: CJK about 1 to 2 tokens
per character, emoji about 2 to 3 per code point (astral ones take 4 bytes),
accented Latin 1 to 2 per character. The floors below are the HIGH end of those ratios; the
estimate must be at least that, and for non-ASCII at least the byte count.
"""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from app.integrations.llm.models import LlmMessage
from app.integrations.llm.validation import estimate_input_tokens, estimate_text_tokens

CJK = "こんにちは世界、私はノートパソコンを探しています。予算は十万円です。" * 4
KOREAN = "안녕하세요 노트북을 찾고 있습니다" * 4
EMOJI = "💻🔥👍🏽👨‍👩‍👧‍👦🇯🇵" * 8
ACCENTS = "Ça va très bien, où trouver un ordinateur portable économique à Zürich ? " * 4
CYRILLIC = "Мне нужен ноутбук для работы и учёбы недорого" * 4
ASCII = "I need a laptop for video editing under $1,500 with 16 GB RAM and a 14 inch screen. " * 4


def code_points(text: str) -> int:
    return len(text)


@pytest.mark.parametrize(
    ("text", "tokens_per_char_ceiling"),
    [(CJK, 2.0), (KOREAN, 2.0), (EMOJI, 3.0), (ACCENTS, 1.0), (CYRILLIC, 1.5)],
)
def test_non_ascii_text_is_estimated_at_least_at_the_published_worst_ratio(
    text: str, tokens_per_char_ceiling: float
) -> None:
    non_ascii = sum(1 for c in text if ord(c) > 127)
    assert estimate_text_tokens(text) >= non_ascii * tokens_per_char_ceiling


@pytest.mark.parametrize("text", [CJK, KOREAN, EMOJI, ACCENTS, CYRILLIC])
def test_non_ascii_bytes_count_one_token_each(text: str) -> None:
    ascii_bytes = len(text.encode("ascii", "ignore"))
    non_ascii_bytes = len(text.encode()) - ascii_bytes
    assert estimate_text_tokens(text) >= non_ascii_bytes


def test_cjk_is_estimated_far_above_the_old_bytes_over_three_rule() -> None:
    old = len(CJK.encode()) // 3 + 1
    assert estimate_text_tokens(CJK) >= 3 * old - 3  # one token per byte, not per three bytes


def test_ascii_keeps_the_three_bytes_per_token_margin() -> None:
    assert estimate_text_tokens(ASCII) == -(-len(ASCII) // 3)
    assert estimate_text_tokens("") == 0


def test_a_lone_surrogate_does_not_raise() -> None:
    assert estimate_text_tokens("ab\ud800cd") >= 3


class Schema(BaseModel):
    note: str


def test_the_input_estimate_covers_system_messages_schema_and_overheads() -> None:
    system = "Reply in JSON. " + CJK
    messages = [LlmMessage(role="user", content=EMOJI), LlmMessage(role="user", content=ACCENTS)]
    estimate = estimate_input_tokens(system, messages, Schema)
    floor = (
        estimate_text_tokens(system) + estimate_text_tokens(EMOJI) + estimate_text_tokens(ACCENTS)
    )
    assert estimate > floor
    assert estimate_input_tokens(system, messages, None) < estimate
