"""Import and environment guards for the AI dependencies (ADR-0020, NFR-TST-002)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from app.platform.rate_limit import RateRules

BACKEND = Path(__file__).resolve().parents[2]
PROBE = """
import sys
from app.core.settings import Settings
from app.main import create_app
create_app(Settings(_env_file=None))
print("anthropic" in sys.modules)
"""


def test_langsmith_tracing_is_forced_off_in_tests() -> None:
    assert os.environ["LANGSMITH_TRACING"] == "false"
    assert os.environ["LANGCHAIN_TRACING_V2"] == "false"
    assert "LANGSMITH_API_KEY" not in os.environ
    assert "LANGCHAIN_API_KEY" not in os.environ


def test_importing_the_app_with_default_settings_never_imports_anthropic() -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LLM_", "FEATURE_"))}
    result = subprocess.run(  # noqa: S603 - fixed interpreter and script, no input
        [sys.executable, "-c", PROBE],
        cwd=BACKEND,
        env={**env, "PYTHONPATH": str(BACKEND)},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-500:]
    assert result.stdout.strip().splitlines()[-1] == "False"


def test_the_assistant_rate_rule_uses_the_configured_hourly_limit() -> None:
    from app.core.settings import Settings

    rule = RateRules.from_settings(Settings(_env_file=None)).assistant
    assert (rule.scope, rule.limit, rule.window_seconds, rule.backoff_max_seconds) == (
        "assistant",
        30,
        3600,
        0,
    )
    custom = RateRules.from_settings(
        Settings(_env_file=None, rate_limit_assistant_per_session_per_hour=7)
    )
    assert custom.assistant.limit == 7
