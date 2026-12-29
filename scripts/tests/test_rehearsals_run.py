"""The order of events in the rehearsals (SHOP-091), what they judge, and that the bad releases fit the charts. Without a
cluster and without the monitoring: what really happens is shown only by `scripts/cluster.sh rehearse`."""

from __future__ import annotations

import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cluster_proofs.core import REPO, Report
from gitops import source, unblock
from rehearsals import bad_releases, failures, github_down, rollback
from rehearsals.ledger import Attempt
from rehearsals.work import Work

HEAD = source.Source(source.LOCAL_REPOSITORY, "local", "a" * 40)


class Quiet(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.report = Report()

    def failed(self) -> list[str]:
        return [check.name for check in self.report.failed]


class FailureTests(Quiet):
    def rehearse(self, name: str, seen: Counter[int], seconds: float | None = 5.0) -> list[str]:
        """Runs one failure with everything replaced that needs a cluster; returns the events in their order."""
        events: list[str] = []
        people = mock.MagicMock()
        people.__enter__.return_value = people
        people.__exit__.side_effect = lambda *_: events.append("customers stop")
        people.everyone_ordered.side_effect = lambda *_: (events.append("ordered"), seconds)[1]  # type: ignore[func-returns-value]
        people.lose_answers.side_effect = lambda: events.append("answers lost")
        people.seen.return_value = seen
        work = mock.MagicMock(accepted=1, unclear=0)
        work.start.side_effect = lambda kind, *_: events.append(f"work {kind}".strip())
        work.finish.side_effect = lambda: events.append("asks again")

        @contextlib.contextmanager
        def inner(_: Any) -> Iterator[None]:
            events.append("away")
            yield
            events.append("back")

        with mock.patch.multiple(failures, Shoppers=mock.Mock(return_value=people), books=mock.DEFAULT, outages=mock.DEFAULT, Sampler=mock.MagicMock()) as fakes:
            fakes["outages"].processes.return_value = ["1"]
            fakes["outages"].signal.side_effect = lambda *args: events.append(args[1])
            rehearsal = failures.Rehearsal(mock.Mock(), self.report, ("p", "s"))
            with rehearsal.during(name, inner, work):
                events.append("alert")
            fakes["books"].prove_mails.assert_called_once_with(rehearsal.books, self.report, name, rehearsal.books.mails(), 1, 0, failures.FAILURES[name].effects)
            work.running.prove.assert_called_once_with(self.report, name, failures.FAILURES[name].effects)
        return events

    def test_customers_order_before_meanwhile_and_after(self) -> None:
        events = self.rehearse("database away", Counter({503: 9}))
        self.assertEqual(events, ["ordered", "work", "answers lost", "KILL", "away", "alert", "back", "ordered", "asks again", "customers stop"])
        self.assertEqual(self.failed(), [])

    def test_the_worker_is_stopped_in_the_middle_of_an_import(self) -> None:
        events = self.rehearse("worker away", Counter({200: 9, 201: 3}))
        self.assertLess(events.index("work import"), events.index("KILL"))
        self.assertEqual(self.failed(), [])

    def test_wrong_answers_and_a_slow_recovery_fail(self) -> None:
        for name, seen in (("database away", Counter({503: 9, 500: 1})), ("database away", Counter({201: 1})), ("worker away", Counter({503: 1})),
                           ("database away", Counter[int]())):  # fmt: skip
            self.report = Report()
            self.rehearse(name, seen)
            self.assertEqual(len(self.failed()), 1, seen)
        for seconds in (None, 61.0):
            self.report = Report()
            self.rehearse("database away", Counter({503: 1}), seconds)
            self.assertIn("customers order again within 60 s", self.failed())

    def test_one_failure_that_stops_does_not_stop_the_others(self) -> None:
        rounds, tried = mock.Mock(), list[str]()

        def one(_: Any, __: Any, causes: dict[str, Any], ___: Any) -> None:
            tried.extend(causes)
            if "failed import" in causes:
                raise RuntimeError("HTTP 502")

        rounds.run.side_effect = one
        with mock.patch.multiple(failures, monitoring=mock.Mock(return_value=rounds), Rehearsal=mock.DEFAULT, cause=mock.DEFAULT, replace=mock.DEFAULT) as fakes:
            failures.run(mock.Mock(), self.report, list(failures.FAILURES), ("p", "s"))
            compared = [call.args[1] for call in fakes["Rehearsal"].return_value.books.prove.call_args_list]
        self.assertEqual(compared, list(failures.FAILURES))  # the orders, also after the one that stopped
        self.assertEqual((tried, self.failed()), (list(failures.FAILURES), ["ran to its end"]))
        rounds.settle.assert_called_once()

    def test_answers_are_lost_on_purpose_before_the_monitoring_is_away(self) -> None:
        events: list[str] = []
        people, proofs = mock.MagicMock(), mock.Mock()
        people.__enter__.return_value = people
        people.lose_answers.side_effect = lambda: events.append("answers lost")
        people.everyone_ordered.return_value = 5.0
        people.seen.return_value = Counter({201: 3})
        proofs.prove_heartbeat.side_effect = lambda *_: events.append("away")
        with mock.patch.multiple(failures, Shoppers=mock.Mock(return_value=people), books=mock.DEFAULT) as fakes:
            failures.without_monitoring(mock.Mock(), self.report, proofs)
            fakes["books"].Books.return_value.prove.assert_called_once_with(self.report, failures.WATCHED, people.attempts, [])
        self.assertEqual((events, self.failed()), (["answers lost", "away"], []))

    def test_without_the_monitoring_it_refuses(self) -> None:
        with mock.patch.dict(sys.modules, {"monitoring": None, "monitoring.causes": None}), self.assertRaisesRegex(source.Refused, "monitoring"):
            failures.cause("Redis away", Work(mock.Mock()))

    def test_the_causes_come_from_the_monitoring(self) -> None:
        causes = mock.MagicMock(CAUSES={"Redis away": "theirs"})
        with mock.patch.dict(sys.modules, {"monitoring": types.ModuleType("monitoring"), "monitoring.causes": causes}):
            self.assertEqual(failures.cause("Redis away", Work(mock.Mock())), "theirs")
            for name in ("backend away", "failed import"):
                self.assertIsNot(failures.cause(name, Work(mock.Mock())), "theirs")


class RollbackTests(Quiet):
    def rehearsal(self) -> rollback.Rehearsal:
        with mock.patch.multiple(rollback, books=mock.DEFAULT, Shoppers=mock.DEFAULT):
            return rollback.Rehearsal(mock.Mock(), self.report, HEAD, mock.Mock())

    def test_the_longest_pause_counts(self) -> None:
        now = time.monotonic()
        for ages, good in (((90, 60, 30, 5), True), ((90, 20), False), ((), False)):
            self.report = Report()
            found = self.rehearsal()
            found.shoppers.attempts = [Attempt("c", "k", 1, "approved", 1, told_at=now - age) for age in ages]  # type: ignore[misc]
            found.shoppers.seen.return_value = Counter({201: 1})  # type: ignore[attr-defined]
            found.saw("x", now - 100, 60)
            self.assertEqual(not self.failed(), good, ages)

    def back(self, seconds: float, ordered: float | None, pods: list[str], changed: tuple[str, ...] = ()) -> bool:
        self.report = Report()
        found = self.rehearsal()
        found.shoppers.everyone_ordered.return_value = ordered  # type: ignore[attr-defined]
        clock = mock.Mock(monotonic=mock.Mock(side_effect=[0, 0, seconds]))
        with mock.patch.multiple(rollback, Sampler=mock.MagicMock(), tag_at=mock.Mock(), time=clock, verify=mock.Mock(pod_problems=mock.Mock(return_value=pods)),
                                 deployed=mock.Mock(problems=mock.Mock(return_value=list(changed)))):
            found.back("x", mock.Mock())
        return not self.failed()

    def test_the_time_of_the_rollback_is_the_whole_way_from_the_decision(self) -> None:
        self.assertTrue(self.back(139, 5.0, []))
        self.assertIn("1219", str(self.report.measurements["x: seconds of the whole way"]), "with every check, over the limit: must be told")
        self.assertFalse(self.back(140, 5.0, []))
        self.assertFalse(self.back(100, None, []))
        self.assertFalse(self.back(100, 5.0, ["backend: not ready"]))
        self.assertFalse(self.back(100, 5.0, [], ("Deployment/worker in eshop: not as in Git",)), "Argo CD would say Synced")

    def test_orders_and_mails_are_compared_at_the_end(self) -> None:
        people = mock.MagicMock()
        people.__enter__.return_value = people
        with mock.patch.multiple(rollback, books=mock.DEFAULT, Shoppers=mock.Mock(return_value=people), Commits=mock.MagicMock(), tag_at=lambda commit: commit,
                                 images=mock.DEFAULT, verify=mock.Mock(problems=mock.Mock(return_value=[])), migration=mock.Mock(side_effect=[1, 2, 2]),
                                 Work=mock.Mock(return_value=mock.Mock(accepted=1, unclear=2)), stops=mock.Mock(safely=lambda each: each)) as fakes,\
             mock.patch.object(rollback.Rehearsal, "back"), mock.patch.object(rollback.Rehearsal, "saw"):  # fmt: skip
            rollback.prove(mock.Mock(), HEAD, "b" * 40, self.report)
            ledger = fakes["books"].Books.return_value
            ledger.prove.assert_called_once_with(self.report, "rollback", people.attempts, [])
            fakes["books"].prove_mails.assert_called_once_with(ledger, self.report, "rollback", ledger.mails(), 1, 2, 120)

    def test_it_refuses_main_and_two_commits_with_the_same_images(self) -> None:
        with self.assertRaisesRegex(source.Refused, "test source"):
            rollback.prove(mock.Mock(), source.Source(source.REPOSITORY, "main", "a" * 40), "b" * 40, self.report)
        with mock.patch.object(rollback, "tag_at", return_value="c" * 12), self.assertRaisesRegex(source.Refused, "same images"):
            rollback.prove(mock.Mock(), HEAD, "b" * 40, self.report)


class BadReleaseTests(Quiet):
    def test_each_change_fits_the_chart(self) -> None:
        tag = source.read_tag((REPO / source.TAG_FILE).read_text(encoding="utf-8"))
        for name, release in bad_releases.releases(tag).items():
            commits = mock.Mock(folder=REPO, base="b")
            bad_releases.edited(commits, name, release)
            texts = commits.commit.call_args.kwargs
            for file, _, new in release.edits:
                self.assertEqual(texts[file.replace("/", "__")].count(new), 1, name)
            # Argo CD shows a commit that changes only the migration as Synced and runs nothing.
            self.assertTrue(any(not file.endswith("migrate.yaml") for file, _, _ in release.edits), name)

    def test_every_alert_exists(self) -> None:
        rules = (REPO / "monitoring" / "prometheus" / "alerts.yml").read_text(encoding="utf-8")
        for name, release in bad_releases.releases("a" * 12).items():
            self.assertIn(f"- alert: {release.alert.split()[0]}\n", rules, name)

    def alarm(self, firing: list[set[str]], mails: list[list[str]]) -> list[str]:
        """The states of the alerts and of the mailbox, one after another; the last one stays."""
        def steps(values: list[Any]) -> Any:
            return lambda *_: values.pop(0) if len(values) > 1 else values[0]

        ledger = mock.Mock(subjects=steps(mails))
        rounds = mock.Mock(firing=steps(firing), about=lambda subjects, word: Counter(s.split()[1] for s in subjects if s.startswith(word)))
        with mock.patch.object(bad_releases, "monitoring", return_value=rounds), mock.patch.object(
            bad_releases, "wait_until", side_effect=lambda condition, *_: any(condition() for _ in range(4))):  # fmt: skip
            before = bad_releases.quiet(mock.Mock(), self.report, ledger, "x", "MigrationFailed")
            bad_releases.alarmed(mock.Mock(), self.report, ledger, "x", "MigrationFailed", 0, before)
        return self.failed()

    def test_an_alert_and_a_mail_of_the_release_before_do_not_count(self) -> None:
        old = ["FIRING MigrationFailed", "RESOLVED MigrationFailed"]
        self.assertEqual(self.alarm([set(), {"MigrationFailed"}], [old, old, old, [*old, "FIRING MigrationFailed"]]), [])
        self.report = Report()
        self.assertEqual(self.alarm([set(), {"MigrationFailed"}], [old]), ["its mail arrives"])
        self.report = Report()
        self.assertIn("MigrationFailed does not fire before", self.alarm([{"MigrationFailed"}], [old[:1]]))

    def test_orders_and_mails_are_compared_at_the_end(self) -> None:
        people, names = mock.MagicMock(), list(bad_releases.releases("a" * 12))
        people.__enter__.return_value = people
        with mock.patch.multiple(bad_releases, books=mock.DEFAULT, Commits=mock.MagicMock(), tag_at=lambda _: "a" * 12, applications=mock.DEFAULT, edited=mock.DEFAULT,
                                 verify=mock.Mock(problems=mock.Mock(return_value=[])), wait_until=mock.Mock(return_value=True), Rehearsal=mock.DEFAULT,
                                 Work=mock.Mock(return_value=mock.Mock(accepted=1, unclear=2)), stops=mock.Mock(safely=lambda each: each)) as fakes:  # fmt: skip
            rehearsal = fakes["Rehearsal"].return_value
            rehearsal.shoppers, rehearsal.report = people, self.report
            bad_releases.prove(mock.Mock(), HEAD, self.report, alerts=False)
            rehearsal.books.prove.assert_called_once_with(self.report, "bad releases", people.attempts, [])
            self.assertEqual([call.args[2:] for call in fakes["books"].prove_mails.call_args_list],
                             [(name, rehearsal.books.mails(), 1, 2, 120) for name in names])  # fmt: skip

    def test_an_early_end_does_not_wait_for_the_missing_image(self) -> None:
        for error in (SystemExit(143), RuntimeError("x")):
            events: list[str] = []

            def refuse(_: object, events: list[str] = events) -> None:
                events.append("unblock")
                raise source.Refused("no sync is running")

            commits = mock.MagicMock(base="b")
            commits.__enter__.return_value = commits
            commits.offer.side_effect = lambda commit: events.append(f"offer {commit}")
            commits.__exit__.side_effect = lambda *_: events.append("publish")
            with mock.patch.multiple(bad_releases, Commits=mock.Mock(return_value=commits), tag_at=lambda _: "a" * 12, Rehearsal=mock.MagicMock(),
                                     verify=mock.Mock(problems=mock.Mock(return_value=[])), rehearse=mock.Mock(side_effect=error),
                                     stops=mock.Mock(safely=lambda each: each)),\
                 mock.patch.object(unblock, "unblock", side_effect=refuse),\
                 self.assertRaises(type(error)):  # fmt: skip
                bad_releases.prove(mock.Mock(), HEAD, self.report, alerts=False)
            self.assertEqual(events, ["offer b", "unblock", "publish"])

    def test_without_the_monitoring_it_refuses_unless_told(self) -> None:
        stack = mock.Mock(exists=mock.Mock(return_value=False))
        with mock.patch.object(bad_releases, "monitoring", return_value=stack), self.assertRaisesRegex(source.Refused, "nobody would be told"):
            bad_releases.prove(mock.Mock(), HEAD, self.report, alerts=True)


class GithubDownTests(Quiet):
    def prove(self, results: list[bool | BaseException], ordered: float | None = 5.0, error: type[BaseException] | None = None) -> list[str]:
        """Runs it with these results of its commands; returns what happened, in this order."""
        events: list[str] = []
        people = mock.MagicMock()
        people.__enter__.return_value, people.__exit__.return_value = people, False
        people.everyone_ordered.side_effect = [5.0, ordered, ordered]

        def argocd(_: object, *args: str) -> bool:
            events.append(f"{args[0]} {args[-1][0]}")
            result = results.pop(0)
            if isinstance(result, BaseException):
                raise result
            return result

        with mock.patch.multiple(github_down, books=mock.DEFAULT, Shoppers=mock.Mock(return_value=people), tag_at=lambda commit: commit, argocd=argocd,
                                 stops=mock.Mock(ignore=lambda: events.append("ignore signals")),
                                 verify=mock.Mock(problems=mock.Mock(return_value=[]))) as fakes:  # fmt: skip
            with self.assertRaises(error) if error else contextlib.nullcontext():
                github_down.prove(mock.Mock(), source.Source(source.LOCAL_REPOSITORY, "local", "b" * 40), HEAD, self.report)
            compared = fakes["books"].Books.return_value.prove.call_args_list
            self.assertEqual(compared, [] if error else [mock.call(self.report, github_down.NAME, people.attempts, [])])
        return events

    WAY = ["install b", "verify b", "ignore signals", "install a", "verify a"]

    def test_there_and_back(self) -> None:
        self.assertEqual((self.prove([True] * 4), self.failed()), (self.WAY, []))

    def test_every_part_counts(self) -> None:
        there, back = "to the older commit", "back to the newer one"
        for number, name in enumerate((there, there, back, back)):
            self.report = Report()
            self.prove([each != number for each in range(4)])
            self.assertEqual(self.failed(), [f"{name}: install and verify"], number)
        self.report = Report()
        self.prove([True] * 4, ordered=None)
        self.assertEqual(self.failed(), [f"{there}: customers order", f"{back}: customers order"])

    def test_the_way_back_runs_also_after_an_error_or_a_signal(self) -> None:
        for error in (RuntimeError("x"), SystemExit(143)):
            self.assertEqual(self.prove([error, True, True], error=type(error)), ["install b", "ignore signals", "install a", "verify a"])

    def test_a_signal_ends_the_command_with_everything_it_started(self) -> None:
        """`cluster.sh` starts Python. If only the shell ended, that would go on beside the way back."""
        with tempfile.TemporaryDirectory() as folder:
            script, beat = Path(folder) / "scripts" / "cluster.sh", Path(folder) / "beat"
            script.parent.mkdir()
            script.write_text(f"#!/bin/bash\n(for n in {{1..200}}; do date +%N >>'{beat}'; sleep 0.05; done) &\nwait\n", encoding="utf-8")
            script.chmod(0o700)

            def interrupted(run: subprocess.Popen[bytes], *_: object) -> int:
                while not beat.exists():
                    time.sleep(0.05)
                raise SystemExit(143)

            with mock.patch.object(github_down, "REPO", Path(folder)), mock.patch.object(subprocess.Popen, "wait", interrupted), self.assertRaises(SystemExit):
                github_down.argocd(mock.Mock(cluster="c", port=1), "install")
            size = beat.stat().st_size
            time.sleep(0.5)
            self.assertEqual(beat.stat().st_size, size)

    def test_a_process_that_ignores_the_signal_is_ended_as_well(self) -> None:
        with subprocess.Popen(["bash", "-c", "trap '' TERM; echo ready; for n in {1..200}; do sleep 0.1; done"], stdout=subprocess.PIPE, start_new_session=True) as run:
            assert run.stdout
            run.stdout.readline()
            github_down.end(run, patience=0.3)
            self.assertEqual(run.wait(5), -signal.SIGKILL)

    def test_the_result_of_the_command_is_the_result(self) -> None:
        for command, good in (("true", True), ("false", False)):
            with tempfile.TemporaryDirectory() as folder, mock.patch.object(github_down, "REPO", Path(folder)):
                (Path(folder) / "scripts").mkdir()
                (Path(folder) / "scripts" / "cluster.sh").symlink_to(f"/usr/bin/{command}")
                self.assertEqual(github_down.argocd(mock.Mock(cluster="c", port=1), "install"), good)

    def test_it_refuses_main_and_the_same_images(self) -> None:
        for old in (source.Source(source.REPOSITORY, "main", "b" * 40), HEAD):
            with mock.patch.object(github_down, "tag_at", side_effect=lambda commit: commit), self.assertRaisesRegex(source.Refused, "different images"):
                github_down.prove(mock.Mock(), old, HEAD, self.report)


class SignalTests(unittest.TestCase):
    CODE = """if True:
        import sys, time
        from contextlib import contextmanager
        from unittest import mock
        from rehearsals import __main__ as main, stops
        @contextmanager
        def cleaner():
            try:
                yield
            finally:
                print("putting back", flush=True); time.sleep(1); print("still there", flush=True)
                (main.Path(state) / "done").touch()
        def prove(*args, **more):
            with stops.safely(cleaner()):
                print("ready", flush=True); time.sleep(float(seconds))
        seconds, state = sys.argv[1:3]
        sys.argv[1:] = ["--cluster", "c", "--port", "1", "--state", state, "failures"]
        with mock.patch.object(main.failures, "prove", prove):
            sys.exit(main.main())"""

    def run_until(self, seconds: float, folder: str, *signals: tuple[str, int]) -> tuple[int, dict[str, object]]:
        """Sends each signal after the line it belongs to. After SIGHUP nobody reads any more, as with a closed terminal."""
        run = subprocess.Popen([sys.executable, "-c", self.CODE, str(seconds), folder], cwd=REPO / "scripts", stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True)  # fmt: skip
        assert run.stdout
        for line, number in signals:
            self.assertEqual(run.stdout.readline().strip(), line)
            if number == signal.SIGHUP:
                run.stdout.close()
            run.send_signal(number)
        code = run.wait(timeout=20)
        run.stdout.close()
        self.assertTrue((Path(folder) / "done").exists(), "not everything was put back")
        [check] = json.loads((Path(folder) / "rehearsal-failures.json").read_text(encoding="utf-8"))["checks"] or [{}]
        return code, check

    def test_a_signal_puts_everything_back_and_a_second_one_does_not_interrupt_that(self) -> None:
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            more = [] if number == signal.SIGHUP else [("putting back", signal.SIGTERM)]
            with self.subTest(number), tempfile.TemporaryDirectory() as folder:
                code, check = self.run_until(30, folder, ("ready", number), *more)
                self.assertEqual((code, check["passed"], check["detail"]), (128 + number, False, "stopped by a signal"))

    def test_a_first_signal_while_everything_is_put_back_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.run_until(0, folder, ("ready", 0), ("putting back", signal.SIGTERM)), (1, {}))  # 1: this stand-in checks nothing


if __name__ == "__main__":
    unittest.main()
