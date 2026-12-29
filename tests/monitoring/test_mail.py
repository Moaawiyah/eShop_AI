"""One outage is one mail: the real settings in the real Alertmanager, which sends to a real Mailpit (SHOP-089). Two
throwaway containers in a network of their own, without internet and without a port on this computer. Only the waiting
times are shortened: seconds instead of minutes."""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
import time
import unittest
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import silence
import support
from monitoring import manifests, rounds

SETTINGS = manifests.FOLDER / "alertmanager" / "alertmanager.yml"
TIMES = (("group_wait: 30s", "group_wait: 3s"), ("group_interval: 5m", "group_interval: 3s"))
EFFECTS = silence.labels("HighErrorRate", "MetricsSourceFailing source=database", "ScheduleOverdue", "DeadLettersGrowing", "HighLatency area=catalog",
                         "HighLatency area=checkout", "PodRestarting container=backend", "PodRestarting container=worker")  # fmt: skip
WORKER = silence.labels("TargetDown job=worker", "WorkerStale state=hung", "ScheduleOverdue schedule=session_cleanup", "WatchdogFinding component=queue",
                        "WorkloadUnavailable container=worker", "PodRestarting container=worker")  # fmt: skip
OUTAGE = silence.labels("DependencyDown dependency=database")[0]
GROUPS = "group_by: [alertname, dependency, job, namespace, container, component, source]"
SHARED = (GROUPS, "group_by: [alertname]")  # as it was until 2026-12-29: different outages of one name in one mail
# Two problems that end, two others of the same names, and a cause that silences only the first two.
PARTS = (("WorkloadUnavailable container=worker, WatchdogFinding component=queue",
          "WorkloadUnavailable container=frontend, WatchdogFinding component=gatekeeper", "WorkerStale state=hung"),
         ("PodRestarting container=postgres, MetricsSourceFailing source=database",
          "PodRestarting container=frontend, MetricsSourceFailing source=pool", "DependencyDown dependency=database"))  # fmt: skip
WHOLE = ("HighLatency area=catalog, ScheduleOverdue schedule=session_cleanup", "HighLatency area=assistant, ScheduleOverdue schedule=other",
         "DependencyDown dependency=database")  # fmt: skip


def names(case: tuple[str, str, str]) -> list[str]:
    """Of the two problems and of the cause."""
    return [alert.split()[0] for alerts in (case[0], case[2]) for alert in alerts.split(", ")]


def docker(*args: str, stdin: str | None = None) -> str:
    run = subprocess.run(["docker", *args], input=stdin, capture_output=True, text=True, check=False, timeout=120)
    if run.returncode != 0:
        raise RuntimeError(f"docker {args[0]}: {run.stderr[-600:]}")
    return run.stdout


