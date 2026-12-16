"""Plain-text notification templates (FR-PLAT-012).

Templates are code constants. Values are inserted with `string.Template`, so they are never
interpreted, and nothing is HTML: a value containing markup stays literal text. Values used in
a subject or title must be public data; one-time secrets go only into the body.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from string import Template


class TemplateName(StrEnum):
    PASSWORD_RESET = "password_reset"  # noqa: S105
    PASSWORD_CHANGED = "password_changed"  # noqa: S105


@dataclass(frozen=True, slots=True)
class NotificationTemplate:
    title: str
    body: str


TEMPLATES: dict[TemplateName, NotificationTemplate] = {
    TemplateName.PASSWORD_RESET: NotificationTemplate(
        "Reset your eShop password",
        "Hello $name,\n\nUse this link to choose a new password. It works once and expires "
        "in $minutes minutes:\n\n$link\n\nIf you did not ask for this, ignore this message: "
        "your password stays the same.\n",
    ),
    TemplateName.PASSWORD_CHANGED: NotificationTemplate(
        "Your eShop password was changed",
        "Hello $name,\n\nYour password was changed and every signed-in session was ended. "
        "If this was not you, reset your password again and contact support.\n",
    ),
}


def _clean(value: object) -> str:
    """Single-line text: control characters (header injection) become spaces."""
    return "".join(" " if not ch.isprintable() else ch for ch in str(value))


class UnknownTemplateError(KeyError):
    pass


def render(name: str, values: dict[str, object]) -> tuple[str, str]:
    """(title, body) for a template; a missing value raises `KeyError`."""
    try:
        template = TEMPLATES[TemplateName(name)]
    except ValueError:
        raise UnknownTemplateError(name) from None
    clean = {key: _clean(value) for key, value in values.items()}
    title = Template(template.title).substitute(clean)
    body = Template(template.body).substitute(clean)
    return title, body
