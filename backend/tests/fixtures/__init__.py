"""Recorded and synthetic fixtures for adapter contract tests (NFR-TST-002)."""

from __future__ import annotations

from pathlib import Path

FIXTURE_DIR = Path(__file__).parent


def fixture_bytes(*parts: str) -> bytes:
    """Read a fixture file below `tests/fixtures/` (no network, no generation)."""
    return FIXTURE_DIR.joinpath(*parts).read_bytes()
