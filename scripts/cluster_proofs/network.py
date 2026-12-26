"""NetworkPolicy enforcement (K3): the same connections before and after the policies.

Every connection must work first. Otherwise a refused one would prove nothing: the service could be
down, the name wrong or the port closed.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from . import deploy
from .core import NAMESPACE, OUTSIDE, Report, Target

PROOF = "network policy"
# Both print "open", or "closed" when the connection times out. Anything else (no such pod, unknown name,
# "connection refused") is neither, so a broken probe can never count as a refusal by a policy.
PYTHON = """
import socket, sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), 3).close(); print("open")
except TimeoutError:
    print("closed")
"""
NODE = """
const socket = require("net").connect(+process.argv[2], process.argv[1]);
const end = (word) => { console.log(word); process.exit(0); };
socket.setTimeout(3000); socket.on("connect", () => end("open")); socket.on("timeout", () => end("closed"));
"""
SUFFIX = f".{NAMESPACE}.svc.cluster.local"
API = "kubernetes.default.svc.cluster.local"


@dataclass(frozen=True)
class Path:
    source: str  # kubectl exec target
    host: str
    port: int
    allowed: bool
    namespace: str = NAMESPACE

    @property
    def name(self) -> str:
        outside = " (other namespace)" if self.namespace == OUTSIDE else ""
        return f"{self.source.removeprefix('deployment/')}{outside} -> {self.host.split('.')[0]}:{self.port}"


def paths() -> list[Path]:
    backend, worker, frontend = "deployment/backend", "deployment/worker", "deployment/frontend"
    pg, redis, api, web = ("postgres", 5432), ("redis", 6379), ("backend", 8000), ("frontend", 3000)
    allowed = [(frontend, api), (backend, pg), (backend, redis), (worker, pg), (worker, redis),
               ("as-migrate", pg), ("client-a", web), ("client-b", web)]  # fmt: skip
    refused = [(frontend, pg), (frontend, redis), (worker, api), (worker, web), (backend, web),
               ("as-migrate", redis), ("as-migrate", api), ("client-a", api), ("client-a", pg), ("client-a", redis),
               *(("stranger", service) for service in (pg, redis, api, web))]  # fmt: skip
    result = [Path(source, host + SUFFIX, port, True) for source, (host, port) in allowed]
    result += [Path(source, host + SUFFIX, port, False) for source, (host, port) in refused]
    result += [Path("outsider", host + SUFFIX, port, False, OUTSIDE) for host, port in (pg, redis, api, web)]
    # Outgoing connections are closed too; the Kubernetes API is the nearest target outside the namespace.
    result += [Path(source, API, 443, False) for source in (backend, worker, frontend)]
    return result


def connection(target: Target, path: Path) -> str:
    shell = ["node", "-e", NODE] if path.source.endswith("/frontend") else ["python", "-c", PYTHON]
    command = ["-n", path.namespace, "exec", path.source, "--", *shell, path.host, str(path.port)]
    result = target.kubectl(*command, check=False, timeout=60)
    return result.stdout.strip() or f"probe failed: {result.stderr.strip()[-120:]}"


def probe(target: Target, items: list[Path]) -> dict[Path, str]:
    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(zip(items, pool.map(lambda item: connection(target, item), items), strict=True))


def prove(target: Target, report: Report) -> None:
    items = paths()
    before = probe(target, items)
    closed = [f"{path.name}: {before[path]}" for path in items if before[path] != "open"]
    report.add(PROOF, f"without policies all {len(items)} connections work", not closed, ", ".join(closed))
    deploy.apply_policies(target)
    time.sleep(3)  # the agent in the node picks the policies up asynchronously
    after = probe(target, items)
    for path in items:
        expected = ("allowed", "open") if path.allowed else ("refused", "closed")
        report.add(PROOF, f"{path.name} is {expected[0]}", after[path] == expected[1], after[path])
