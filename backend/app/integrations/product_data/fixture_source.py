"""The `fixture_source` adapter: a deterministic LOCAL source (ADR-0017, SHOP-058).

Talks HTTP to the tiny fixture server in `tests/fixture_server/` (loopback only). It has no
third party, no credentials and no real data; it exists to exercise the external-adapter
paths (cache, quotas, `Retry-After`, validation). It is the documented template for a real
adapter, which needs owner approval first (`docs/integrations/fixture-source.md`).
"""

from __future__ import annotations

from app.integrations.product_data.external.adapter import HttpProductSource


class FixtureProductSource(HttpProductSource):
    name = "fixture_source"
