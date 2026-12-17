"""Keyed identity keys for the assistant budgets and limits (SHOP-082)."""

from __future__ import annotations

import hashlib

from app.modules.ai.keys import KeyHasher
from app.modules.ai.requester import Requester, address_key
from tests.conftest import random_key_salt


def hasher() -> KeyHasher:
    return KeyHasher(random_key_salt().encode())


def test_an_ipv6_address_counts_as_its_64_bit_network() -> None:
    h = hasher()
    assert address_key("2001:db8:1:2:aaaa::1", h) == address_key("2001:db8:1:2:bbbb:cccc:dddd:1", h)
    assert address_key("2001:db8:1:2::1", h) != address_key("2001:db8:1:3::1", h)
    assert address_key("2001:DB8:1:2::1", h) == address_key("2001:db8:1:2:0:0:0:1", h)


def test_ipv4_addresses_are_distinct_and_hashed() -> None:
    h = hasher()
    assert address_key("198.51.100.7", h) != address_key("198.51.100.8", h)
    assert "198.51.100.7" not in address_key("198.51.100.7", h)
    assert len(address_key("not an address", h)) == 32  # never raises


def test_the_requester_carries_both_keys() -> None:
    h = hasher()
    a = Requester.of("s1", "198.51.100.7", None, h)
    b = Requester.of("s2", "198.51.100.7", None, h)
    assert a.budget_key != b.budget_key
    assert a.ip_key == b.ip_key


def test_keys_contain_no_raw_identifier_and_are_not_a_plain_hash() -> None:
    h = hasher()
    who = Requester.of("session-hash-abc", "198.51.100.7", 4242, h)
    for key in (who.budget_key, who.ip_key, who.rate_session, who.rate_ip):
        assert "session-hash-abc" not in key
        assert "198.51.100.7" not in key
        assert "4242" not in key
    # Not recomputable by an attacker who guesses the address: a plain SHA-256 does not match.
    plain = hashlib.sha256(b"ip:198.51.100.7").hexdigest()[:32]
    assert plain not in (who.ip_key, who.rate_ip)
    plain_ip_only = hashlib.sha256(b"198.51.100.7").hexdigest()[:32]
    assert plain_ip_only not in (who.ip_key, who.rate_ip)


def test_different_salts_produce_different_keys() -> None:
    one = Requester.of("s1", "198.51.100.7", 7, hasher())
    other = Requester.of("s1", "198.51.100.7", 7, hasher())
    assert one.budget_key != other.budget_key
    assert one.ip_key != other.ip_key
    assert one.rate_session != other.rate_session
    assert one.rate_ip != other.rate_ip


def test_the_same_salt_is_stable_and_kinds_are_separate_domains() -> None:
    h = hasher()
    assert Requester.of("s1", "198.51.100.7", None, h) == Requester.of(
        "s1", "198.51.100.7", None, h
    )
    assert h.digest("user", "7") != h.digest("session", "7")
    assert h.digest("k", "a", "bc") != h.digest("k", "ab", "c")  # length-prefixed parts


def test_a_signed_in_user_shares_one_budget_key_across_sessions() -> None:
    h = hasher()
    a = Requester.of("s1", "198.51.100.7", 42, h)
    b = Requester.of("s9", "198.51.100.99", 42, h)
    assert a.budget_key == b.budget_key
    assert a.ip_key != b.ip_key


def test_the_hasher_refuses_a_short_secret_and_hides_it_in_repr() -> None:
    import pytest

    with pytest.raises(ValueError, match="32 bytes"):
        KeyHasher(b"short")
    secret = random_key_salt()
    assert secret not in repr(KeyHasher(secret.encode()))


def test_the_rate_limit_key_uses_the_same_network_as_the_budget_key() -> None:
    h = hasher()
    same_a = Requester.of("s1", "2001:db8:1:2:aaaa::1", None, h)
    same_b = Requester.of("s2", "2001:db8:1:2:bbbb:cccc:dddd:1", None, h)
    other = Requester.of("s3", "2001:db8:1:3::1", None, h)
    assert same_a.rate_ip == same_b.rate_ip  # rotating inside one /64 buys nothing
    assert same_a.ip_key == same_b.ip_key
    assert same_a.rate_ip != other.rate_ip  # another /64 is another client
    assert same_a.ip_key != other.ip_key
    v4a = Requester.of("s1", "198.51.100.7", None, h)
    v4b = Requester.of("s2", "198.51.100.8", None, h)
    assert v4a.rate_ip != v4b.rate_ip  # IPv4: one key per address, as before
    assert v4a.rate_ip == Requester.of("s9", "198.51.100.7", None, h).rate_ip


def test_ipv4_mapped_ipv6_clients_are_their_ipv4_address_not_one_shared_network() -> None:
    h = hasher()
    mapped = Requester.of("s1", "::ffff:198.51.100.7", None, h)
    other = Requester.of("s2", "::ffff:198.51.100.8", None, h)
    plain = Requester.of("s3", "198.51.100.7", None, h)
    assert mapped.rate_ip != other.rate_ip  # not collapsed into ::/64
    assert mapped.ip_key != other.ip_key
    assert mapped.rate_ip == plain.rate_ip  # the same client over either notation
    assert mapped.ip_key == plain.ip_key
