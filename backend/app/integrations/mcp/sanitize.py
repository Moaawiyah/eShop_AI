"""Text sanitizer for untrusted tool output (ADR-0021 decision 7, NFR-AI-003).

Strips control, format (zero-width, bidirectional), surrogate, private-use and unassigned
characters, collapses whitespace, removes common prompt delimiter strings (chat template
tokens, role tags, code fences, `[INST]` and `<<SYS>>` markers, role prefixes) and caps the
length. It does not make text safe to obey: consumers still present it only as delimited data.
"""

from __future__ import annotations

import re
import unicodedata

_DROPPED = frozenset({"Cc", "Cf", "Cs", "Co", "Cn"})
_WHITESPACE = re.compile(r"\s+")
_DELIMITERS = re.compile(
    r"<\|[^|>]{0,40}\|>"  # <|im_start|>, <|endoftext|>
    r"|</?\s*[a-z_ -]{0,30}(?:system|assistant|user|human|tool|instruction|untrusted|data|prompt)"
    r"[a-z_ -]{0,30}[^>]{0,60}>"  # <system>, </untrusted_data>
    r"|\[/?\s*(?:INST|SYS|SYSTEM)\s*\]|<<\s*/?\s*SYS\s*>>"
    r"|`{3,}|~{3,}|-{3,}|={3,}|#{2,}|\*{3,}"
    r"|\b(?:BEGIN|END)[ _-](?:UNTRUSTED|SYSTEM|PROMPT|DATA|INSTRUCTIONS?)"
    r"(?:[ _-](?:DATA|PROMPT|INSTRUCTIONS?))?\b",
    re.IGNORECASE,
)
_ROLE_PREFIX = re.compile(r"^\s*(?:system|assistant|user|human|tool)\s*:\s*", re.IGNORECASE)
_PASSES = 5


def sanitize_text(value: str, max_length: int) -> str:
    """Clean `value` and cut it to at most `max_length` characters."""
    text = unicodedata.normalize("NFKC", value)
    text = "".join(" " if c.isspace() else c for c in text)
    text = "".join(c for c in text if unicodedata.category(c) not in _DROPPED)
    for _ in range(_PASSES):  # removal can splice a new delimiter together
        cleaned = _ROLE_PREFIX.sub("", _DELIMITERS.sub(" ", text))
        if cleaned == text:
            break
        text = cleaned
    text = _WHITESPACE.sub(" ", text).strip()
    return text[:max_length].rstrip()
