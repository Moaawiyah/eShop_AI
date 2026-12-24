"""scripts/db_backup.sh and db_restore.sh (rel-01) with a stub `docker`: a failure never costs data."""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
# A "dump" is complete only if it ends with END. Only project `shop` has containers.
DOCKER = r"""#!/usr/bin/env bash
set -u
echo "$*" >> "$STUB/calls"
case "$1" in
  ps) all="$*"; case "$all" in *"project=shop "*) echo "cid-${all##*service=}" ;; esac ;;
  stop|restart) ;;
  exec)
    shift; [ "$1" = -i ] && shift; shift
    case "$*" in
      "printenv POSTGRES_APP_DB") echo "${STUB_DB:-eshop}" ;;
      pg_dump*) printf '%s' "${STUB_DUMP-data END}"; [ -z "${STUB_DUMP_FAILS:-}" ] ;;
      "pg_restore -f /dev/null") [[ "$(cat)" == *END ]] ;;
      "pg_restore -l") cat > /dev/null; echo ";     dbname: ${STUB_ARCHIVE_DB:-${STUB_DB:-eshop}}" ;;
      pg_restore*--create*) cat > /dev/null; [ -z "${STUB_RESTORE_FAILS:-}" ] ;;
      psql*|dropdb*) ;;
      *) exit 9 ;;
    esac ;;
  *) exit 9 ;;
esac
"""


class Base(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "docker").write_text(DOCKER, encoding="utf-8")
        (self.root / "docker").chmod(0o755)
        self.backups = self.root / "backups"

    def script(self, name: str, *args: str, stdin: str = "", **env: str) -> subprocess.CompletedProcess[str]:
        full = {**os.environ, "PATH": f"{self.root}:{os.environ['PATH']}", "STUB": str(self.root), **env}
        return subprocess.run(["bash", str(SCRIPTS / name), *args], env=full, input=stdin,
                              capture_output=True, text=True)

    def calls(self) -> str:
        log = self.root / "calls"
        return log.read_text(encoding="utf-8") if log.exists() else ""


class BackupTests(Base):
    def backup(self, **env: str) -> subprocess.CompletedProcess[str]:
        return self.script("db_backup.sh", "shop", str(self.backups), **env)

    def test_the_file_names_project_database_and_time_and_is_private(self) -> None:
        result = self.backup(STUB_DB="shopdb")
        self.assertEqual(result.returncode, 0, result.stderr)
        (dump,) = self.backups.iterdir()
        self.assertRegex(dump.name, r"^shop-shopdb-\d{8}T\d{6}Z\.dump$")
        self.assertEqual(result.stdout.strip(), str(dump))
        self.assertEqual(stat.S_IMODE(dump.stat().st_mode), 0o600)
        self.assertIn("pg_dump -U postgres -Fc shopdb", self.calls())

    def test_a_failed_empty_or_truncated_dump_leaves_no_file_and_keeps_older_ones(self) -> None:
        self.backups.mkdir()
        old = self.backups / "shop-eshop-20260101T000000Z.dump"
        old.write_text("good END", encoding="utf-8")
        for env in ({"STUB_DUMP_FAILS": "1"}, {"STUB_DUMP": ""}, {"STUB_DUMP": "data EN"}):
            result = self.backup(**env)
            self.assertNotEqual(result.returncode, 0, env)
            self.assertEqual(list(self.backups.iterdir()), [old], env)
            self.assertEqual(old.read_text(encoding="utf-8"), "good END")

    def test_an_unknown_project_is_refused(self) -> None:
        self.assertNotEqual(self.script("db_backup.sh", "other", str(self.backups)).returncode, 0)
        self.assertNotIn("exec", self.calls())


class RestoreTests(Base):
    def dump(self, content: str = "data END") -> str:
        path = self.root / "a.dump"
        path.write_text(content, encoding="utf-8")
        return str(path)

    def restore(self, *args: str, stdin: str = "shop\n", **env: str) -> subprocess.CompletedProcess[str]:
        return self.script("db_restore.sh", *args, stdin=stdin, **env)

    def assert_untouched(self, result: subprocess.CompletedProcess[str]) -> None:
        self.assertNotEqual(result.returncode, 0, result.stdout)
        for word in ("stop", "restart", "RENAME", "dropdb", "--create"):
            self.assertNotIn(word, self.calls())

    def test_an_unusable_dump_changes_nothing(self) -> None:
        for content in ("", "data EN"):
            self.assert_untouched(self.restore("shop", self.dump(content)))
        self.assert_untouched(self.restore("shop", str(self.root / "missing.dump")))
        self.assert_untouched(self.restore("shop", self.dump(), STUB_ARCHIVE_DB="another"))

    def test_an_unconfirmed_or_unknown_project_changes_nothing(self) -> None:
        self.assert_untouched(self.restore("shop", self.dump(), stdin="yes\n"))
        self.assert_untouched(self.restore("shop", self.dump(), stdin=""))
        self.assert_untouched(self.restore("other", self.dump(), "--yes"))

    def test_restore_keeps_the_old_database_and_touches_only_this_project(self) -> None:
        result = self.restore("shop", self.dump(), STUB_DB="shopdb")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        calls = self.calls()
        order = [calls.index(w) for w in ("pg_restore -f /dev/null", "stop cid-", 'RENAME TO "shopdb_before_',
                                          "--create", "restart cid-redis")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn("dropdb", calls)
        self.assertIn('ALTER DATABASE "shopdb" RENAME', calls)
        for line in calls.splitlines():
            if line.startswith("ps "):
                self.assertIn("label=com.docker.compose.project=shop ", line)

    def test_a_failed_restore_puts_the_old_database_back(self) -> None:
        result = self.restore("shop", self.dump(), "--yes", STUB_RESTORE_FAILS="1")
        self.assertNotEqual(result.returncode, 0)
        calls = self.calls()
        self.assertRegex(calls, r'(?s)--create.*dropdb -U postgres --force --if-exists eshop.*RENAME TO "eshop"')
        self.assertNotIn("restart", calls)


if __name__ == "__main__":
    unittest.main()
