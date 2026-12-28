"""Product images (K5): the worker writes them, the backend only reads and serves them."""

from __future__ import annotations

import hashlib
import urllib.request

from .core import NAMESPACE, Report, Target
from .platform import shell

PROOF = "product images"
WORKER, BACKEND = "deployment/worker", "deployment/backend"
PNG = b"\x89PNG\r\n\x1a\n" + b"eshop proof " * 100
# With the application's own storage adapter, as the import job does it. Prints the key.
WRITE = """
import asyncio, sys
from app.core.settings import get_settings
from app.integrations.registry import build_storage
from app.integrations.storage.keys import make_object_key
data = bytes.fromhex(sys.argv[1])
key = make_object_key("products", "proof", data, "image/png")
asyncio.run(build_storage(get_settings()).put_object(key, data, "image/png"))
print(key)
"""


def served(target: Target, key: str) -> str:
    """The checksum of the image as a browser gets it."""
    try:
        with urllib.request.urlopen(f"{target.origin}/api/v1/media/{key}", timeout=20) as response:
            return hashlib.sha256(response.read()).hexdigest()
    except OSError as error:
        return f"{type(error).__name__}: {error}"


def write(target: Target) -> tuple[str, str]:
    """Key and error output of an image written in the worker."""
    run = target.python(WORKER, WRITE, PNG.hex())
    return run.stdout.strip(), run.stderr[-200:]


def prove(target: Target, report: Report) -> None:
    wanted = hashlib.sha256(PNG).hexdigest()
    key, error = write(target)
    report.add(PROOF, "the worker writes an image", key.startswith("products/proof/"), key or error)
    seen = served(target, key)
    report.add(PROOF, "the backend serves it through the storefront", seen == wanted, "same checksum" if seen == wanted else seen)
    refused = target.python(BACKEND, WRITE, PNG[:-1].hex())
    report.add(PROOF, "the backend cannot write images", refused.returncode != 0 and not refused.stdout.strip()
               and "ead-only file system" in shell(target, "backend", "touch /var/media/x").stderr)  # fmt: skip
    for workload in (WORKER, BACKEND):
        target.kubectl("-n", NAMESPACE, "rollout", "restart", workload)
        target.kubectl("-n", NAMESPACE, "rollout", "status", workload, "--timeout=180s")
    seen = served(target, key)
    report.add(PROOF, "the image survives new pods", seen == wanted, "same checksum" if seen == wanted else seen)
