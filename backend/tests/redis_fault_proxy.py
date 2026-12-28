"""A loopback TCP proxy before a test Redis or PostgreSQL that goes silent like a paused server.

While hung it still accepts connections and reads what clients send, but nothing is forwarded
and nothing is answered. Without an upstream it is a server that never answers at all.
Tests using it need `@pytest.mark.loopback`.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator


class FaultProxy:
    def __init__(self, upstream: tuple[str, int] | None) -> None:
        self._upstream = upstream
        self.hung = upstream is None
        self.lose_answers = False  # requests still arrive, nothing comes back
        self.stall_next = False  # swallow one request only, on whichever connection sends it
        self.port = 0
        self.accepted = 0
        self._trigger: tuple[bytes, int] | None = None
        self._losing: bytes | None = None
        self._writers: set[asyncio.StreamWriter] = set()
        self._stranded: set[asyncio.StreamWriter] = set()

    def hang_on(self, marker: bytes, occurrence: int = 1) -> None:
        """Go silent from the `occurrence`-th client request that contains `marker`."""
        self._trigger = (marker, occurrence)

    def lose_answers_on(self, marker: bytes) -> None:
        """Forward the client request that contains `marker`, but no answer from then on."""
        self._losing = marker

    def strand_open(self) -> None:
        """Lost packets: every connection open now stays silent for good; new ones work."""
        self._stranded |= self._writers

    def cut_all(self) -> None:
        """Drop every open connection; new ones work."""
        for writer in list(self._writers):
            writer.close()

    def _observe(self, data: bytes) -> None:
        if self._losing is not None and self._losing in data:
            self._losing, self.lose_answers = None, True
        if self._trigger is None or self._trigger[0] not in data:
            return
        marker, left = self._trigger
        self._trigger = (marker, left - 1) if left > 1 else None
        self.hung = self.hung or left == 1

    async def _pump(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter | None, *, client: bool
    ) -> None:
        with contextlib.suppress(ConnectionError):
            while data := await reader.read(65536):
                if client:
                    self._observe(data)
                    if self.stall_next:
                        self.stall_next = False
                        continue
                lost = self.lose_answers and not client
                if writer in self._stranded:
                    continue
                if writer is not None and not self.hung and not lost:
                    writer.write(data)
                    await writer.drain()

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.accepted += 1
        self._writers.add(writer)
        upstream_writer: asyncio.StreamWriter | None = None
        tasks: list[asyncio.Task[None]] = []
        try:
            if self._upstream is not None:
                upstream_reader, upstream_writer = await asyncio.open_connection(*self._upstream)
                self._writers.add(upstream_writer)
                tasks.append(asyncio.create_task(self._pump(upstream_reader, writer, client=False)))
            tasks.append(asyncio.create_task(self._pump(reader, upstream_writer, client=True)))
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            for one in (writer, upstream_writer):
                if one is not None:
                    self._writers.discard(one)
                    one.close()


@contextlib.asynccontextmanager
async def fault_proxy(upstream: tuple[str, int] | None = None) -> AsyncIterator[FaultProxy]:
    proxy = FaultProxy(upstream)
    server = await asyncio.start_server(proxy.handle, "127.0.0.1", 0)
    proxy.port = server.sockets[0].getsockname()[1]
    try:
        yield proxy
    finally:
        server.close()
        proxy.cut_all()
        await server.wait_closed()
