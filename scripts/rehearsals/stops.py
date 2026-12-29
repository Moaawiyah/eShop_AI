"""Ctrl+C, `kill` and a closed terminal end a rehearsal like an error, so the shop is put back (docs/GITOPS.md section 5)."""

from __future__ import annotations

import os
import signal
import sys
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager

STOPS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


def ignore() -> None:
    """From here on everything is put back, and that is not interrupted. The programs it starts inherit this."""
    for number in STOPS:
        signal.signal(number, signal.SIG_IGN)


def stop(number: int, _: object) -> None:
    ignore()
    if number == signal.SIGHUP:  # the terminal is gone, and a line written there would be an error
        nowhere = os.open(os.devnull, os.O_WRONLY)
        for stream in (1, 2):
            os.dup2(nowhere, stream)
    print("Stopped. Putting everything back, this takes some minutes.", file=sys.stderr, flush=True)
    raise SystemExit(128 + number)


def catch() -> None:
    for number in STOPS:
        signal.signal(number, stop)


@contextmanager
def safely[T](cleaner: AbstractContextManager[T]) -> Iterator[T]:
    """Its way out is not interrupted, also when nothing went wrong before."""
    with cleaner as value:
        try:
            yield value
        finally:
            ignore()
