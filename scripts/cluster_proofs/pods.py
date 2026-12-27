"""The helper pods of the proofs, as strict as the real ones: the namespaces refuse anything else."""

from __future__ import annotations

from typing import Any

from .core import COMPONENT, NAMESPACE, OUTSIDE, local_image

LOCKED = {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}}
LISTEN_PORT = 8080
# Accepts connections and closes them, until it is told to stop.
LISTENER = f"""
import signal, socket
signal.signal(signal.SIGTERM, lambda *_: exit(0))
server = socket.create_server(("", {LISTEN_PORT}))
while True:
    server.accept()[0].close()
"""


def pod(
    name: str, *, component: str = "stranger", namespace: str = NAMESPACE, run_as: int = 10001, image: str = "",
    links: bool = False, **container: Any,
) -> dict[str, Any]:  # fmt: skip
    return {
        "apiVersion": "v1", "kind": "Pod",
        "metadata": {"name": name, "namespace": namespace, "labels": {COMPONENT: component}},
        "spec": {
            "restartPolicy": "Never", "enableServiceLinks": links, "automountServiceAccountToken": False,
            "securityContext": {"runAsUser": run_as, "runAsNonRoot": run_as != 0,
                                "seccompProfile": {"type": "RuntimeDefault"}},
            "containers": [{"name": "probe", "image": image or local_image("REDIS_IMAGE"),
                            "imagePullPolicy": "Never", "securityContext": LOCKED,
                            "resources": {"requests": {"cpu": "10m", "memory": "16Mi"}, "limits": {"memory": "256Mi"}},
                            **container}],
        },
    }  # fmt: skip


def helpers(tag: str) -> list[dict[str, Any]]:
    """The label decides what the policies allow. `as-migrate` stands for the migration, which has ended by then;
    `talker` may open any connection, so only the rules of the receiver can stop it; the rest are intruders."""
    image, command = f"eshop-local/backend:{tag}", ["python", "-c", LISTENER]
    return [
        pod("as-migrate", component="migrate", image=image, command=command),
        pod("stranger", image=image, command=command),
        pod("talker", component="talker", image=image, command=command),
        pod("outsider", component="frontend", namespace=OUTSIDE, image=image, command=command),
    ]


def talker_policy() -> dict[str, Any]:
    return {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy",
            "metadata": {"name": "proof-talker", "namespace": NAMESPACE},
            "spec": {"podSelector": {"matchLabels": {COMPONENT: "talker"}}, "policyTypes": ["Egress"], "egress": [{}]}}  # fmt: skip
