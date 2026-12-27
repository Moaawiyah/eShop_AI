"""`python -m tests.integration.tcp_forwarder LISTEN_PORT HOST PORT`: a server that starts late."""

from __future__ import annotations

import asyncio
import sys

from tests.integration.test_database_outage import DatabaseForwarder


async def main(listen: int, host: str, port: int) -> None:
    await DatabaseForwarder(host, port, listen).start()
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]), sys.argv[2], int(sys.argv[3])))
