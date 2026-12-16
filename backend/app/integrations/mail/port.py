"""The email port; defined in the platform layer so `NotificationManager` can use it."""

from app.platform.notifications.port import (
    EmailDeliveryError,
    EmailMessage,
    EmailSender,
    PermanentEmailError,
    TransientEmailError,
)

__all__ = [
    "EmailDeliveryError",
    "EmailMessage",
    "EmailSender",
    "PermanentEmailError",
    "TransientEmailError",
]