class Stack:
    """Alertmanager and Mailpit, removed at the end whatever happens."""

    def __init__(self, test: unittest.TestCase, *edits: tuple[str, str]) -> None:
        self.started: datetime | None = None
        self.name = f"eshop-mail-test-{uuid.uuid4().hex[:8]}"
        folder = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        test.addCleanup(folder.cleanup)
        Path(folder.name).chmod(0o755)
        text = SETTINGS.read_text(encoding="utf-8")
        for before, after in (*TIMES, *edits):
            test.assertEqual(text.count(before), 1)
            text = text.replace(before, after)
        (Path(folder.name) / "alertmanager.yml").write_text(text, encoding="utf-8")
        locked = ["--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges", "--memory=96m", f"--network={self.name}"]
        test.addCleanup(subprocess.run, ["docker", "network", "rm", self.name], capture_output=True, check=False)
        docker("network", "create", "--internal", self.name)
        for part, arguments in (
            ("mail", ["--network-alias=mailpit.eshop.svc.cluster.local", "--tmpfs=/tmp", support.pins()["MAILPIT_IMAGE"]]),
            ("alerts", ["--user=65534:65534", "--tmpfs=/data:uid=65534", "-v", f"{folder.name}:/etc/alertmanager:ro", support.pins()["ALERTMANAGER_IMAGE"],
                        "--config.file=/etc/alertmanager/alertmanager.yml", "--storage.path=/data", "--cluster.listen-address="]),
        ):  # fmt: skip
            test.addCleanup(subprocess.run, ["docker", "rm", "-f", "-v", f"{self.name}-{part}"], capture_output=True, check=False)
            docker("run", "-d", "--name", f"{self.name}-{part}", *locked, *arguments)
        for _ in range(60):
            try:
                self.fetch("alerts", "http://127.0.0.1:9093/-/ready")
                self.mails()
                return
            except RuntimeError:
                time.sleep(0.5)
        raise RuntimeError("Alertmanager or Mailpit does not start")

    def fetch(self, part: str, url: str, *options: str) -> str:
        return docker("exec", f"{self.name}-{part}", "wget", "-qO-", *options, url)

    def send(self, *alerts: dict[str, str], ended: bool = False) -> None:
        """Prometheus reports when an alert began to fire. An older time would skip `group_wait`, and with it the moment in
        which Alertmanager learns about the outage."""
        now = datetime.now(UTC)
        self.started = self.started or now
        self.report(*((labels, self.started, now if ended else None) for labels in alerts))

    def report(self, *alerts: tuple[dict[str, str], datetime, datetime | None]) -> None:
        """Each alert with its own begin and end; one without an end still fires."""
        later = datetime.now(UTC) + timedelta(minutes=5)
        content = [{"labels": labels, "startsAt": began.isoformat(), "endsAt": (end or later).isoformat()} for labels, began, end in alerts]
        self.fetch("alerts", "http://127.0.0.1:9093/api/v2/alerts", "--header=Content-Type: application/json", f"--post-data={json.dumps(content)}")

    def silenced(self) -> set[str]:
        """The alerts that Alertmanager holds back at this moment, because another one is their cause."""
        found = json.loads(self.fetch("alerts", "http://127.0.0.1:9093/api/v2/alerts"))
        return {silence.name(alert["labels"]) for alert in found if alert["status"]["inhibitedBy"]}

    def mails(self) -> list[str]:
        found = json.loads(self.fetch("mail", "http://127.0.0.1:8025/api/v1/messages"))
        return sorted(message["Subject"] for message in found["messages"])

    def settled(self, wanted: int) -> list[str]:
        """Waits for the expected number, however slow the computer is, and then two more rounds for one too many."""
        deadline = time.monotonic() + 60
        while len(self.mails()) < wanted and time.monotonic() < deadline:
            time.sleep(0.5)
        time.sleep(7)
        return self.mails()


