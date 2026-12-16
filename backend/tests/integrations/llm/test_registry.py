"""`build_llm`, default wiring, the lazy SDK import and key redaction (ADR-0020, NFR-COST-006)."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from app.bootstrap_integrations import Integrations
from app.core.settings import Settings
from app.integrations.llm.errors import InvalidModelOutput, LlmConfigurationError
from app.integrations.llm.gatekept import GatekeptLlm
from app.integrations.llm.mock import MockLlm
from app.integrations.registry import build_llm
from app.main import create_app
from tests.integrations.llm.support import (
    FAKE_KEY,
    SCOPE,
    USER,
    FakeGate,
    Reply,
    Wire,
    reply_with,
)
from tests.unit.test_llm_settings import real_provider

pytestmark = pytest.mark.anyio
BACKEND = Path(__file__).resolve().parents[3]
MakeSettings = Callable[..., Settings]


def test_default_settings_build_the_mock_behind_the_wrapper(make_settings: MakeSettings) -> None:
    llm = build_llm(make_settings(), gate=FakeGate())
    assert isinstance(llm, GatekeptLlm)
    assert (llm.provider, llm.model) == ("mock", "mock-1")
    assert isinstance(llm._provider, MockLlm)


async def test_the_application_wires_the_mock_llm_by_default(make_settings: MakeSettings) -> None:
    app = create_app(make_settings(app_env="test"))
    integrations: Integrations = app.state.integrations
    assert integrations.llm.provider == "mock"
    async with app.router.lifespan_context(app):
        pass


def test_anthropic_is_not_imported_by_default() -> None:
    """In a fresh interpreter: importing the app and building the default LLM never loads it."""
    code = (
        "import sys, types\n"
        "import app.main, app.bootstrap_integrations\n"
        "from app.integrations.registry import build_llm\n"
        "llm = build_llm(types.SimpleNamespace(llm_provider='mock'), gate=object())\n"
        "assert llm.provider == 'mock'\n"
        "loaded = sorted(m for m in sys.modules if m.split('.')[0] == 'anthropic')\n"
        "assert not loaded, loaded\n"
        "assert 'app.integrations.llm.anthropic_adapter' not in sys.modules\n"
    )
    env = {**os.environ, "PYTHONPATH": str(BACKEND), "APP_ENV": "test"}
    done = subprocess.run(  # noqa: S603 - fixed interpreter and inline code, no user input
        [sys.executable, "-c", code],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr[-2000:]


async def test_an_activated_real_provider_is_built_and_works_on_a_mock_transport(
    make_settings: MakeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_CUSTOM_HEADERS", raising=False)
    wire = Wire(reply_with("messages_success.json"))
    settings = make_settings(**real_provider(llm_api_key=FAKE_KEY))
    llm = build_llm(settings, gate=FakeGate(), inner_transport=wire.transport)
    result = await llm.generate_structured(
        Reply, "s", USER, max_output_tokens=100, timeout=5, scope=SCOPE
    )
    assert (llm.provider, llm.model, result.value.category) == (
        "anthropic",
        "claude-opus-5-5",
        "laptops",
    )
    assert wire.requests[0].headers["user-agent"] == settings.integration_user_agent
    await llm.aclose()


def test_the_real_provider_refuses_to_start_with_custom_headers_in_the_environment(
    make_settings: MakeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "X-Debug: 1")
    with pytest.raises(LlmConfigurationError):
        build_llm(make_settings(**real_provider()), gate=FakeGate())


def test_a_half_enabled_provider_never_reaches_the_registry(make_settings: MakeSettings) -> None:
    with pytest.raises(ValueError, match="FEATURE_EXTERNAL_LLM"):
        make_settings(**real_provider(feature_external_llm=False))


async def test_the_key_and_the_prompt_never_reach_logs_reprs_or_errors(
    make_settings: MakeSettings, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_CUSTOM_HEADERS", raising=False)
    caplog.set_level(logging.DEBUG)
    logging.getLogger("anthropic").setLevel(logging.DEBUG)
    ok = Wire(reply_with("messages_success.json"))
    settings = make_settings(**real_provider(llm_api_key=FAKE_KEY))
    llm = build_llm(settings, gate=FakeGate(), inner_transport=ok.transport)
    await llm.generate_structured(Reply, "s", USER, max_output_tokens=100, timeout=5, scope=SCOPE)
    bad = Wire(reply_with("messages_schema_invalid.json"))
    failing = build_llm(settings, gate=FakeGate(), inner_transport=bad.transport)
    with pytest.raises(InvalidModelOutput) as raised:
        await failing.generate_structured(
            Reply, "s", USER, max_output_tokens=100, timeout=5, scope=SCOPE
        )
    surfaces = [
        caplog.text,
        repr(llm),
        repr(llm._provider),
        repr(settings),
        settings.model_dump_json(),
        str(raised.value),
        repr(raised.value),
    ]
    for surface in surfaces:
        assert FAKE_KEY not in surface
        assert "video editing" not in surface  # the shopper's text is never logged either
