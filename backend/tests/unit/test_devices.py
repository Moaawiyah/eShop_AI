"""Device labels and session record serialization (SHOP-048)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from app.modules.auth.devices import UNKNOWN, device_label
from app.modules.auth.sessions import SessionRecord, legacy_public_id


@pytest.mark.parametrize(
    ("agent", "label"),
    [
        (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/120 Safari/537",
            "Chrome on macOS",
        ),
        (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Version/17 Safari/605",
            "Safari on macOS",
        ),
        ("Mozilla/5.0 (Windows NT 10.0) Chrome/120 Safari/537 Edg/120", "Edge on Windows"),
        ("Mozilla/5.0 (Windows NT 10.0; rv:120.0) Gecko Firefox/120.0", "Firefox on Windows"),
        ("Mozilla/5.0 (Linux; Android 14) Chrome/120 Mobile Safari/537", "Chrome on Android"),
        ("Mozilla/5.0 (iPhone; CPU iPhone OS 17 like Mac OS X) Safari/604", "Safari on iOS"),
        ("Mozilla/5.0 (X11; Linux x86_64) OPR/105 Chrome/119", "Opera on Linux"),
        ("curl/8.4.0", UNKNOWN),
        ("Mozilla/5.0 (X11; CrOS x86_64)", "ChromeOS"),
        ("", UNKNOWN),
        (None, UNKNOWN),
    ],
)
def test_device_labels_are_coarse(agent: str | None, label: str) -> None:
    assert device_label(agent) == label


def test_oversized_user_agents_are_truncated_before_matching() -> None:
    assert device_label("x" * 5000 + "Firefox/1") == UNKNOWN


def test_records_stored_before_shop_048_get_a_stable_public_id() -> None:
    now = datetime(2026, 12, 5, tzinfo=UTC).isoformat()
    raw = json.dumps(
        {
            "user_id": 1,
            "role": "customer",
            "csrf_token": "c",
            "created_at": now,
            "last_seen_at": now,
            "absolute_expires_at": now,
        }
    )
    first, second = SessionRecord.loads("h" * 64, raw), SessionRecord.loads("h" * 64, raw)
    assert first.public_id == second.public_id == legacy_public_id("h" * 64)
    assert first.device == "Unknown device"
    assert first.public_id != "h" * 64
