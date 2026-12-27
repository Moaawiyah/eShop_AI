"""Three pods that try forbidden connections all the time, about once a second each, and the verdict about their logs."""

from __future__ import annotations

import time
from collections import Counter

from cluster_proofs.core import Target
from cluster_proofs.pods import LISTEN_PORT, pod

SPACE, OUTSIDE = "eshop", "eshop-argocd-proofs"
# Prints "<host>:<port> open|closed|other" for every attempt, and listens itself. "other" (no such name, connection refused)
# is neither: a broken probe never counts as a refusal by a policy.
WATCH = f"""
import socket, sys, threading, time
def attempt(place):
    host, port = place.rsplit(":", 1)
    while True:
        try:
            socket.create_connection((host, int(port)), 1).close(); word = "open"
        except TimeoutError:
            word = "closed"
        except OSError:
            word = "other"
        sys.stdout.write(place + " " + word + "\\n")  # in one piece: print() of several threads mixes the lines
        sys.stdout.flush()
        time.sleep(0.5)
for place in sys.argv[1:]:
    threading.Thread(target=attempt, args=(place,), daemon=True).start()
server = socket.create_server(("", {LISTEN_PORT}))
while True:
    server.accept()[0].close()
"""
SERVICES = {name: f"{name}.{SPACE}.svc.cluster.local:{port}" for name, port in
            (("postgres", 5432), ("redis", 6379), ("backend", 8000), ("frontend", 3000), ("mailpit", 1025))}  # fmt: skip
API = "kubernetes.default.svc.cluster.local:443"
WORKER_MAY = {SERVICES["postgres"], SERVICES["redis"], SERVICES["mailpit"]}
TALLY = dict[tuple[str, str], Counter[str]]  # (pod, place) -> how often open, closed, other


class Watch:
    """`proof-worker` has the label of the worker, `proof-stranger` none that a rule knows, `proof-outsider` lives in a
    namespace without any rule, so only the receiving side can stop it."""

    def __init__(self, target: Target, tag: str) -> None:
        self.target, self.tag = target, tag
        self.pods = {"proof-worker": SPACE, "proof-stranger": SPACE, "proof-outsider": OUTSIDE}
        self.read: dict[str, int] = {}

    def __enter__(self) -> Watch:
        self.remove()
        namespace = {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": OUTSIDE}}
        try:
            self.target.create(namespace)
            self.start("proof-stranger", "stranger", [*SERVICES.values(), API])
            stranger = self.target.get("pod", "proof-stranger", namespace=SPACE)["status"]["podIP"]
            self.start("proof-worker", "worker", [*SERVICES.values(), API])
            self.start("proof-outsider", "frontend", [*SERVICES.values(), f"{stranger}:{LISTEN_PORT}"])
            time.sleep(10)  # the agent of the node needs a moment for new pods; what counts starts here
            self.tally()
        except BaseException:
            self.remove()
            raise
        return self

    def __exit__(self, *_: object) -> None:
        self.remove()

    def start(self, name: str, component: str, places: list[str]) -> None:
        manifest = pod(name, component=component, namespace=self.pods[name], image=f"eshop-local/backend:{self.tag}",
                       command=["python", "-c", WATCH, *places])  # fmt: skip
        self.target.create(manifest)
        self.target.kubectl("-n", self.pods[name], "wait", "--for=condition=Ready", f"pod/{name}", "--timeout=60s")

    def remove(self) -> None:
        self.target.kubectl(
            "-n", SPACE, "delete", "pod", "proof-worker", "proof-stranger", "--ignore-not-found", "--grace-period=1"
        )
        self.target.kubectl("delete", "namespace", OUTSIDE, "--ignore-not-found")

    def tally(self) -> TALLY:
        """Every attempt since the last call."""
        found: TALLY = {}
        for name, space in self.pods.items():
            lines = self.target.kubectl("-n", space, "logs", name).stdout.splitlines()
            new, self.read[name] = lines[self.read.get(name, 0):], len(lines)  # fmt: skip
            for place, word in (line.split() for line in new):
                found.setdefault((name, place), Counter())[word] += 1
        return found


def allowed(name: str, place: str) -> bool:
    return name == "proof-worker" and place in WORKER_MAY


def places() -> int:
    return 3 * len(SERVICES) + 3


def judge(found: TALLY) -> tuple[bool, str]:
    """Every forbidden connection was tried at least 3 times and never opened; every allowed one worked."""
    forbidden = {key: count for key, count in found.items() if not allowed(*key)}
    opened = [f"{name} -> {place} ({count['open']})" for (name, place), count in forbidden.items() if count["open"]]
    unproven = [f"{name} -> {place}" for (name, place), count in forbidden.items() if count["closed"] < 3]
    dead = [f"{name} -> {place}" for (name, place), count in found.items() if allowed(name, place) and not count["open"]]
    tried = sum(sum(count.values()) for count in forbidden.values())
    good = not opened and not unproven and not dead and len(found) == places()
    text = "; ".join(
        f"{word} {', '.join(items)}"
        for word, items in (("OPEN", opened), ("not tried", unproven), ("control dead", dead))
        if items
    )
    return good, text or f"{tried} attempts on {len(forbidden)} connections"
