"""Fernet-based `Sealer` for one-time secrets waiting in the queue (SHOP-057)."""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.platform.notifications.port import PermanentEmailError


class SealingNotConfiguredError(Exception):
    """No `NOTIFICATION_ENCRYPTION_KEY`: a notification with secrets cannot be created."""


class FernetSealer:
    def __init__(self, keys: list[str]) -> None:
        self._fernet = MultiFernet([Fernet(key) for key in keys]) if keys else None

    @property
    def configured(self) -> bool:
        return self._fernet is not None

    def seal(self, plaintext: str) -> str:
        if self._fernet is None:
            raise SealingNotConfiguredError
        return self._fernet.encrypt(plaintext.encode()).decode()

    def unseal(self, sealed: str) -> str:
        if self._fernet is None:
            raise SealingNotConfiguredError
        try:
            return self._fernet.decrypt(sealed.encode()).decode()
        except InvalidToken:
            raise PermanentEmailError("sealed data cannot be opened") from None
