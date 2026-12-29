"""Causes inside the API of the throwaway copy (SHOP-089): an assistant whose model fails slowly, and an API that hangs. The
application has no switch for either. The first starts the unchanged image with another command, the second stops its process."""

from __future__ import annotations

import json
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress

from cluster_proofs import outages
from cluster_proofs.browser import Browser
from cluster_proofs.core import NAMESPACE, Target

# Longer than the second that an answer may take (NFR-PERF-007), then the error of a provider that is away.
FAILING_MODEL = """
import asyncio
from app.__main__ import main
from app.integrations.errors import Unavailable
from app.integrations.llm.mock import MockLlm

async def complete(self, request):
    await asyncio.sleep(1.5)
    raise Unavailable("caused by the proof", provider="mock", operation="generate")

MockLlm.complete = complete
main()
"""
COMMAND = "/spec/template/spec/containers/0/command"
PAUSE = 5.0  # at least 20 answers in 5 minutes for the alert, and fewer than the 120 an hour that one address may ask for

AGAIN = 2.0  # seconds until a restarted API is stopped again


def change_backend(target: Target, change: dict[str, object]) -> None:
    target.kubectl("-n", NAMESPACE, "patch", "deployment/backend", "--type=json", "-p", json.dumps([change]))
    target.kubectl("-n", NAMESPACE, "rollout", "status", "deployment/backend", "--timeout=180s")


@contextmanager
def broken_assistant(target: Target) -> Iterator[None]:
    """One visitor asks all the time, each time in a new session. The answers come from the keyword search."""
    done = threading.Event()

    def ask() -> None:
        while not done.wait(PAUSE):
            visitor = Browser(target)
            visitor.refresh()
            visitor.call("POST", "/api/v1/assistant/messages", {"message": "Show me headphones"})

    visits = threading.Thread(target=ask, daemon=True)
    try:
        change_backend(target, {"op": "add", "path": COMMAND, "value": ["python", "-c", FAILING_MODEL]})
        visits.start()
        yield
    finally:
        done.set()
        if visits.ident is not None:
            visits.join(40)
        change_backend(target, {"op": "remove", "path": COMMAND})


def pause_api(target: Target, name: str) -> None:
    """Between two containers there is no process for a moment."""
    with suppress(RuntimeError, StopIteration, subprocess.CalledProcessError):
        outages.signal(target, name, outages.processes(target, "backend", "-f", "^python -m app$"))


@contextmanager
def hanging_api(target: Target) -> Iterator[None]:
    """Kubernetes restarts a process that hangs, so the new one is stopped as well. That one is still starting, and a start may
    take 10 minutes, so it stays."""
    done = threading.Event()

    def stop() -> None:
        while not done.is_set():
            pause_api(target, "STOP")
            done.wait(AGAIN)

    stops = threading.Thread(target=stop, daemon=True)
    stops.start()
    try:
        yield
    finally:
        done.set()
        stops.join(60)
        pause_api(target, "CONT")
        target.kubectl("-n", NAMESPACE, "rollout", "status", "deployment/backend", "--timeout=180s")
