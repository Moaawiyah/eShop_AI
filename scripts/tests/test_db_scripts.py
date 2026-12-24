"""db_backup.sh and db_restore.sh (RELEASE_CHECKLIST.md section 4.1) against a stubbed `docker`."""

import shutil
import signal
import stat
import unittest

from db_case import BACKUP, NAME, ScriptCase


class BackupTests(ScriptCase):
    def backup(self, project: str = "shop", **stub: str):
        return self.run_script(BACKUP, project, str(self.backups), **stub)

    def test_writes_a_private_verified_file_for_that_project(self) -> None:
        result = self.backup()
        self.assertEqual(result.returncode, 0, result.stderr)
        [dump] = self.backups.iterdir()
        self.assertEqual(result.stdout.strip(), str(dump))
        self.assertRegex(dump.name, r"^shop-eshop-\d{8}T\d{6}Z\.dump$")
        self.assertEqual(stat.S_IMODE(dump.stat().st_mode), 0o600)
        self.assertTrue(any("pg_restore -f /dev/null" in call for call in self.calls()))

    def test_a_failed_or_truncated_dump_leaves_no_file(self) -> None:
        for stub in ({"STUB_DUMP_FAILS": "1"}, {"STUB_DUMP": "PGDMP cut off"}, {"STUB_DUMP": ""}):
            result = self.backup(**stub)
            self.assertNotEqual(result.returncode, 0, stub)
            self.assertEqual(list(self.backups.iterdir()), [], stub)

    def frozen_name(self):
        (self.tmp / "date").write_text("#!/bin/sh\necho 20261224T000000Z\n")
        (self.tmp / "date").chmod(0o755)
        self.backups.mkdir()
        return self.backups / NAME

    def test_an_existing_backup_is_never_overwritten(self) -> None:
        target = self.frozen_name()
        target.write_text("earlier backup")
        self.assertNotEqual(self.backup().returncode, 0)
        self.assertEqual(target.read_text(), "earlier backup")
        self.assertEqual(list(self.backups.iterdir()), [target])

    def test_a_backup_appearing_at_the_last_moment_is_not_overwritten(self) -> None:
        target = self.frozen_name()
        (self.tmp / "ln").write_text('#!/bin/sh\necho "other backup" > "$2"\nexec /bin/ln "$@"\n')
        (self.tmp / "ln").chmod(0o755)
        self.assertNotEqual(self.backup().returncode, 0)
        self.assertEqual(target.read_text(), "other backup\n")

    def test_a_symlinked_target_is_refused(self) -> None:
        for points_to in (self.tmp / "elsewhere", self.tmp / "nowhere"):
            if not self.backups.exists():
                target = self.frozen_name()
                (self.tmp / "elsewhere").mkdir()
            target.unlink(missing_ok=True)
            target.symlink_to(points_to)
            self.assertNotEqual(self.backup().returncode, 0, points_to.name)
        self.assertEqual(list((self.tmp / "elsewhere").iterdir()), [])
        self.assertFalse((self.tmp / "nowhere").exists())

    def test_a_project_that_is_not_running_is_refused(self) -> None:
        self.assertNotEqual(self.backup("other").returncode, 0)
        self.assertFalse(self.backups.exists())


