"""Canary secrets through real auth flows must never reach a log line (SHOP-082; AC-036,
NFR-SEC-014, NFR-PRIV-002). The whole-suite scan (`scripts/log_leak_scan.py`) covers every other
test; this one plants distinctive values on the paths most likely to log them."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from tests.conftest import LogCapture
from tests.integration.auth_support import API, register, replace_cookie, running_app, sign_in
from tests.integration.reset_support import CONFIRM, REQUEST

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import log_leak_scan
from log_leak_scan_canaries import canary

pytestmark = pytest.mark.anyio

CANARY_EMAIL = "canary-owner-7f3a@leakscan.example"
# Canaries are derived at run time (deterministic) so no secret-looking literal sits in the repo.
CANARY_PASSWORD = canary("password", prefix="Cnry-Pw")
CANARY_COOKIE = canary("session")
CANARY_CSRF = canary("csrf")
CANARY_BEARER = canary("bearer")
CANARY_RESET = canary("reset-token")
CANARY_NEW_PASSWORD = canary("new-password", prefix="Cnry-New-Pw")
CANARIES = (
    CANARY_PASSWORD,
    CANARY_COOKIE,
    CANARY_CSRF,
    CANARY_BEARER,
    CANARY_RESET,
    CANARY_NEW_PASSWORD,
    CANARY_EMAIL,
)


async def test_canary_secrets_on_auth_paths_never_reach_the_log(
    database_settings: Settings, clean_tables: Engine, log_capture: LogCapture
) -> None:
    async with running_app(database_settings) as (_, client):
        assert (await register(client, CANARY_EMAIL, CANARY_PASSWORD)).status_code == 202
        await sign_in(client, CANARY_EMAIL, CANARY_NEW_PASSWORD)  # failed sign-in
        await sign_in(client, CANARY_EMAIL, CANARY_PASSWORD)  # successful sign-in
        await client.post(f"{API}/sign-out", headers={"X-CSRF-Token": CANARY_CSRF})  # CSRF failure
        await client.get(f"{API}/session", headers={"Authorization": f"Bearer {CANARY_BEARER}"})
        await client.post(REQUEST, json={"email": CANARY_EMAIL})
        await client.post(
            CONFIRM, json={"token": CANARY_RESET, "new_password": CANARY_NEW_PASSWORD}
        )
        replace_cookie(client, CANARY_COOKIE)  # forged session cookie
        await client.get(f"{API}/session")
        await sign_in(
            client,
            CANARY_EMAIL,
            CANARY_PASSWORD,
            headers={"Cookie": f"eshop_session={CANARY_COOKIE}"},
        )
    text = log_capture.text
    assert text, "the flows above must log something, or this test proves nothing"
    assert [canary for canary in CANARIES if canary in text] == []
    needles = {c: ("canary", c) for c in CANARIES}
    hits = [hit for line in text.splitlines() for hit in log_leak_scan.scan_line(line, needles)]
    assert hits == []
