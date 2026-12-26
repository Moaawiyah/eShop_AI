"""Samples memory and CPU of the cluster and of all of Docker about once a second.

`node` is the working set of the kind node: everything the cluster needs. `docker` is all memory in use in
Docker, so it decides whether 8 GB is enough. `others` is the difference: the other stacks on this computer
and Docker's own share. `cpu` is the use of the node in CPU cores.
"""

from __future__ import annotations

import threading
import time

from .core import Target

MIB = 1024 * 1024
SAMPLE = (
    "cat /sys/fs/cgroup/memory.current; grep -w inactive_file /sys/fs/cgroup/memory.stat; "
    "grep -E 'MemTotal|MemAvailable' /proc/meminfo; grep -w usage_usec /sys/fs/cgroup/cpu.stat"
)


class Sampler:
    """Measures while the `with` block runs."""

    def __init__(self, target: Target) -> None:
        self.target = target
        self.node: list[float] = []
        self.docker: list[float] = []
        self.cpu: list[tuple[float, int]] = []  # time, CPU microseconds used so far
        self.stop = threading.Event()
        self.error: Exception | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _sample(self) -> None:
        current, inactive, total, available, used = (
            int(part.split()[-2] if part.endswith("kB") else part.split()[-1])
            for part in self.target.node_exec("sh", "-c", SAMPLE).strip().splitlines()
        )
        self.node.append((current - inactive) / MIB)
        self.docker.append((total - available) / 1024)
        self.cpu.append((time.monotonic(), used))

    def _run(self) -> None:
        try:
            while not self.stop.is_set():
                self._sample()
                time.sleep(0.8)
        except Exception as error:  # a thread would swallow it; a measurement with a gap must fail
            self.error = error

    def __enter__(self) -> Sampler:
        self.thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop.set()
        self.thread.join()
        if self.error:
            raise RuntimeError("the memory measurement stopped early") from self.error

    def summary(self) -> dict[str, float]:
        result: dict[str, float] = {"samples": len(self.node)}
        others = [docker - node for docker, node in zip(self.docker, self.node, strict=True)]
        for name, values in (("node", self.node), ("others", others), ("docker", self.docker)):
            result |= {f"{name}_mean": round(sum(values) / len(values)), f"{name}_peak": round(max(values))}
        cores = [(b[1] - a[1]) / 1e6 / (b[0] - a[0]) for a, b in zip(self.cpu, self.cpu[1:], strict=False)]
        if cores:
            total = (self.cpu[-1][1] - self.cpu[0][1]) / 1e6 / (self.cpu[-1][0] - self.cpu[0][0])
            result |= {"cpu_mean": round(total, 2), "cpu_peak": round(max(cores), 2)}
        return result
