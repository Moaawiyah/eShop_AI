"""The settings of the Watchdog's process (SHOP-090)."""

from __future__ import annotations

from pydantic import model_validator

from app.core.settings import Settings


def _not_held_here(settings: Settings) -> Settings:
    return settings


class WatchdogProcessSettings(Settings):
    """`Settings` without the checks that demand a secret of the application.

    Staging and production refuse to start without them, but this process must not hold any. Its own
    passwords are checked by `launch.account_problems` in every environment. Same names on purpose:
    each replaces the check of `Settings`; a test starts it for production without those secrets."""

    _real_llm_provider_needs_every_switch = model_validator(mode="after")(_not_held_here)
    _mfa_key_is_usable = model_validator(mode="after")(_not_held_here)
    _key_salt_where_assistant_runs = model_validator(mode="after")(_not_held_here)
    _email_needs_sealing_key = model_validator(mode="after")(_not_held_here)
    _store_passwords_in_shared_environments = model_validator(mode="after")(_not_held_here)
    _staff_mfa_and_pseudonym_key_in_shared_environments = model_validator(mode="after")(
        _not_held_here
    )
