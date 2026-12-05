"""Argon2id password hashing (NFR-SEC-001, SECURITY section 5).

Parameters: RFC 9106 section 4 low-memory profile, i.e. Argon2id with
time cost 3, memory 64 MiB, parallelism 4, 16-byte salt and 32-byte hash.
This is stronger than the OWASP minimum (19 MiB, 2 iterations, 1 lane). The
encoded hash records its parameters, so `needs_rehash` upgrades hashes at
the next successful sign-in when the profile changes.

Hashing is CPU-bound and runs in a worker thread so the event loop is not
blocked (argon2-cffi releases the GIL). Tests inject a cheap hasher.
"""

from __future__ import annotations

import asyncio
from functools import cached_property

from argon2 import PasswordHasher, profiles
from argon2.exceptions import InvalidHashError, VerificationError

from app.modules.auth.password_policy import normalize_password

DUMMY_PASSWORD = "dummy password used only to equalize sign-in timing"  # noqa: S105


def default_hasher() -> PasswordHasher:
    return PasswordHasher.from_parameters(profiles.RFC_9106_LOW_MEMORY)


class PasswordService:
    def __init__(self, hasher: PasswordHasher | None = None) -> None:
        self._hasher = hasher or default_hasher()

    @cached_property
    def dummy_hash(self) -> str:
        """A valid hash with the current parameters for accounts that do not exist."""
        return self._hasher.hash(DUMMY_PASSWORD)

    async def hash(self, password: str) -> str:
        return await asyncio.to_thread(self._hasher.hash, normalize_password(password))

    async def verify(self, stored_hash: str, password: str) -> bool:
        """True only for a matching password; malformed hashes never raise."""

        def run() -> bool:
            try:
                return self._hasher.verify(stored_hash, normalize_password(password))
            except (VerificationError, InvalidHashError):
                return False

        return await asyncio.to_thread(run)

    def needs_rehash(self, stored_hash: str) -> bool:
        return self._hasher.check_needs_rehash(stored_hash)