class RestoreTests(ScriptCase):
    def assert_untouched(self, result, message: str) -> None:
        self.assertNotEqual(result.returncode, 0, message)
        self.assertEqual(self.databases(), {"eshop": 1}, message)
        self.assertFalse(any(call.startswith(("stop ", "restart ")) for call in self.calls()), message)
        self.assertFalse((self.tmp / "lock").exists(), message)

    def test_restores_aside_then_stops_the_application_then_swaps(self) -> None:
        result = self.restore()
        self.assertEqual(result.returncode, 0, result.stderr)
        databases = self.databases()
        self.assertEqual(databases.pop("eshop"), 2)
        [(aside, oid)] = databases.items()
        self.assertRegex(aside, r"^eshop_before_\d{14}$")
        self.assertEqual(oid, 1)
        swap = next(call for call in self.calls() if "RENAME" in call)
        self.assertLess(self.index("-d eshop_restore_"), self.index("stop cid-frontend"))
        self.assertLess(self.index("stop cid-worker"), self.index("RENAME"))
        self.assertLess(self.index("restart cid-redis"), self.index("RENAME"))
        self.assertLess(swap.index("pg_terminate_backend"), swap.index("RENAME"))
        self.assertRegex(swap, r'-c BEGIN; ALTER DATABASE "eshop" RENAME TO "eshop_before_\d+"; '
                               r'ALTER DATABASE "eshop_restore_\d+" RENAME TO "eshop"; COMMIT;$')
        self.assertIn("docker start cid-frontend cid-backend cid-worker", result.stdout)
        self.assertIn("/work/eshop/compose.yaml", result.stdout)
        self.assertIn(f"dropdb -U postgres {aside}", result.stdout)
        self.assertIn("personal data", result.stdout)
        self.assertFalse((self.tmp / "lock").exists())

    def test_the_definition_from_the_backup_is_applied_to_the_new_database(self) -> None:
        self.restore()
        definition = (self.tmp / "definition").read_text()
        self.assertRegex(definition, r'CREATE DATABASE "eshop_restore_\d+" WITH')
        self.assertRegex(definition, r'OWNER TO own;\nGRANT CONNECT ON DATABASE "eshop_restore_\d+" TO app;')
        self.assertNotIn("\\connect", definition)
        self.assertTrue(definition.startswith("\\restrict k\n"), "psql's guard against hidden commands")
        self.assertIn("\\unrestrict k", definition)

    def test_an_unanswered_container_query_stops_the_run_before_the_swap(self) -> None:
        """Otherwise old sessions would survive into the restored data, or the app would keep writing."""
        for service in ("backend", "redis"):
            self.seed({"eshop": 1})
            result = self.restore(STUB_PS_FAILS=service)
            self.assertNotEqual(result.returncode, 0, service)
            self.assertEqual(self.databases(), {"eshop": 1}, service)
            self.assertIn("docker start cid-frontend", result.stderr)

    def test_bad_input_is_refused_before_anything_changes(self) -> None:
        cases = {
            "truncated": (lambda: self.dump.write_text("PGDMP cut"), {}),
            "empty": (lambda: self.dump.write_text(""), {}),
            "writable by others": (lambda: self.dump.chmod(0o620), {}),
            "another database": (lambda: None, {"STUB_ARCHIVE_DB": "other"}),
            "not confirmed": (lambda: None, {"stdin": "yes\n"}),
            "closed input": (lambda: None, {"stdin": ""}),
        }
        for message, (spoil, how) in cases.items():
            self.dump.write_text("PGDMP data END")
            self.dump.chmod(0o600)
            spoil()
            self.assert_untouched(self.restore(**how), message)

    def test_a_dump_owned_by_someone_else_is_refused(self) -> None:
        self.dump = self.dump.parent / "/etc/hosts"
        result = self.restore("--other-project")
        self.assert_untouched(result, "not owned")
        self.assertIn("not yours", result.stderr)

    def test_a_backup_of_another_project_needs_the_option(self) -> None:
        self.dump = self.dump.rename(self.tmp / "elsewhere-eshop-20261224T000000Z.dump")
        result = self.restore()
        self.assert_untouched(result, "foreign name")
        self.assertIn("--other-project", result.stderr)
        result = self.restore("--other-project")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_failed_restore_or_check_removes_only_the_new_database(self) -> None:
        for stub in ({"STUB_RESTORE_FAILS": "1"}, {"STUB_CHECK": "f"}):
            self.seed({"eshop": 1})
            result = self.restore(**stub)
            self.assert_untouched(result, str(stub))
            self.assertIn("'eshop' is unchanged", result.stderr)

    def test_a_missing_database_does_not_block_a_restore(self) -> None:
        self.seed({})
        result = self.restore()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.databases(), {"eshop": 2})
        self.assertNotIn("_before_", result.stdout)

    def test_a_reconnecting_client_is_retried_and_never_blocks_the_live_database(self) -> None:
        result = self.restore(STUB_BUSY="2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.seed({"eshop": 1})
        result = self.restore(STUB_BUSY="9")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.databases(), {"eshop": 1})
        self.assertIn("docker start cid-frontend cid-backend cid-worker", result.stderr)
        self.assertFalse(any("ALLOW_CONNECTIONS" in call for call in self.calls()))

    def test_only_one_restore_of_a_project_at_a_time(self) -> None:
        (self.tmp / "lock").mkdir()
        (self.tmp / "lock" / "owner").write_text("another\n")
        result = self.restore()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.databases(), {"eshop": 1})
        self.assertFalse(any(call.startswith("stop ") for call in self.calls()))
        self.assertTrue((self.tmp / "lock" / "owner").exists())


class SignalTests(ScriptCase):
    def test_ctrl_c_during_the_checks_is_not_swallowed(self) -> None:
        result = self.signalled(signal.SIGINT, "verify")
        self.assertEqual(result.returncode, 130, result.stdout)
        self.assertIn("nothing was changed", result.stderr)
        self.assertEqual(self.databases(), {"eshop": 1})

    def test_a_signal_during_the_clean_up_releases_the_lock_and_fails(self) -> None:
        for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=number.name):
                self.seed({"eshop": 1})
                (self.tmp / "hung").unlink(missing_ok=True)
                result = self.signalled(number, "release")
                self.assertFalse((self.tmp / "lock").exists(), "lock left behind")
                self.assertNotEqual(result.returncode, 0, "the && chain must stop")
                self.assertEqual(self.databases()["eshop"], 2)
                self.assertIn("'eshop' holds the backup", result.stderr)

    def test_every_signal_at_every_step_leaves_a_whole_database_and_fails(self) -> None:
        steps = ("confirm", "create", "restore", "stop", "redis", "swap-before", "swap-after")
        for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            for step in steps:
                with self.subTest(signal=number.name, step=step):
                    self.seed({"eshop": 1})
                    shutil.rmtree(self.tmp / "lock", ignore_errors=True)
                    (self.tmp / "hung").unlink(missing_ok=True)
                    result = self.signalled(number, step)
                    self.assertNotEqual(result.returncode, 0, "the && chain must stop")
                    self.assertNotIn("nothing was changed", result.stderr)  # only before the confirmation
                    databases = self.databases()
                    self.assertFalse([name for name in databases if "_restore_" in name], databases)
                    self.assertFalse((self.tmp / "lock").exists())
                    if step == "swap-after":
                        self.assertEqual(databases["eshop"], 2)
                        self.assertIn("after the swap", result.stderr)
                        self.assertIn(1, databases.values())
                    else:
                        self.assertEqual(databases, {"eshop": 1})
                        self.assertIn("'eshop' is unchanged", result.stderr)
                    if step in ("stop", "redis", "swap-before", "swap-after"):
                        self.assertIn("docker start cid-", result.stderr)


if __name__ == "__main__":
    unittest.main()
