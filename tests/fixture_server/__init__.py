"""Local deterministic fixture source for the external-adapter machinery (SHOP-058).

Standard library only; binds to 127.0.0.1 and refuses any other address. Run it with
`cd tests && python3 -m fixture_server --port 8765`, or start `FixtureServer` in a test.
All data is synthetic. See `docs/integrations/fixture-source.md`.
"""

from fixture_server.server import FixtureServer

__all__ = ["FixtureServer"]
