"""Shared by the tests of the monitoring: the import path and the pinned images as containers without a network."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

from chart_checks.render import pins  # noqa: E402


def tool(image: str, program: str, *args: str, folder: Path = REPO / "monitoring") -> subprocess.CompletedProcess[str]:
    """promtool or amtool out of the pinned image; `folder` is readable as /w."""
    command = ["docker", "run", "--rm", "--network=none", "--read-only", "--cap-drop=ALL", "--tmpfs=/tmp", "-v", f"{folder}:/w:ro", "-w", "/w",
               "--entrypoint", program, pins()[image], *args]  # fmt: skip
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=120)
