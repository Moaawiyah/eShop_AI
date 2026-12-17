"""Runtime guard against LangSmith/LangChain tracing (ADR-0020, SECURITY T-10).

Tracing would ship prompts, product text and tool results to a third party. The guard runs in
`Settings` validation, which every entry point (API app, worker, `app.mcp_server`) goes through, so
a process with tracing configured refuses to start. Messages name the variable, never its value.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

TRACING_FLAG_VARIABLES = ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING")
TRACING_CREDENTIAL_VARIABLES = (
    "LANGSMITH_API_KEY",
    "LANGCHAIN_API_KEY",
    "LANGSMITH_ENDPOINT",
    "LANGCHAIN_ENDPOINT",
)
_OFF_VALUES = frozenset({"", "0", "false", "no", "off"})


def tracing_problems(environ: Mapping[str, str] | None = None) -> list[str]:
    """Names of tracing variables that are on (flags) or non-empty (keys, endpoints)."""
    env = os.environ if environ is None else environ
    flags = [n for n in TRACING_FLAG_VARIABLES if env.get(n, "").strip().lower() not in _OFF_VALUES]
    others = [n for n in TRACING_CREDENTIAL_VARIABLES if env.get(n, "").strip()]
    return [*flags, *others]


def assert_tracing_disabled(environ: Mapping[str, str] | None = None) -> None:
    """Raise `ValueError` naming every offending variable (never a value)."""
    problems = tracing_problems(environ)
    if problems:
        raise ValueError(
            "LangSmith/LangChain tracing must stay disabled (ADR-0020); unset: "
            + ", ".join(problems)
        )
