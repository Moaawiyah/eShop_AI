"""The order of the live proofs and what they notice, with an invented cluster and an invented clock (SHOP-089)."""

from __future__ import annotations

import contextlib
import itertools
import sys
import unittest
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cluster_proofs.core import Report, wait_until
from monitoring import causes, causes_api, rounds
from monitoring.causes import CAUSES, NO_MAIL, Cause


class World:
    """Alerts fire `delay` seconds after their cause began and end `tail` seconds after it ended; mails follow."""

    def __init__(self) -> None:
        self.now = 0.0
        self.events: list[tuple[float, Callable[[], None]]] = []
        self.alerts: set[str] = set()
        self.mails: list[str] = []
        self.log: list[str] = []

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        for event in sorted((e for e in self.events if e[0] <= self.now), key=lambda e: e[0]):
            self.events.remove(event)
            event[1]()

    def wait_until(self, condition: Callable[[], bool], seconds: float, pause: float = 1.0) -> bool:
        end = self.now + seconds
        while not condition():
            if self.now >= end:
                return False
            self.sleep(pause)
        return True

    def change(self, alert: str, fires: bool, after: float) -> None:
        def happen() -> None:
            (self.alerts.add if fires else self.alerts.discard)(alert)
            self.mails.insert(0, f"[{'FIRING:1' if fires else 'RESOLVED'}] {rounds.base(alert)} (warning)")

        self.events.append((self.now + after, happen))

    def cause(self, name: str, *alerts: str, delay: float = 60, tail: float = 60, extra: str = "", seconds: int = 300, **more: Any) -> Cause:
        @contextmanager
        def run(_: Any) -> Iterator[None]:
            self.log.append(f"{name} begins")
            for alert in (*alerts, *filter(None, [extra])):
                self.change(alert, True, delay)
            yield
            self.log.append(f"{name} ends")
            for alert in (*alerts, *filter(None, [extra])):
                self.change(alert, False, tail)

        return Cause(alerts, run, seconds, **more)


