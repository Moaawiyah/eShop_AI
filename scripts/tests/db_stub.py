"""A stand-in for the `docker` CLI: just enough of one PostgreSQL stack for the backup scripts.

State (database name -> oid) is kept in $STUB/state.json, every call in $STUB/calls. STUB_HANG names
a step at which the call announces itself in $STUB/hung and then stalls, so a test can signal there.
"""

import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import time

STUB = pathlib.Path(os.environ["STUB"])
ENV = os.environ.get
ARGS = sys.argv[1:]
LINE = " ".join(ARGS).replace("\n", " ")


def state(new=None):
    path = STUB / "state.json"
    if new is None:
        return json.loads(path.read_text())
    path.write_text(json.dumps(new))


def hang(step):
    if ENV("STUB_HANG") == step:
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # like the docker CLI, which handles Ctrl-C itself
        (STUB / "hung").touch()
        time.sleep(3)


def psql():
    data = state()
    dbs = data["dbs"]
    if "-Atqc" in ARGS:
        sql = ARGS[-1]
        if oid := re.search(r"SELECT oid .* = '(.+)'", sql):
            print(dbs.get(oid[1], ""), end="")
        elif "alembic_version" in sql:
            print(ENV("STUB_CHECK", "t"))
        return 0
    if "-c" not in ARGS:  # the database definition arrives on stdin
        script = sys.stdin.read()
        (STUB / "definition").write_text(script)
        hang("create")
        data = state()
        data["dbs"][re.search(r'CREATE DATABASE "([^"]+)"', script)[1]] = data["next"]
        data["next"] += 1
        state(data)
        return 0
    hang("swap-before")
    if data.get("busy", int(ENV("STUB_BUSY", "0"))):
        data["busy"] = data.get("busy", int(ENV("STUB_BUSY", "0"))) - 1
        state(data)
        return 1
    data = state()
    for old, new in re.findall(r'ALTER DATABASE "([^"]+)" RENAME TO "([^"]+)"', ARGS[-1]):
        if old not in data["dbs"] or new in data["dbs"]:
            return 1
        data["dbs"][new] = data["dbs"].pop(old)
    state(data)
    hang("swap-after")
    return 0


def pg_restore():
    if "-f /dev/null" in LINE:
        hang("verify")
        return 0 if sys.stdin.buffer.read().endswith(b"END") else 1
    if "--create -l" in LINE:
        print(f";     dbname: {ENV('STUB_ARCHIVE_DB', 'eshop')}\n1; 1262 2 DATABASE - eshop own")
    elif "--create -L" in LINE:
        print('\\restrict k\n\\connect x\nCREATE DATABASE eshop WITH TEMPLATE = template0;\nALTER DATABASE eshop OWNER TO own;\n'
              "GRANT CONNECT ON DATABASE eshop TO app;\n\\connect eshop\n\\unrestrict k")
    else:
        sys.stdin.buffer.read()
        hang("restore")
        return int(bool(ENV("STUB_RESTORE_FAILS")))
    return 0


def main():
    with (STUB / "calls").open("a") as calls:
        calls.write(LINE + "\n")
    if ARGS[0] == "ps":
        service = re.search(r"service=(\S+)", LINE)[1]
        if service == ENV("STUB_PS_FAILS"):
            return 1
        if "project=shop " in LINE and service != "migrate":
            print(f"cid-{service}")
    elif ARGS[0] == "inspect":
        print("/work/eshop/compose.yaml")
    elif ARGS[0] in ("stop", "restart"):
        hang("stop" if ARGS[0] == "stop" else "redis")
    elif "printenv" in ARGS:
        print("eshop")
    elif "pg_dump" in ARGS:
        sys.stdout.write(ENV("STUB_DUMP", "PGDMP data END"))
        return int(bool(ENV("STUB_DUMP_FAILS")))
    elif "pg_restore" in ARGS:
        return pg_restore()
    elif "psql" in ARGS:
        return psql()
    elif "dropdb" in ARGS:
        data = state()
        data["dbs"].pop(ARGS[-1], None)
        state(data)
    elif "sh" in ARGS:  # the lock: run the real shell command against a directory of the test
        if "rm -r" in LINE and ENV("STUB_HANG") == "release":
            (STUB / "hung").touch()
            for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
                signal.signal(number, signal.SIG_DFL)  # docker dies of them even if its parent ignores them
            time.sleep(2)
        return subprocess.run(["sh", "-c", ARGS[-1].replace("/tmp/db_restore.lock", str(STUB / "lock"))]).returncode
    return 0


sys.exit(main())
