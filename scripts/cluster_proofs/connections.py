"""Counts the connections to PostgreSQL twice a second (K8), through one session of the superuser in its pod."""

from __future__ import annotations

import subprocess
import threading
import time

from .core import NAMESPACE, Target

LIMIT = 33  # by the settings of the chart: tests/charts/test_charts.py works it out
QUERY = ("select count(*) filter (where usename in ('eshop_app', 'eshop_migrator')), count(*) from pg_stat_activity "
         "where backend_type = 'client backend' and pid <> pg_backend_pid();")  # fmt: skip


class Connections:
    """Measures while the `with` block runs. A gap in the measurement is an error, not a low value."""

    def __init__(self, target: Target) -> None:
        self.command = ["kubectl", f"--kubeconfig={target.state / 'kubeconfig'}", f"--context=kind-{target.cluster}",
                        "-n", NAMESPACE, "exec", "-i", "postgres-0", "--", "psql", "--no-psqlrc", "-At",
                        "--username=postgres"]  # fmt: skip
        self.application: list[int] = []
        self.all: list[int] = []
        self.stop = threading.Event()
        self.failed = False
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        with subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as session:
            assert session.stdin and session.stdout
            while not self.stop.is_set():
                try:
                    session.stdin.write(QUERY + "\n")
                    session.stdin.flush()
                    application, total = map(int, session.stdout.readline().split("|"))
                except (OSError, ValueError):
                    self.failed = True
                    break
                self.application.append(application)
                self.all.append(total)
                time.sleep(0.5)

    def __enter__(self) -> Connections:
        self.thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop.set()
        self.thread.join()
        if self.failed or not self.all:
            raise RuntimeError("the count of the database connections stopped early")

    def summary(self) -> dict[str, float]:
        return {"application_connections_peak": max(self.application), "connections_peak": max(self.all),
                "connections_mean": round(sum(self.all) / len(self.all), 1)}  # fmt: skip
