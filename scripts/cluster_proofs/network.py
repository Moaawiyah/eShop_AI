"""NetworkPolicy enforcement (K3): the same connections without and with the policies of the charts.

Every connection must work first. Otherwise a refused one would prove nothing: the service could be
down, the name wrong or the port closed.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from . import deploy
from .core import COMPONENT, NAMESPACE, OUTSIDE, Report, Target
from .pods import LISTEN_PORT, talker_policy
from .visitors import METADATA, Visitors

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
API = ("kubernetes.default.svc.cluster.local", 443)
BACKEND, WORKER, FRONTEND, WATCHDOG = "deployment/backend", "deployment/worker", "deployment/frontend", "deployment/watchdog"
SERVICES = {name: (f"{name}.{NAMESPACE}.svc.cluster.local", port) for name, port in
            (("postgres", 5432), ("redis", 6379), ("backend", 8000), ("frontend", 3000), ("mailpit", 1025),
             ("backend-metrics", 9464), ("worker-metrics", 9465), ("watchdog-metrics", 9466))}  # fmt: skip
ALLOWED = [(FRONTEND, "backend"), (BACKEND, "postgres"), (BACKEND, "redis"), (WORKER, "postgres"), (WORKER, "redis"),
           (WORKER, "mailpit"), ("as-migrate", "postgres"),
           (WATCHDOG, "postgres"), (WATCHDOG, "redis"), (WATCHDOG, "backend-metrics")]  # fmt: skip
SOURCES = (FRONTEND, BACKEND, WORKER, WATCHDOG, "as-migrate", "stranger", "talker")


@dataclass(frozen=True)
class Path:
    source: str  # kubectl exec target
    target: str  # as it is shown
    host: str
    port: int
    allowed: bool
    namespace: str = NAMESPACE

    @property
    def name(self) -> str:
        outside = " (other namespace)" if self.namespace == OUTSIDE else ""
        return f"{self.source.removeprefix('deployment/')}{outside} -> {self.target}:{self.port}"


def paths(target: Target, internet: str) -> list[Path]:
    """Every source to every service, plus the ways out of the namespace and into pods without a rule."""
    result = [Path(source, name, *service, (source, name) in ALLOWED) for source in SOURCES
              for name, service in SERVICES.items() if source != f"deployment/{name.removesuffix('-metrics')}"]  # fmt: skip
    result += [Path("outsider", name, *service, False, OUTSIDE) for name, service in SERVICES.items()]
    address = {name: target.get("pod", name, namespace=space)["status"]["podIP"]
               for name, space in (("stranger", NAMESPACE), ("outsider", OUTSIDE))}  # fmt: skip
    inbox = target.get("pods", "-l", f"{COMPONENT}=mailpit")["items"][0]["status"]["podIP"]  # the Service has no such port
    result += [Path(source, "mailpit", inbox, 8025, False) for source in (WORKER, "talker")]
    for source in (BACKEND, WORKER, FRONTEND, WATCHDOG, "as-migrate", "stranger"):
        result += [Path(source, "Kubernetes API", *API, False), Path(source, "internet", internet, 25, False),
                   Path(source, "cloud metadata", METADATA, 80, False),
                   Path(source, "outsider", address["outsider"], LISTEN_PORT, False)]  # fmt: skip
    # Nothing but the default deny selects `stranger` as a receiver, and these two may open any connection.
    result += [Path("talker", "stranger", address["stranger"], LISTEN_PORT, False),
               Path("outsider", "stranger", address["stranger"], LISTEN_PORT, False, OUTSIDE)]  # fmt: skip
    return result


def connection(target: Target, path: Path) -> str:
    shell = ["node", "-e", NODE] if path.source == FRONTEND else ["python", "-c", PYTHON]
    command = ["-n", path.namespace, "exec", path.source, "--", *shell, path.host, str(path.port)]
    result = target.kubectl(*command, check=False, timeout=60)
    return result.stdout.strip() or f"probe failed: {result.stderr.strip()[-120:]}"


def probe(target: Target, items: list[Path]) -> dict[Path, str]:
    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(zip(items, pool.map(lambda item: connection(target, item), items), strict=True))


def prove(target: Target, report: Report, visitors: Visitors) -> None:
    """The charts were installed with their policies active. Here they are taken away once, and an upgrade
    of the charts has to bring all of them back."""
    items = paths(target, visitors.address)
    names = sorted(p["metadata"]["name"] for p in target.get("networkpolicies")["items"])
    report.logs.append(target.kubectl("-n", NAMESPACE, "logs", "job/migrate").stdout)
    target.kubectl("-n", NAMESPACE, "delete", "networkpolicy", "--all")
    time.sleep(3)  # the agent in the node picks changes up asynchronously
    before = probe(target, items)
    closed = [f"{path.name}: {before[path]}" for path in items if before[path] != "open"]
    report.add(PROOF, f"without policies all {len(items)} connections work", not closed, ", ".join(closed))
    deploy.data(target)
    deploy.app(target)
    restored = sorted(p["metadata"]["name"] for p in target.get("networkpolicies")["items"])
    report.add(PROOF, "an upgrade of the charts restores deleted policies", restored == names and len(names) == 28,
               f"{len(restored)} policies")  # fmt: skip
    target.create(talker_policy())
    time.sleep(3)
    talker = Path("talker", "internet", visitors.address, 25, True)  # shows that its own policy is at work
    after = probe(target, [*items, talker])
    for path in [*items, talker]:
        expected = ("allowed", "open") if path.allowed else ("refused", "closed")
        report.add(PROOF, f"{path.name} is {expected[0]}", after[path] == expected[1], after[path])
    for number in (0, 1):
        run = visitors.python(number, PYTHON, visitors.node, "30080")
        report.add(PROOF, f"visitor {number + 1} from outside -> storefront is allowed", run.stdout.strip() == "open",
                   run.stdout.strip() or run.stderr[-120:])  # fmt: skip