class MailTests(unittest.TestCase):
    def test_one_outage_is_one_mail_and_one_at_its_end(self) -> None:
        stack = Stack(self)
        stack.send(OUTAGE, *EFFECTS)
        subjects = stack.settled(1)
        self.assertEqual(len(subjects), 1, subjects)
        self.assertIn("[FIRING:1] DependencyDown", subjects[0])
        stack.send(OUTAGE, *EFFECTS, ended=True)
        subjects = stack.settled(2)
        self.assertEqual(len(subjects), 2, subjects)
        self.assertIn("[RESOLVED] DependencyDown", subjects[1])

    def test_a_stopped_worker_is_one_mail_and_hides_nothing_else(self) -> None:
        """The waiting queue is its effect; a used-up budget is not."""
        stack = Stack(self)
        stack.send(*WORKER, *silence.labels("WatchdogFinding component=gatekeeper"))
        subjects = stack.settled(2)
        self.assertEqual(len(subjects), 2, subjects)
        self.assertIn("[FIRING:1] TargetDown", subjects[0])
        self.assertIn("[FIRING:1] WatchdogFinding gatekeeper (", subjects[1])

    def test_every_cause_silences_its_own_effects_and_nothing_else(self) -> None:
        """Every cause together with every other alert. Two causes are never sent together, except as a pair of their own."""
        stack = Stack(self)
        others = [alert for alert in silence.ALERTS if alert not in silence.SILENCES]
        for cause, effects in silence.SILENCES.items():
            for group in (others, *([other] for other in silence.SILENCES if other != cause)):
                with self.subTest(cause=cause, group=group[0]):
                    alerts = silence.labels(cause, *group)
                    stack.send(*alerts)
                    self.assertEqual(stack.silenced() - {cause}, effects & set(group))
                    stack.send(*alerts, ended=True)

    def test_without_the_outage_each_problem_is_one_mail(self) -> None:
        """So the silence above comes from the outage. Two routes of one alert are still one mail; two containers are two."""
        stack = Stack(self)
        stack.send(*EFFECTS)
        wanted = len({(alert["alertname"], alert.get("container")) for alert in EFFECTS})
        subjects = stack.settled(wanted)
        self.assertEqual(len(subjects), wanted, subjects)

    def second_outage(self, case: tuple[str, str, str], *edits: tuple[str, str], shut: bool = False) -> tuple[Counter[str], Counter[str]]:
        """The course of the certification run of 2026-12-29: one problem comes and goes, then a cause that silences it comes, a second
        problem of the same name, and the cause goes. `shut`: the cause silences both, so it comes last. Like Prometheus, this
        reports an alert that has ended again and again (15 minutes there). Returns the mails about a begin and about an end."""
        stack = Stack(self, *edits)
        old, new, cause = (silence.labels(*alerts.split(", ")) for alerts in case)
        middle = ((new, False), (cause, False)) if shut else ((cause, False), (new, False))
        times: dict[str, tuple[dict[str, str], datetime, datetime | None]] = {}
        wanted = 0
        for alerts, ends in ((old, False), (old, True), *middle, (cause, True)):
            now = datetime.now(UTC)
            for alert in alerts:
                key = silence.name(alert)
                times[key] = (alert, times[key][1], now) if ends else (alert, now, None)
            wanted += len(alerts)
            deadline = time.monotonic() + 60
            while len(stack.mails()) < wanted and time.monotonic() < deadline:
                stack.report(*times.values())
                time.sleep(0.5)
        for _ in range(10):  # three more rounds for one too many
            stack.report(*times.values())
            time.sleep(1)
        return rounds.about(stack.mails(), "FIRING"), rounds.about(stack.mails(), "RESOLVED")

    def test_the_end_of_one_outage_repeats_no_mail_about_another(self) -> None:
        for case in PARTS:
            with self.subTest(case=case):
                name, other, cause = names(case)
                self.assertEqual(self.second_outage(case), ({name: 2, other: 2, cause: 1}, {name: 1, other: 1, cause: 1}))

    def test_the_count_of_the_live_proof_finds_a_repeated_mail(self) -> None:
        """With the old settings the second problem is reported twice, and the count that the live proof uses shows it."""
        for case in PARTS:
            with self.subTest(case=case):
                name, other, cause = names(case)
                self.assertEqual(self.second_outage(case, SHARED)[0], {name: 3, other: 3, cause: 1})

    def test_a_shared_mail_that_is_silenced_as_a_whole_is_not_repeated(self) -> None:
        name, other, cause = names(WHOLE)
        self.assertEqual(self.second_outage(WHOLE, shut=True), ({name: 2, other: 2, cause: 1}, {name: 1, other: 1, cause: 1}))

    def test_a_second_outage_of_the_same_name_does_not_wait(self) -> None:
        """The time between two mails of a group is much longer here than the time the second mail may take."""
        slow = (TIMES[1][1], "group_interval: 90s")
        stack = Stack(self, slow)
        told = 0
        for first, second in ((("DependencyDown dependency=redis",), ("DependencyDown dependency=database",)),
                              (("TargetDown job=kube-state-metrics", "WorkloadUnavailable container=frontend", "WatchdogFinding component=gatekeeper"),
                               ("TargetDown job=alertmanager", "WorkloadUnavailable container=mailpit", "WatchdogFinding component=api"))):  # fmt: skip
            stack.started = None
            for alerts in (first, second):
                stack.send(*silence.labels(*alerts))
                told += len(alerts)
                deadline = time.monotonic() + 30
                while rounds.about(stack.mails(), "FIRING").total() < told and time.monotonic() < deadline:
                    time.sleep(0.5)
                self.assertEqual(rounds.about(stack.mails(), "FIRING").total(), told, (alerts, stack.mails()))
            stack.send(*silence.labels(*first, *second), ended=True)


