"""kubectl and Helm access and the proof report. Standard library only."""

from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
MANIFESTS = REPO / "deployment" / "kubernetes" / "proofs"
NAMESPACE = "eshop-proofs"
OUTSIDE = "eshop-proofs-outside"
COMPONENT = "app.kubernetes.io/component"


def pins() -> dict[str, str]:
    """The pinned versions and images (versions.env)."""
    lines = (MANIFESTS.parent / "versions.env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def local_image(key: str) -> str:
    """The name under which scripts/cluster.sh loads a pinned upstream image into the node."""
    return "eshop-local/" + pins()[key].split("@")[0]


@dataclass(frozen=True)
class Target:
    """The one cluster the proofs may touch: own kubeconfig and an explicit context in every call."""

    cluster: str
    port: int
    state: Path

    @property
    def node(self) -> str:
        return f"{self.cluster}-control-plane"

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def image_tag(self) -> str:
        return (self.state / "image-tag").read_text(encoding="utf-8").strip()

    def kubectl(
        self, *args: str, stdin: str | None = None, check: bool = True, timeout: float = 240
    ) -> subprocess.CompletedProcess[str]:
        command = ["kubectl", f"--kubeconfig={self.state / 'kubeconfig'}", f"--context=kind-{self.cluster}", *args]
        result = subprocess.run(command, input=stdin, capture_output=True, text=True, timeout=timeout, check=False)
        if check and result.returncode != 0:
            # Arguments only: `stdin` may hold a Secret and is never shown.
            raise RuntimeError(f"kubectl {' '.join(args)}: {result.stderr.strip()[-800:]}")
        return result

    def helm_command(self, *args: str) -> list[str]:
        return ["helm", f"--kubeconfig={self.state / 'kubeconfig'}", f"--kube-context=kind-{self.cluster}",
                f"--namespace={NAMESPACE}", *args]  # fmt: skip

    def helm(self, *args: str, check: bool = True, timeout: float = 960) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(self.helm_command(*args), capture_output=True, text=True, timeout=timeout, check=False)
        if check and result.returncode != 0:
            raise RuntimeError(f"helm {' '.join(args[:3])}: {result.stderr.strip()[-800:]}")
        return result

    def get(self, *args: str, namespace: str = NAMESPACE) -> dict[str, Any]:
        loaded: dict[str, Any] = json.loads(self.kubectl("-n", namespace, "get", *args, "-o", "json").stdout)
        return loaded

    def node_exec(self, *args: str) -> str:
        return subprocess.run(
            ["docker", "exec", self.node, *args], capture_output=True, text=True, timeout=60, check=True
        ).stdout

    def python(self, pod: str, code: str, *args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
        """Runs Python inside a pod of the backend image. A secret belongs into `stdin`, never into `args`."""
        return self.kubectl("-n", NAMESPACE, "exec", "-i", pod, "--", "python", "-c", code, *args, stdin=stdin, check=False)

    def create(self, manifest: dict[str, Any], *, check: bool = True) -> subprocess.CompletedProcess[str]:
        """`create`, not `apply`: apply would copy a Secret into an annotation."""
        return self.kubectl("create", "-f", "-", stdin=json.dumps(manifest), check=check)


@dataclass
class Check:
    proof: str
    name: str
    passed: bool
    detail: str = ""


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)
    measurements: dict[str, Any] = field(default_factory=dict)
    logs: list[str] = field(default_factory=list)  # of pods that a proof replaces; never written to the result file
    private: set[str] = field(default_factory=set)  # secrets that a proof made or saw; only searched for, never written

    def add(self, proof: str, name: str, passed: bool, detail: str = "") -> bool:
        self.checks.append(Check(proof, name, passed, detail))
        print(f"{'ok  ' if passed else 'FAIL'} [{proof}] {name}{f' - {detail}' if detail else ''}", flush=True)
        return passed

    @property
    def failed(self) -> list[Check]:
        return [check for check in self.checks if not check.passed]

    def write(self, path: Path) -> None:
        data = {"checks": [asdict(check) for check in self.checks], "measurements": self.measurements}
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def wait_until(condition: Callable[[], bool], seconds: float, pause: float = 1.0) -> bool:
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(pause)
    return True
