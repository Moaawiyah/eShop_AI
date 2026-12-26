"""Shared set-up of the backup/restore script tests."""

import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
BACKUP = str(ROOT / "scripts" / "db_backup.sh")
RESTORE = str(ROOT / "scripts" / "db_restore.sh")
NAME = "shop-eshop-20261224T000000Z.dump"


def default_signals() -> None:
    """A shell cannot trap a signal that was already ignored when it started."""
    for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        signal.signal(number, signal.SIG_DFL)


class ScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        stub = pathlib.Path(__file__).with_name("db_stub.py")
        (self.tmp / "docker").write_text(f'#!/bin/sh\nexec {sys.executable} -I {stub} "$@"\n')
        (self.tmp / "docker").chmod(0o755)
        self.seed({"eshop": 1})
        self.dump = self.tmp / NAME
        self.dump.write_text("PGDMP data END")
        self.dump.chmod(0o600)
        self.backups = self.tmp / "backups"

    def seed(self, databases: dict[str, int]) -> None:
        (self.tmp / "state.json").write_text(json.dumps({"dbs": databases, "next": 2}))

    def databases(self) -> dict[str, int]:
        return json.loads((self.tmp / "state.json").read_text())["dbs"]

    def env(self, **stub: str) -> dict[str, str]:
        return {**os.environ, **stub, "PATH": f"{self.tmp}:{os.environ['PATH']}", "STUB": str(self.tmp)}

    def calls(self) -> list[str]:
        log = self.tmp / "calls"
        return log.read_text().splitlines() if log.exists() else []

    def index(self, text: str) -> int:
        return next(i for i, call in enumerate(self.calls()) if text in call)

    def run_script(self, *args: str, stdin: str = "", **stub: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", *args], input=stdin, env=self.env(**stub), capture_output=True, text=True, timeout=60
        )

    def restore(self, *options: str, stdin: str = "shop\n", **stub: str) -> subprocess.CompletedProcess[str]:
        return self.run_script(RESTORE, "shop", str(self.dump), *options, stdin=stdin, **stub)

    def signalled(self, number: int, step: str) -> subprocess.CompletedProcess[str]:
        """Sends the signal to the whole process group, as a terminal does, while `step` is running."""
        process = subprocess.Popen(
            ["bash", RESTORE, "shop", str(self.dump)], env=self.env(STUB_HANG=step), text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=True, preexec_fn=default_signals,
        )
        assert process.stdin and process.stdout
        head = ""
        if step == "confirm":
            head = process.stdout.readline() + process.stdout.readline()
            time.sleep(0.5)
        else:
            process.stdin.write("shop\n")
            process.stdin.flush()
            deadline = time.monotonic() + 30
            while not (self.tmp / "hung").exists():
                self.assertLess(time.monotonic(), deadline, f"never reached {step}")
                self.assertIsNone(process.poll(), f"ended before {step}")
                time.sleep(0.02)
        os.killpg(process.pid, number)
        out, err = process.communicate(timeout=30)
        return subprocess.CompletedProcess(process.args, process.returncode, head + out, err)
