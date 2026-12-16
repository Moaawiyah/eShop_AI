"""Generic HTTP product-source adapter machinery (SHOP-058, ADR-0017).

`HttpProductSource` is the base for every external source: cached, quota-checked (through
the shared `HttpClient` and its Gatekeeper policy), `Retry-After`-aware and strict about
untrusted responses. No real external provider exists; see `fixture_source.py`.
"""

from app.integrations.product_data.external.adapter import HttpProductSource
from app.integrations.product_data.external.cache import (
    MemoryResponseCache,
    RedisResponseCache,
    ResponseCache,
)

__all__ = ["HttpProductSource", "MemoryResponseCache", "RedisResponseCache", "ResponseCache"]
