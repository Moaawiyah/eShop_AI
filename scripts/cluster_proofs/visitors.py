"""Two containers beside the cluster, in the Docker network of the node. Each has its own address outside the pod
range, so to the cluster they are two visitors; as targets they are "the internet": a mail server on port 25,
and port 80, to which the node also sends 169.254.169.254, the address where clouds answer with credentials."""

from __future__ import annotations

import subprocess
from types import TracebackType

from .core import Target
from .lifecycle import docker

METADATA = "169.254.169.254"
SERVER = """
import signal, socket, threading
signal.signal(signal.SIGTERM, lambda *_: exit(0))
def serve(port):
    server = socket.create_server(("", port))
    while True:
        server.accept()[0].close()
for port in (25, 80):
    threading.Thread(target=serve, args=(port,), daemon=True).start()
print("ready", flush=True)
signal.pause()
"""


class Visitors:
    def __init__(self, target: Target) -> None:
        self.target = target
        self.names = [f"{target.node}-visitor-{letter}" for letter in "ab"]
        self.redirect = ["PREROUTING", "-d", METADATA, "-p", "tcp", "--dport", "80", "-j", "DNAT", "--to-destination"]
        self.address = self.node = ""

    def __enter__(self) -> Visitors:
        self.close()  # what a killed run left behind
        try:
            self._start()
        except BaseException:
            self.close()
            raise
        return self

    def _start(self) -> None:
        for name in self.names:
            docker("run", "--detach", "--name", name, "--network", "kind", "--memory", "64m", "--read-only",
                   "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pull", "never",
                   f"eshop-local/backend:{self.target.image_tag}", "python", "-c", SERVER)  # fmt: skip
        self.address, self.node = self._address(self.names[0]), self._address(self.target.node)
        self.target.node_exec("iptables", "-t", "nat", "-I", *self.redirect, f"{self.address}:80")

    def __exit__(self, *_: type[BaseException] | BaseException | TracebackType | None) -> None:
        self.close()

    def close(self) -> None:
        """The containers go even if the node is gone and its redirects can't be read."""
        try:
            for rule in self.target.node_exec("iptables", "-t", "nat", "-S", "PREROUTING").splitlines():
                if f" -d {METADATA}/32 " in rule and " -j DNAT " in rule:  # whatever address an older run had
                    self.target.node_exec("iptables", "-t", "nat", "-D", *rule.split()[1:])
        finally:
            self.stop()

    def _address(self, name: str) -> str:
        return docker("inspect", "--format", "{{.NetworkSettings.Networks.kind.IPAddress}}", name)

    def stop(self) -> None:
        subprocess.run(["docker", "rm", "--force", *self.names], capture_output=True, check=False)

    @property
    def base(self) -> str:
        """The storefront as these visitors reach it: the port of the node, not the one on this computer."""
        return f"http://{self.node}:30080"

    def python(self, number: int, code: str, *args: str) -> subprocess.CompletedProcess[str]:
        command = ["docker", "exec", self.names[number], "python", "-c", code, *args]
        return subprocess.run(command, capture_output=True, text=True, timeout=240, check=False)
