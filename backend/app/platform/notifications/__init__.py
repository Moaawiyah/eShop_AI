"""Notification management (FR-PLAT-012, ADR-0019, SHOP-057).

Public interface: `NotificationManager.notify` (in-app and email channels, plain-text
templates, delivery status), the inbox functions of `in_app`, the `send_notification` job
handler, and the `EmailSender` and `Sealer` ports. The ORM model is private. Email adapters
live in `app.integrations.mail`; the composition roots wire everything.
"""

from app.platform.notifications.delivery import send_notification_handler
from app.platform.notifications.in_app import InAppNotification, Inbox, list_inbox, mark_read
from app.platform.notifications.manager import JOB_SEND_NOTIFICATION, Channel, NotificationManager
from app.platform.notifications.port import (
    EmailDeliveryError,
    EmailMessage,
    EmailSender,
    PermanentEmailError,
    Sealer,
    TransientEmailError,
)
from app.platform.notifications.sealing import FernetSealer, SealingNotConfiguredError
from app.platform.notifications.templates import TemplateName

__all__ = [
    "JOB_SEND_NOTIFICATION",
    "Channel",
    "EmailDeliveryError",
    "EmailMessage",
    "EmailSender",
    "FernetSealer",
    "InAppNotification",
    "Inbox",
    "NotificationManager",
    "PermanentEmailError",
    "Sealer",
    "SealingNotConfiguredError",
    "TemplateName",
    "TransientEmailError",
    "list_inbox",
    "mark_read",
    "send_notification_handler",
]