class RoundTests(unittest.TestCase):
    def setUp(self) -> None:
        self.world, self.report, self.waiting = World(), Report(), []  # type: ignore[var-annotated]
        world = self.world
        for name, value in {"firing": lambda _: world.alerts | {rounds.base(a) for a in world.alerts}, "subjects": lambda _: list(world.mails),
                            "wait_until": world.wait_until, "time": mock.Mock(sleep=world.sleep, monotonic=lambda: world.now)}.items():  # fmt: skip
            patch = mock.patch.object(rounds, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(mock.patch.stopall)
        silent = mock.patch("builtins.print")
        silent.start()

    def run_round(self, **causes: Cause) -> list[str]:
        """Names of the checks that failed until now."""
        rounds.run(mock.Mock(), self.report, causes, self.waiting)
        return [check.name for check in self.report.failed]

    def finish(self) -> list[str]:
        rounds.settle(mock.Mock(), self.report, self.waiting)
        self.assertEqual(self.waiting, [])
        return [check.name for check in self.report.failed]

    def test_causes_of_a_round_run_together_and_each_is_checked(self) -> None:
        self.assertEqual(self.run_round(a=self.world.cause("a", "ImportFailed"), b=self.world.cause("b", "HighLatency area=catalog", delay=200)), [])
        self.assertEqual(self.world.log, ["a begins", "b begins", "b ends", "a ends"])
        self.assertEqual(self.finish(), [])
        self.assertEqual(len(self.report.checks), 1 + 2 + 1 + 4)

    def test_only_a_related_alert_is_waited_for(self) -> None:
        self.run_round(a=self.world.cause("a", "ImportFailed", tail=900), b=self.world.cause("b", "HighErrorRate", tail=300))
        started = self.world.now
        self.run_round(c=self.world.cause("c", "WatchdogStale"))
        self.assertEqual(self.world.now - started, 120)  # nothing silences WatchdogStale
        self.assertEqual({item.name for item in self.waiting}, {"a", "b", "c"})
        self.run_round(d=self.world.cause("d", "TargetDown job=api"))
        self.assertEqual({item.name for item in self.waiting}, {"a", "c", "d"})  # it would have silenced the end of `b`
        self.assertEqual(self.finish(), [])

    def test_what_goes_wrong_is_noticed(self) -> None:
        make = self.world.cause
        for expected, cause in {"fires": make("a", "ImportFailed", delay=9000), "seconds": make("a", "ImportFailed", delay=200, seconds=100),
                                "no other": make("a", "ImportFailed", extra="HighErrorRate"), "ends": make("a", "ImportFailed", tail=9000),
                                "label": Cause(("HighLatency area=assistant",), make("a", "HighLatency area=catalog").run, 300)}.items():  # fmt: skip
            with self.subTest(expected):
                self.world.__init__()  # type: ignore[misc]
                self.report, self.waiting = Report(), []
                self.run_round(a=cause)
                found = " ".join(self.finish())
                self.assertIn({"seconds": "fires", "label": "HighLatency area=assistant fires"}.get(expected, expected), found)

    def test_a_missing_mail_about_the_end_is_noticed_although_an_older_one_exists(self) -> None:
        self.world.mails = ["[RESOLVED] ImportFailed (warning)"]
        self.run_round(a=self.world.cause("a", "ImportFailed"))
        self.world.events = [(self.world.now + 1, self.world.alerts.clear)]
        self.assertEqual(self.finish(), ["a: the mail about the end arrives"])

    def test_without_mail_everything_else_is_over_first_and_a_late_mail_is_no_surprise(self) -> None:
        self.run_round(a=self.world.cause("a", "ImportFailed", tail=900))
        self.run_round(b=self.world.cause("b", "MonitoringPipelineFailing", tail=400, mails=NO_MAIL))
        self.assertEqual([item.name for item in self.waiting], ["b"])
        self.world.change("MonitoringPipelineFailing", True, 10)
        self.assertEqual(self.run_round(c=self.world.cause("c", "HighLatency area=catalog")), [])

    def test_a_worker_without_its_schedule_is_also_not_ready(self) -> None:
        """Its readiness needs a good turn of the scheduler (app/worker_health.py), so Kubernetes counts no available pod."""
        self.assertEqual(CAUSES["missed schedule"].alerts, ("ScheduleOverdue", "WorkloadUnavailable container=worker"))

    def test_no_cause_is_dropped_and_none_disturbs_another_of_its_round(self) -> None:
        names = [name for group in rounds.ROUNDS for name in group]
        self.assertEqual(sorted(names), sorted(CAUSES))
        for group in rounds.ROUNDS:
            for one, other in itertools.combinations(group, 2):
                pairs = itertools.product(CAUSES[one].alerts, CAUSES[other].alerts)
                self.assertEqual([pair for pair in pairs if rounds.related(*pair)], [], f"{one} + {other}")
            if any(CAUSES[name].mails == NO_MAIL for name in group):
                self.assertEqual(len(group), 1)

    def test_the_relations_are_those_of_alertmanager(self) -> None:
        text = (rounds.manifests.FOLDER / "alertmanager" / "alertmanager.yml").read_text(encoding="utf-8")
        self.assertEqual(len(rounds.silences()), text.count("- source_matchers:"))
        self.assertTrue(all(len(rule) == 2 and all("alertname" in side for side in rule) for rule in rounds.silences()))
        for one, other, wanted in (("DependencyDown dependency=database", "ImportFailed", True), ("DependencyDown dependency=redis", "ImportFailed", False),
                                   ("DependencyDown", "ImportFailed", True), ("HighLatency area=catalog", "TargetDown job=api", True),
                                   ("HighLatency area=catalog", "TargetDown job=worker", False), ("WorkerStale state=hung", "ScheduleOverdue", True),
                                   ("PodRestarting container=worker", "TargetDown job=api", False), ("HighLatency area=a", "HighLatency area=b", True)):  # fmt: skip
            self.assertEqual(rounds.related(one, other), wanted, f"{one} / {other}")


class MigrationTests(unittest.TestCase):
    def test_the_version_is_set_back_and_the_update_repeated_whatever_happens(self) -> None:
        for code, error in ((1, ""), (0, "did not fail")):
            with self.subTest(code=code), mock.patch.object(causes.migrations, "admin", return_value="0099"), \
                    mock.patch.object(causes.migrations, "set_version") as version, mock.patch.object(causes.deploy, "app") as app:  # fmt: skip
                app.return_value.returncode = code
                with self.assertRaisesRegex(RuntimeError, error) if error else contextlib.nullcontext(), causes.failed_migration(mock.Mock()):
                    pass
                self.assertEqual([call.args[1] for call in version.call_args_list], [causes.before_the_last_table(), "0099"])
                self.assertEqual([call.kwargs for call in app.call_args_list], [{"check": False}, {}])


class ApiTests(unittest.TestCase):
    def test_the_other_command_is_removed_even_when_the_start_fails(self) -> None:
        target = mock.Mock()
        target.kubectl.side_effect = [None, RuntimeError("not ready"), None, None]
        with self.assertRaisesRegex(RuntimeError, "not ready"), causes_api.broken_assistant(target):
            pass
        patches = [call.args[-1] for call in target.kubectl.call_args_list if "patch" in call.args]
        self.assertEqual(len(patches), 2)
        self.assertIn('"op": "remove"', patches[1])

    def test_a_restarted_api_is_stopped_again_and_continues_at_the_end(self) -> None:
        sent: list[str] = []
        answers: Iterator[Any] = iter([["1"], RuntimeError("no running container"), ["2"]])

        def processes(*_: Any) -> list[str]:
            found = next(answers, ["2"])
            if isinstance(found, RuntimeError):
                raise found
            return found

        with mock.patch.object(causes_api.outages, "processes", processes), \
                mock.patch.object(causes_api.outages, "signal", lambda _, name, numbers: sent.append(f"{name} {numbers[0]}")), \
                mock.patch.object(causes_api, "AGAIN", 0.001), causes_api.hanging_api(mock.Mock()):  # fmt: skip
            self.assertTrue(wait_until(lambda: "STOP 2" in sent, 5, 0.001))
        self.assertEqual((sent[0], sent[-1], set(sent)), ("STOP 1", "CONT 2", {"STOP 1", "STOP 2", "CONT 2"}))


if __name__ == "__main__":
    unittest.main()
