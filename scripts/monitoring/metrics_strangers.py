"""The pods that try to reach the three metrics Services in the live proof, and what lets them try: ways out, never a way into
a pod of the shop. All of it is removed at the end, also after Ctrl+C, SIGTERM or a closed terminal. What a killed run left
behind is named by `monitoring status` and removed by `monitoring down` (docs/SECURITY.md 16.1)."""

from __future__ import annotations

import signal
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from chart_checks import network, services
from cluster_proofs.core import Target
from cluster_proofs.pods import LISTEN_PORT, LISTENER, pod
from gitops import admission

from .manifests import NAMESPACE as MONITORING

SHOP, OUTSIDE = "eshop", "eshop-metrics-proofs"
# `caller` and `talker` get a way out and the third namespace has no rules, so there only the receiving side can refuse. `outsider`
# even carries the label of Prometheus: the namespace counts too. `stranger` has no way out, like any new pod.
PLACES = {"proof-stranger": SHOP, "proof-caller": SHOP, "proof-talker": MONITORING, "proof-outsider": OUTSIDE}
RULES = "validatingadmissionpolicy/eshop-network-policies"
STOPS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
TALKER = {"apiVersion": f"{network.GROUP}/v1", "kind": "NetworkPolicy", "metadata": {"name": "proof-talker", "namespace": MONITORING},
          "spec": {**network.pods("proof-talker"), "policyTypes": ["Egress"], "egress": [{}]}}  # fmt: skip


def ways() -> dict[str, dict[str, Any]]:
    """Policies in `eshop` for pods of the proof only: from the caller out to the three ports, and to the stranger and into it. That
    last connection has to work, which shows that the caller can connect at all."""
    peers = [(item.component, item.port) for item in services.metrics().values()] + [("proof-stranger", LISTEN_PORT)]
    found: dict[str, dict[str, Any]] = {}
    for name, port in peers:
        rule = {"to": [network.pods(name)], "ports": network.tcp(port)}
        found[f"proof-caller-to-{name}-out"] = {**network.pods("proof-caller"), "policyTypes": ["Egress"], "egress": [rule]}
    entry = {"from": [network.pods("proof-caller")], "ports": network.tcp(LISTEN_PORT)}
    found["proof-caller-to-proof-stranger-in"] = {**network.pods("proof-stranger"), "policyTypes": ["Ingress"], "ingress": [entry]}
    return found


def approved_for_now(target: Target) -> bool:
    """Whether the API server still accepts the policies of the caller."""
    return "proof-caller" in target.kubectl("get", RULES, "--ignore-not-found", "-o", "json").stdout


def leftovers(target: Target) -> list[str]:
    asked = [(MONITORING, "networkpolicy", "proof-talker"), *((SHOP, "networkpolicy", name) for name in ways()),
             *((space, "pod", name) for name, space in PLACES.items()), ("default", "namespace", OUTSIDE)]  # fmt: skip
    found = [f"{kind} {name}" for space, kind, name in asked
             if target.kubectl("-n", space, "get", kind, name, "--ignore-not-found", "-o", "name").stdout.strip()]  # fmt: skip
    return found + (["proof policies in the rules of the API server"] if approved_for_now(target) else [])


def remove(target: Target) -> None:
    """The open rule first. A step that fails does not stop the others; whatever is left at the end is an error."""

    def delete(space: str, *what: str) -> None:
        target.kubectl("-n", space, "delete", *what, "--ignore-not-found", check=False)

    delete(MONITORING, "networkpolicy", "proof-talker")
    delete(SHOP, "networkpolicy", *ways())
    for name, space in PLACES.items():
        delete(space, "pod", name, "--grace-period=1")
    delete("default", "namespace", OUTSIDE)
    if approved_for_now(target):
        admission.apply(target)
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
        admission.apply(target, admission.text(ways()))  # five more names; every other rule stays
        for manifest in (TALKER, *(admission.policy(name, spec) for name, spec in ways().items())):
            target.create(manifest)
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
