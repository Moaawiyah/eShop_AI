"""Address keys for the per-address token budget."""

from __future__ import annotations

from app.modules.ai.requester import Requester, address_key


def test_an_ipv6_address_counts_as_its_64_bit_network() -> None:
    assert address_key("2001:db8:1:2:aaaa::1") == address_key("2001:db8:1:2:bbbb:cccc:dddd:1")
    assert address_key("2001:db8:1:2::1") != address_key("2001:db8:1:3::1")
    assert address_key("2001:DB8:1:2::1") == address_key("2001:db8:1:2:0:0:0:1")


def test_ipv4_addresses_are_distinct_and_hashed() -> None:
    assert address_key("198.51.100.7") != address_key("198.51.100.8")
    assert "198.51.100.7" not in address_key("198.51.100.7")
    assert len(address_key("not an address")) == 32  # never raises


def test_the_requester_carries_both_keys() -> None:
    a = Requester.of("s1", "198.51.100.7", None)
    b = Requester.of("s2", "198.51.100.7", None)
    assert a.budget_key != b.budget_key
    assert a.ip_key == b.ip_key
