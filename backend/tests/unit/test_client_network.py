"""The identifier that address-based limits count (SECURITY section 9)."""

import pytest

from app.platform.client_network import client_network


@pytest.mark.parametrize(
    ("address", "network"),
    [
        ("198.51.100.7", "198.51.100.7"),
        ("::ffff:198.51.100.7", "198.51.100.7"),
        ("2001:DB8:1:2:aaaa::1", "2001:db8:1:2::"),
        ("2001:db8:1:2:0:0:0:9", "2001:db8:1:2::"),
        ("unknown", "unknown"),
    ],
)
def test_client_network(address: str, network: str) -> None:
    assert client_network(address) == network
