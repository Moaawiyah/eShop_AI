"""CLI: serve the fixture source on loopback until interrupted."""

from __future__ import annotations

import argparse
import contextlib

from fixture_server.server import FixtureServer


def main() -> None:
    parser = argparse.ArgumentParser(description="Local deterministic fixture product source.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with FixtureServer(port=args.port) as server:
        print(f"fixture source on {server.base_url} (loopback only); Ctrl+C to stop")  # noqa: T201
        with contextlib.suppress(KeyboardInterrupt):
            server.wait()


if __name__ == "__main__":
    main()
