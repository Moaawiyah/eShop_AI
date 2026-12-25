"""Negative test of the log leakage scan (SHOP-082; AC-036): a leak written through the
application's own formatter is found by `scripts/log_leak_scan.py`, which never prints it."""

from __future__ import annotations

import io
import json
import logging
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from app.core.logging import JsonFormatter
from tests.log_leak_capture import Collector, State, capture_process_output

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import log_leak_scan
from log_leak_scan_canaries import canary as log_leak_scan_canary

# Canaries are derived at run time (deterministic) so no secret-looking literal sits in the repo.
PASSWORD = log_leak_scan_canary("password")
SESSION_ID = log_leak_scan_canary("session")
BEARER = log_leak_scan_canary("bearer")


def test_the_scan_fails_on_leaked_canaries_and_masks_them(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("tests.leak_scan_negative")
    logger.addHandler(handler)
    logger.propagate = False  # the deliberate leaks must not reach the whole-suite scan
    try:
        # Redaction is by key; secrets pasted into the message text are exactly what it cannot see.
        logger.warning("sign-in failed for password %s", PASSWORD)
        logger.warning("session lookup failed eshop_session=%s", SESSION_ID)
        logger.warning("upstream rejected Authorization: Bearer %s", BEARER)
        logger.warning("clean line", extra={"password": PASSWORD})  # redacted by key: no finding
    finally:
        logger.removeHandler(handler)
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "leaky.log").write_text(stream.getvalue())
    secrets = tmp_path / "secrets.txt"
    secrets.write_text(f"password\t{PASSWORD}\nsession\t{SESSION_ID}\nbearer\t{BEARER}\n")
    report = tmp_path / "report.json"

    out = io.StringIO()
    with redirect_stdout(out):
        code = log_leak_scan.main(
            ["--secrets-file", str(secrets), "--report", str(report), str(tmp_path / "logs")]
        )

    assert code == 1
    findings = json.loads(report.read_text())["findings"]
    assert {f["line"] for f in findings} == {1, 2, 3}  # the redacted fourth line is clean
    for secret in (PASSWORD, SESSION_ID, BEARER):
        assert secret not in out.getvalue()
        assert secret not in report.read_text()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("source", ["worker", "mcp-server"])
def test_a_secret_printed_by_a_spawned_process_fails_the_scan(
    source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    logs, secrets = tmp_path / "logs", tmp_path / "secrets.txt"
    logs.mkdir()
    collector = Collector(secrets)  # a private one: the canary must not reach the session's file
    monkeypatch.setattr(State, "collector", collector)
    monkeypatch.setenv("LOG_LEAK_SCAN_DIR", str(logs))
    environment = {"REDIS_PASSWORD": PASSWORD}
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            "import os, sys; print(os.environ['REDIS_PASSWORD'], file=sys.stderr)",
        ],
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )

    capture_process_output(source, child.stderr, environment)
    collector.close()
    code = log_leak_scan.main(
        ["--secrets-file", str(secrets), "--expect", f"{source}.log", str(logs)]
    )

    output = capsys.readouterr().out
    assert code == 1
    assert f"{source}.log:1: secret [env:REDIS_PASSWORD]" in output
    assert PASSWORD not in output
