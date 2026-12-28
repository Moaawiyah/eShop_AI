"""What must never be in the metrics (condition 6 of the owner, docs/SECURITY.md 16.1), and how it is searched for in a real answer."""

from __future__ import annotations

import re

MARK = "quokka"
# One example of each kind. The proof adds it to the real answer, and the search has to find it.
PLANTED = {"address": "somebody@example.com", "UUID": "c0ffee1a-0b2c-4d3e-8f4a-5b6c7d8e9fab", "token": "kJd-xQmZpTnWcRbYvLsHgA"}
UUID = re.compile(r"[0-9a-f]{8}(-?[0-9a-f]{4}){3}-?[0-9a-f]{12}", re.I)


def random_looking(value: str) -> bool:
    """An ID, a key or a token: a UUID with or without hyphens, a long number, long hexadecimal text, or 16 and more characters in
    a row that mix capital and small letters (base64) or are all capital letters or digits (base32). Fixed words and routes are none of these."""
    runs = re.findall(r"[\w+/=-]{16,}", value)
    return bool(
        UUID.search(value)
        or re.search(r"\d{5}|[0-9a-f]{16}", value)
        or any(re.search("[a-z]", run) and re.search("[A-Z]", run) for run in runs)
        or re.search(r"[A-Z\d]{16}", value)
    )


def unusual(text: str) -> list[str]:
    """Label values that look like an address, a question or an ID instead of a fixed word or a route template."""
    values = set(re.findall(r'="((?:[^"\\]|\\.)*)"', text))
    return [value for value in values if not re.fullmatch(r"[\w./{}+ -]{1,80}", value) or random_looking(value)]


def private(text: str, known: list[str]) -> dict[str, int]:
    """How much there is of what must never be in an answer. Counts only: a finding is not shown."""
    return {"marker": text.lower().count(MARK), "Secret": sum(text.count(value) for value in known), "address or ID": len(unusual(text))}
