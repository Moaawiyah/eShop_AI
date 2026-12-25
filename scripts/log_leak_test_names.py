"""Test identifiers of this repository, hidden from the generic detectors in runner output
(SHOP-082; AC-036).

A test runner prints names such as `test_sessions.py::test_a_long_descriptive_name`, which read like a
key followed by a long token. Only the exact names defined in the test sources are removed, only from
`pytest-console.log` and `unittest.log`, and only for the pattern detectors: the search for secret
values always sees the whole line, and parameter values, `test_x[value]`, are still scanned. An opaque
run in brackets (32 or more letters and digits) is also read next to the key words of the test name, so
`test_the_session_cookie[<token>]` is found although the name is removed.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TEST_ROOTS = ("backend/tests", "tests/ai", "scripts/tests")
RUNNER_LOGS = ("pytest-console.log", "unittest.log")
DEFINITION = re.compile(r"^\s*(?:async\s+)?def (test_\w+)|^class (Test\w*|\w+(?:Test|Tests|TestCase))\b", re.M)
# A whole word that is not being given a value (`test_token=...`, `test_token: ...`).
WORD = re.compile(r"(?<![\w])(\w+)(?![\w])(?![\"']?\s*(?:=|:(?!:)))")
PARAMETRIZED = re.compile(r"(\w+)(\[.*\])")
OPAQUE = re.compile(r"[A-Za-z0-9]{32,}")
KEY_WORDS = re.compile(
    r"password|passwd|secret|token|session|csrf|api_?key|authorization|cookie|credential", re.I
)


@lru_cache(maxsize=1)
def known_test_names() -> frozenset[str]:
    names: set[str] = set()
    for root in TEST_ROOTS:
        for path in (REPO / root).rglob("*.py"):
            if path.stem.startswith("test_"):
                names.add(path.stem)
            text = path.read_text(encoding="utf-8", errors="replace")
            names.update(a or b for a, b in DEFINITION.findall(text))
    return frozenset(names)


def generic_views(line: str) -> list[str]:
    """The texts the pattern detectors read for one line of runner output."""
    names = known_test_names()
    cleaned = WORD.sub(lambda m: " " if m[1] in names else m[0], line)
    parametrized = PARAMETRIZED.search(line)
    if not (parametrized and parametrized[1] in names and OPAQUE.search(parametrized[2])):
        return [cleaned]
    key = "_".join(KEY_WORDS.findall(parametrized[1]))
    return [cleaned, key + parametrized[2]] if key else [cleaned]
