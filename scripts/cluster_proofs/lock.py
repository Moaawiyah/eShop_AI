"""Loading images and ending a sync that waits for one (`argocd unblock`) never happen at the same time.

    python3 -m cluster_proofs.lock <state-dir> COMMAND...     runs the command while it holds the lock

The lock belongs to the process: when that ends in any way, it is free again."""

from __future__ import annotations

import fcntl
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def images_unchanged(state: Path) -> Iterator[None]:
    """Waits until nobody else holds the lock."""
    with (state / "images.lock").open("a") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        yield


if __name__ == "__main__":
    with images_unchanged(Path(sys.argv[1])):
        sys.exit(subprocess.run(sys.argv[2:], check=False).returncode)
