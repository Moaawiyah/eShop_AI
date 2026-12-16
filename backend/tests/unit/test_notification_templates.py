"""Plain-text templates, the sealer and the local-only mail settings (SHOP-057)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.core.settings import Settings
from app.platform.notifications import FernetSealer, PermanentEmailError, SealingNotConfiguredError
from app.platform.notifications.templates import TemplateName, UnknownTemplateError, render


def test_values_are_inserted_literally_and_never_interpreted() -> None:
    name = "<script>alert(1)</script> ${link} {name}"
    title, body = render("password_changed", {"name": name})
    assert name in body
    assert "<script>" in body  # plain text: it stays text, nothing renders HTML
    assert title == "Your eShop password was changed"


def test_control_characters_cannot_break_a_line() -> None:
    _, body = render(TemplateName.PASSWORD_CHANGED, {"name": "Ada\r\nBcc: evil@example.com"})
    assert "\r" not in body
    assert "Ada  Bcc: evil@example.com" in body


def test_missing_values_and_unknown_templates_fail() -> None:
    with pytest.raises(KeyError):
        render("password_reset", {"name": "Ada"})
    with pytest.raises(UnknownTemplateError):
        render("nope", {})


def test_the_sealer_round_trips_and_refuses_without_a_key() -> None:
    key = Fernet.generate_key().decode()
    sealer = FernetSealer([key])
    sealed = sealer.seal("secret link")
    assert "secret" not in sealed
    assert sealer.unseal(sealed) == "secret link"
    assert FernetSealer([Fernet.generate_key().decode(), key]).unseal(sealed) == "secret link"
    with pytest.raises(PermanentEmailError):
        FernetSealer([Fernet.generate_key().decode()]).unseal(sealed)
    unconfigured = FernetSealer([])
    assert not unconfigured.configured
    with pytest.raises(SealingNotConfiguredError):
        unconfigured.seal("x")
    with pytest.raises(SealingNotConfiguredError):
        unconfigured.unseal(sealed)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "::1", "mailpit", "10.1.2.3", "mail-1"])
def test_local_mail_hosts_are_accepted(make_settings: Callable[..., Settings], host: str) -> None:
    assert make_settings(mail_catcher_host=host).email_enabled


@pytest.mark.parametrize(
    "host",
    [
        "smtp.gmail.com",
        "8.8.8.8",
        "mail.example.com",
        "email-smtp.us-east-1.amazonaws.com",
        "169.254.169.254",  # cloud metadata
        "169.254.1.5",  # link-local
        "fe80::1",
        "fd00:ec2::254",
        "::ffff:169.254.169.254",
    ],
)
def test_public_mail_hosts_are_refused(make_settings: Callable[..., Settings], host: str) -> None:
    with pytest.raises(ValidationError, match="MAIL_CATCHER_HOST"):
        make_settings(mail_catcher_host=host)


def test_email_is_off_by_default(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()
    assert not settings.email_enabled
    assert not settings.feature_notifications


def test_email_with_notifications_needs_a_sealing_key(
    make_settings: Callable[..., Settings],
) -> None:
    with pytest.raises(ValidationError, match="MAIL_CATCHER_HOST"):
        make_settings(feature_notifications=True, mail_catcher_host="mailpit")
    ok = make_settings(
        feature_notifications=True,
        mail_catcher_host="mailpit",
        notification_encryption_key=Fernet.generate_key().decode(),
    )
    assert ok.notification_keys


@pytest.mark.parametrize("url", ["http://localhost:3000/", "https://shop.example"])
def test_public_url_must_be_a_bare_origin(make_settings: Callable[..., Settings], url: str) -> None:
    assert make_settings(app_public_url=url).app_public_url == url.rstrip("/")


@pytest.mark.parametrize("url", ["localhost:3000", "http://x/path", "ftp://x", "http://u:p@x"])
def test_invalid_public_urls_are_refused(make_settings: Callable[..., Settings], url: str) -> None:
    with pytest.raises(ValidationError):
        make_settings(app_public_url=url)


def test_a_malformed_sealing_key_is_refused(make_settings: Callable[..., Settings]) -> None:
    kwargs: dict[str, Any] = {"notification_encryption_key": "not-a-key"}
    with pytest.raises(ValidationError, match="NOTIFICATION_ENCRYPTION_KEY"):
        make_settings(**kwargs)
