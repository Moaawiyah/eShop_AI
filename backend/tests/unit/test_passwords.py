"""Argon2id hashing (NFR-SEC-001): parameters, verification, normalization, rehash."""

from __future__ import annotations

import pytest
from argon2 import PasswordHasher, profiles

from app.modules.auth.passwords import PasswordService, default_hasher

pytestmark = pytest.mark.anyio
CHEAP = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)


def test_default_profile_is_rfc_9106_low_memory_argon2id() -> None:
    encoded = default_hasher().hash("a sufficiently long password")
    assert encoded.startswith("$argon2id$v=19$m=65536,t=3,p=4$")
    assert profiles.RFC_9106_LOW_MEMORY.memory_cost == 65536


async def test_verify_accepts_only_the_right_password() -> None:
    service = PasswordService(CHEAP)
    stored = await service.hash("correct horse battery")
    assert await service.verify(stored, "correct horse battery") is True
    assert await service.verify(stored, "wrong horse battery") is False


async def test_malformed_hash_is_a_failed_verification() -> None:
    assert await PasswordService(CHEAP).verify("not-a-hash", "whatever password") is False


async def test_equivalent_unicode_forms_verify_the_same() -> None:
    service = PasswordService(CHEAP)
    stored = await service.hash("café au lait 123")
    assert await service.verify(stored, "café au lait 123") is True


async def test_hashes_are_salted() -> None:
    service = PasswordService(CHEAP)
    assert await service.hash("same password 123") != await service.hash("same password 123")


async def test_dummy_hash_verifies_nothing_real_and_is_stable() -> None:
    service = PasswordService(CHEAP)
    assert service.dummy_hash == service.dummy_hash
    assert await service.verify(service.dummy_hash, "guess guess guess") is False


async def test_outdated_parameters_need_a_rehash() -> None:
    old = PasswordService(PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))
    stored = await old.hash("a sufficiently long password")
    assert old.needs_rehash(stored) is False
    newer = PasswordService(PasswordHasher(time_cost=2, memory_cost=16, parallelism=1))
    assert newer.needs_rehash(stored) is True
