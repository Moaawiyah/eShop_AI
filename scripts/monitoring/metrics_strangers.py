"""The pods that try to reach the three metrics Services in the live proof. Nothing changes in `eshop` but one more pod: no network
rule and no rule of the API server, so the pod there is stopped by its own missing way out. That the receivers also refuse a pod of
their own namespace is tried in the throwaway copy (cluster_proofs/network.py, `talker`). All of it is removed at the end, also after Ctrl+C, SIGTERM or a closed
terminal. What a killed run left behind is named by `monitoring status` and removed by `monitoring down` (docs/SECURITY.md 16.1)."""

from __future__ import annotations

import signal
import time
from collections.abc import Iterator
from contextlib import contextmanager

from chart_checks import network
from cluster_proofs.core import Target
from cluster_proofs.pods import LISTENER, pod

from .manifests import NAMESPACE as MONITORING

SHOP, OUTSIDE = "eshop", "eshop-metrics-proofs"
# `talker` gets a way out and the third namespace has no rules, so there only the receiving side can refuse. `outsider` even carries
# the label of Prometheus: the namespace counts too.
PLACES = {"proof-stranger": SHOP, "proof-talker": MONITORING, "proof-outsider": OUTSIDE}
STOPS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
TALKER = {"apiVersion": f"{network.GROUP}/v1", "kind": "NetworkPolicy", "metadata": {"name": "proof-talker", "namespace": MONITORING},
          "spec": {**network.pods("proof-talker"), "policyTypes": ["Egress"], "egress": [{}]}}  # fmt: skip


def leftovers(target: Target) -> list[str]:
    asked = [(MONITORING, "networkpolicy", "proof-talker"), *((space, "pod", name) for name, space in PLACES.items()),
             ("default", "namespace", OUTSIDE)]  # fmt: skip
    return [f"{kind} {name}" for space, kind, name in asked
            if target.kubectl("-n", space, "get", kind, name, "--ignore-not-found", "-o", "name").stdout.strip()]  # fmt: skip


def remove(target: Target) -> None:
    """The open rule first. A step that fails does not stop the others; whatever is left at the end is an error."""

    def delete(space: str, *what: str) -> None:
        target.kubectl("-n", space, "delete", *what, "--ignore-not-found", check=False)

    delete(MONITORING, "networkpolicy", "proof-talker")
    for name, space in PLACES.items():
        delete(space, "pod", name, "--grace-period=1")
    delete("default", "namespace", OUTSIDE)
    if found := leftovers(target):
        raise RuntimeError(f"the proof left behind: {', '.join(found)}. Remove it: scripts/cluster.sh monitoring down")


def stop(number: int, _: object) -> None:
    raise SystemExit(128 + number)


@contextmanager
def strangers(target: Target) -> Iterator[dict[str, str]]:
    """Pod -> namespace, while they run. A signal ends the proof like an error; the removal itself is not interrupted by one."""
    before = {number: signal.signal(number, stop) for number in STOPS}
    try:
        remove(target)  # what a killed run left behind
        target.create({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": OUTSIDE}})
        for name, space in PLACES.items():
            label = "prometheus" if space == OUTSIDE else name
            image = f"eshop-local/backend:{target.image_tag}"
            target.create(pod(name, component=label, namespace=space, image=image, command=["python", "-c", LISTENER]))
        for name, space in PLACES.items():
            target.kubectl("-n", space, "wait", "--for=condition=Ready", f"pod/{name}", "--timeout=60s")
        target.create(TALKER)
        time.sleep(10)  # the agent of the node needs a moment
        yield PLACES
    finally:
        for number in STOPS:
            signal.signal(number, signal.SIG_IGN)
        try:
            remove(target)
        finally:
            for number, handler in before.items():
                signal.signal(number, handler)
