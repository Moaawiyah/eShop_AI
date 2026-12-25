#!/usr/bin/env python3
"""Run a command and keep its console output for the log leakage scan (SHOP-082; AC-036).

    python3 scripts/log_leak_run.py --log DIR/vitest.log [--secrets FILE] -- command args...
    python3 scripts/log_leak_run.py --secrets FILE --env-file stack.env

The second form runs nothing: it records the secret-named values of an env file.

stdout and stderr are shown as they arrive and appended to `--log`; the exit status is the
command's. With `--secrets`, the values the scan searches for are appended to that private file
(mode 0600, never uploaded): the values of the environment's secret-named variables, and three
random canaries handed to the command in `LOG_LEAK_CANARY_PASSWORD`, `_TOKEN` and `_SESSION`.
A command that dumps its environment therefore fails the scan. Standard library only.
"""

from __future__ import annotations

import argparse
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

SECRET_NAME = re.compile(
    r"PASSWORD|PASSPHRASE|SECRET|TOKEN|SALT|CREDENTIAL|API_?KEY|PRIVATE_?KEY|ENCRYPTION_KEY"
)
CANARY_NAMES = ("PASSWORD", "TOKEN", "SESSION")


def record(path: Path, values: dict[str, str]) -> None:
    """Append `label<TAB>value` lines to a file only this user can read."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.writelines(
            f"{name}\t{value}\n" for name, value in values.items() if not set("\t\r\n") & set(value)
        )


def secret_environment(environment: dict[str, str]) -> dict[str, str]:
    return {n: v for n, v in environment.items() if v and SECRET_NAME.search(n.upper())}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--log", type=Path)
    parser.add_argument("--secrets", type=Path)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("command", nargs="*")
    args = parser.parse_args(argv)
    if args.env_file:
        if not args.secrets or args.command:
            parser.error("--env-file takes --secrets and no command")
        lines = args.env_file.read_text(encoding="utf-8").splitlines()
        values = dict(line.split("=", 1) for line in lines if "=" in line and line[0] != "#")
        record(args.secrets, secret_environment(values))
        return 0
    if not args.log or not args.command:
        parser.error("--log and a command are required")
    environment = dict(os.environ)
    if args.secrets:
        canaries = {
            f"LOG_LEAK_CANARY_{name}": f"cnry-{name.lower()}-{secrets.token_hex(16)}"
            for name in CANARY_NAMES
        }
        environment.update(canaries)
        record(args.secrets, {**secret_environment(environment), **canaries})
    args.log.parent.mkdir(parents=True, exist_ok=True)
    with args.log.open("ab") as log, subprocess.Popen(  # noqa: S603 - the CI step's own command
        args.command, env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    ) as process:
        for line in process.stdout or ():
            log.write(line)
            sys.stdout.buffer.write(line)
            sys.stdout.flush()
    return process.returncode if process.returncode >= 0 else 128 - process.returncode


if __name__ == "__main__":
    sys.exit(main())
