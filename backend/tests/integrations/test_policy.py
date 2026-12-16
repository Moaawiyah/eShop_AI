"""Default outbound policies: external calls are denied unless explicitly enabled."""

from __future__ import annotations

import pytest

from app.integrations.policy import DenyAllPolicy, EnabledProvidersPolicy

pytestmark = pytest.mark.anyio


async def test_deny_all_denies_everything() -> None:
    policy = DenyAllPolicy()
    decision = await policy.check("acme", "list")
    assert not decision.allowed
    assert decision.reason == "external_calls_disabled"
    await policy.record("acme", "list", 1, success=True)


async def test_default_configuration_denies() -> None:
    policy = EnabledProvidersPolicy([], external_sources_enabled=False)
    assert (await policy.check("acme", "list")).reason == "external_sources_disabled"


async def test_flag_on_but_provider_not_enabled_denies() -> None:
    policy = EnabledProvidersPolicy([], external_sources_enabled=True)
    assert (await policy.check("acme", "list")).reason == "provider_disabled"


async def test_provider_enabled_but_flag_off_denies() -> None:
    policy = EnabledProvidersPolicy(["acme"], external_sources_enabled=False)
    assert not (await policy.check("acme", "list")).allowed


async def test_enabled_provider_with_flag_on_is_allowed_case_insensitively() -> None:
    policy = EnabledProvidersPolicy([" Acme "], external_sources_enabled=True)
    assert (await policy.check("ACME", "list")).allowed
    assert not (await policy.check("other", "list")).allowed
    await policy.record("acme", "list", 1, success=False)