class SettingsTests(unittest.TestCase):
    def test_the_settings_are_valid(self) -> None:
        run = support.tool("ALERTMANAGER_IMAGE", "amtool", "check-config", "alertmanager/alertmanager.yml")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_when_mails_are_sent(self) -> None:
        """The first after 30 seconds, news after 5 minutes, the same again after 4 hours, and the sign of life twice a day."""
        times = re.findall(r"^( *)(group_wait|group_interval|repeat_interval): (\w+)$", SETTINGS.read_text(encoding="utf-8"), re.M)
        route, heartbeat = "  ", "      "
        self.assertEqual(times, [(route, "group_wait", "30s"), (route, "group_interval", "5m"), (route, "repeat_interval", "4h"),
                                 (heartbeat, "group_wait", "0s"), (heartbeat, "repeat_interval", "12h")])  # fmt: skip

    def test_what_can_be_silenced_in_part_has_its_own_mails(self) -> None:
        """Otherwise the end of the silence repeats the mail about the rest of the group."""
        text = SETTINGS.read_text(encoding="utf-8")
        own = re.findall(r"""- matchers: \['alertname =~ "(.*)"'\]\n +group_by: \[(.*)\]""", text)
        self.assertEqual(len(own), 1)
        apart, labels = own[0][0].split("|"), own[0][1].split(", ")
        rules = re.findall(r"target_matchers: \[(.*)\](?:\n    equal: \[(.*)\])?", text)
        self.assertEqual(len(rules), text.count("target_matchers:"))
        for target, equal in rules:
            wanted = dict(re.findall(r'(\w+) =~? "?([\w|]*)', target))
            told = (set(wanted) | set(filter(None, equal.split(", ")))) - {"alertname"}
            if told:
                with self.subTest(target=target):
                    self.assertLessEqual(set(wanted["alertname"].split("|")), set(apart))
                    self.assertLessEqual(told, set(labels))

    def test_the_table_knows_every_alert(self) -> None:
        rules = (manifests.FOLDER / "prometheus" / "alerts.yml").read_text(encoding="utf-8")
        named = {alert.split()[0] for alert in silence.ALERTS}
        self.assertEqual(named, set(re.findall(r"- alert: (\w+)", rules)) - {"AlertingHeartbeat"})
        self.assertLessEqual(set().union(*silence.SILENCES.values(), silence.SILENCES), set(silence.ALERTS))

    def test_who_gets_what(self) -> None:
        for alert, receiver in (("AlertingHeartbeat", "mailpit-heartbeat"), ("DependencyDown", "mailpit"), ("AnythingElse", "mailpit")):
            run = support.tool("ALERTMANAGER_IMAGE", "amtool", "config", "routes", "test",
                               "--config.file=alertmanager/alertmanager.yml", f"--verify.receivers={receiver}", f"alertname={alert}")  # fmt: skip
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_mail_stays_in_the_cluster(self) -> None:
        text = SETTINGS.read_text(encoding="utf-8")
        self.assertIn("smtp_smarthost: mailpit.eshop.svc.cluster.local:1025\n", text)
        for other in ("webhook", "slack", "http", "_password", "auth_"):
            self.assertNotIn(other, text.lower())


if __name__ == "__main__":
    unittest.main()
