"""The live proofs of the limits of Argo CD (SHOP-087) judge correctly and clean up. Without a cluster: whether the limits
hold is shown only by `scripts/cluster.sh argocd proofs`."""

from __future__ import annotations

import contextlib
import io
import re
import subprocess
import sys
import unittest
from collections import Counter
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cluster_proofs.core import REPO, Report
from gitops import proofs, source
from gitops.proofs import attempts, commits, isolation, limits, rights
from gitops.proofs import watch as watching

LOCAL = source.Source(source.LOCAL_REPOSITORY, "local", "d" * 40)


def tally(**words: int) -> watching.TALLY:
    """Everything as it should be: forbidden connections closed, allowed ones open."""
    found: watching.TALLY = {}
    for name in ("proof-worker", "proof-stranger", "proof-outsider"):
        for place in [*watching.SERVICES.values(), "last:1"]:
            found[name, place] = Counter(open=5) if watching.allowed(name, place) else Counter(closed=5)
    return found


class JudgeTests(unittest.TestCase):
    INTRUDER = ("proof-outsider", watching.SERVICES["postgres"])

    def test_closed_connections_pass(self) -> None:
        good, text = watching.judge(tally())
        self.assertTrue(good, text)
        self.assertEqual(len(tally()), watching.places())

    def test_one_open_attempt_among_many_fails(self) -> None:
        found = tally()
        found[self.INTRUDER] = Counter(closed=500, open=1)
        self.assertEqual(watching.judge(found)[0], False)
        self.assertIn("OPEN proof-outsider", watching.judge(found)[1])

    def test_a_probe_that_shows_nothing_fails(self) -> None:
        for count in (Counter(other=50), Counter(closed=2), Counter[str]()):
            found = tally()
            found[self.INTRUDER] = count
            self.assertIn("not tried", watching.judge(found)[1])
        found = tally()
        del found[self.INTRUDER]
        self.assertFalse(watching.judge(found)[0])
        self.assertFalse(watching.judge({})[0])

    def test_the_control_must_work(self) -> None:
        found = tally()
        found["proof-worker", watching.SERVICES["postgres"]] = Counter(closed=5)
        good, text = watching.judge(found)
        self.assertFalse(good)
        self.assertIn("control dead", text)

    def test_the_lines_of_many_threads_do_not_mix(self) -> None:
        places = [f"127.0.0.{number}:1" for number in range(1, 60)]
        code = watching.WATCH.replace(f'("", {watching.LISTEN_PORT})', '("127.0.0.1", 0)').replace("time.sleep(0.5)", "time.sleep(0)")
        self.assertNotEqual(code, watching.WATCH)
        with subprocess.Popen([sys.executable, "-c", code, *places], stdout=subprocess.PIPE, text=True) as process:
            assert process.stdout
            lines = [process.stdout.readline() for _ in range(20000)]
            process.kill()
        self.assertEqual({line for line in lines if not re.fullmatch(r"127\.0\.0\.\d+:1 (open|closed|other)\n", line)}, set())

    def test_only_new_lines_count(self) -> None:
        target = mock.Mock()
        target.kubectl.return_value.stdout = "a:1 open\na:1 closed\n"
        watch = watching.Watch(target, "0" * 12)
        self.assertEqual(watch.tally()["proof-worker", "a:1"], Counter(open=1, closed=1))
        target.kubectl.return_value.stdout += "a:1 closed\n"
        self.assertEqual(watch.tally()["proof-worker", "a:1"], Counter(closed=1))


class RightsTests(unittest.TestCase):
    def ask(self, answers: Any) -> Report:
        target, report = mock.Mock(), Report()

        def kubectl(*args: str, **_: Any) -> Any:
            if args[0] == "apply":
                return subprocess.CompletedProcess(args, 1, "", "Forbidden")
            name = args[-1].rsplit(":", 1)[1]
            group = args[3].partition(".")[2]
            space = args[5] if args[4] == "-n" else ""
            return subprocess.CompletedProcess(args, 0, answers((name, space, group, args[3].partition(".")[0], args[2])), "")

        target.kubectl.side_effect = kubectl
        with contextlib.redirect_stdout(io.StringIO()):
            rights.prove(target, report)
        return report

    def test_one_right_too_many_or_too_few_is_noticed(self) -> None:
        def normal(question: rights.Question) -> str:
            return "yes\n" if rights.expected(question) else "no - reason\n"

        failed = [check.name for check in self.ask(normal).failed]
        self.assertEqual(failed, ["a network policy in eshop: Kubernetes accepts it"])  # the stub refuses all four
        secret = (rights.CONTROLLER, "eshop", "", "secrets", "get")
        self.assertFalse(rights.expected(secret))
        for wrong in ("yes\n", ""):
            found = self.ask(lambda question, wrong=wrong: wrong if question == secret else normal(question)).failed
            self.assertEqual((len(found), found[0].detail), (2, " secrets get"))

    def test_the_questions_reach_beyond_the_namespace(self) -> None:
        places = {question[1:4] for question in rights.questions()}
        for place in (("default", rights.NETWORK, "networkpolicies"), ("kube-system", "", "secrets"),
                      ("eshop", "rbac.authorization.k8s.io", "rolebindings"), ("", "", "nodes")):  # fmt: skip
            self.assertIn(place, places)


class AttemptTests(unittest.TestCase):
    def prove(self, phase: str, text: str, created: bool, states: Any = lambda _: {}) -> tuple[Report, Any]:
        target, report, copy = mock.Mock(), Report(), mock.Mock()
        with (
            mock.patch.object(attempts, "sync", return_value=(phase, text)),
            mock.patch.object(attempts, "exists", return_value=created),
            mock.patch.object(attempts, "services", side_effect=states),
        ):
            with contextlib.redirect_stdout(io.StringIO()):
                attempts.prove(target, report, copy)
        return report, target

    def test_only_the_right_refusal_counts(self) -> None:
        refused = len(attempts.refused_by_the_api_server())
        every = "eshop admission 0123456789ab: no | namespace default is not permitted in project | do not match any of the allowed destinations | " + " | ".join(
            f"{kind} proof-object is excluded" for kind in ("Secret", "Role", "ClusterRole", "Namespace"))  # fmt: skip
        self.assertEqual(
            [c.name for c in self.prove("Failed", every, False)[0].failed], ["a network policy in eshop is deployed"]
        )
        self.assertEqual(len(self.prove("Failed", "path does not exist", False)[0].failed), len(attempts.ATTEMPTS) + 1 + refused)
        self.assertEqual(len(self.prove("Succeeded", every, True)[0].failed), len(attempts.ATTEMPTS))
        self.assertGreater(refused, 25)

    def test_a_refused_service_that_changed_anyway_fails(self) -> None:
        states = ({}, *({"x": 1} for _ in attempts.refused_by_the_api_server()))  # one before, one after each attempt
        failed = self.prove("Failed", "eshop admission 0123456789ab: no", False, states)[0].failed
        self.assertEqual(len([c for c in failed if c.name.endswith("refused by the API server")]), len(attempts.refused_by_the_api_server()))

    def test_the_wide_project_goes_away_even_after_an_error(self) -> None:
        target = mock.Mock()
        with mock.patch.object(attempts, "sync", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            attempts.prove(target, Report(), mock.Mock())
        calls = [" ".join(call.args) for call in target.kubectl.call_args_list]
        self.assertIn("-n argocd delete appproject proof-wide --ignore-not-found", calls)
        self.assertIn("-n eshop delete networkpolicy proof-one-to-proof-two-in --ignore-not-found", calls)

    def test_both_layers_word_the_refusal_differently(self) -> None:
        for text in (
            "namespace default is not permitted in project 'eshop'",
            'namespace "default" for NetworkPolicy "proof-object" is not managed',
        ):
            self.assertRegex(text, attempts.OUTSIDE)
        self.assertNotRegex("namespace eshop is not permitted in project", attempts.OUTSIDE)


class CommitTests(unittest.TestCase):
    def git(self, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, check=True).stdout.strip()

    def test_the_repository_stays_untouched_and_the_base_is_deployed_again(self) -> None:
        base, before = self.git("rev-parse", "HEAD"), self.git("for-each-ref") + self.git("status", "--porcelain")
        with (
            mock.patch.object(commits.Commits, "publish") as publish,
            self.assertRaises(OSError),
            commits.Commits(mock.Mock(), base) as copy,
        ):
            changed = copy.commit("x", proof__a="text")
            self.assertEqual(copy.git("show", f"{changed}:proof/a"), "text")
            back = copy.revert()
            self.assertEqual(copy.git("rev-parse", f"{back}^{{tree}}"), self.git("rev-parse", f"{base}^{{tree}}"))
            self.assertEqual(copy.git("rev-parse", f"{back}~1"), changed)
            worker = (copy.folder / isolation.TEMPLATES / "worker.yaml").read_text(encoding="utf-8")
            self.assertEqual(len(re.findall(isolation.GRACE, worker)), 1)
            backend = (copy.folder / isolation.TEMPLATES / isolation.SERVICE_FILE).read_text(encoding="utf-8")
            self.assertEqual(backend.count(isolation.SERVICE), 1)
            raise OSError
        publish.assert_called_once_with(base)
        self.assertFalse(copy.folder.exists())
        self.assertEqual(self.git("for-each-ref") + self.git("status", "--porcelain"), before)


class LimitTests(unittest.TestCase):
    def prove(self, code: int, error: str, ports: str) -> list[str]:
        target, report = mock.Mock(), Report()
        target.kubectl.return_value = subprocess.CompletedProcess([], code, "", error)
        with (
            mock.patch.object(limits, "docker", return_value=ports),
            mock.patch.object(limits.admission, "problems", return_value=[]),
            mock.patch.object(limits.admission, "unapproved", return_value=[]),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            limits.prove(target, report)
        return [check.name for check in report.failed]

    def test_an_api_server_that_accepts_everything_fails(self) -> None:
        failed = self.prove(0, "", "30080/tcp -> 127.0.0.1:30080")
        cases = [case for case in limits.admission_cases.cases() if case.update]
        self.assertEqual(len(failed), len(cases) + len(limits.admission.probes()) + 2)  # and both default denies

    def test_another_error_is_no_refusal(self) -> None:
        failed = self.prove(1, "eshop admission 000000000000: an older version of the rules", "")
        self.assertTrue([name for name in failed if name.endswith("refused for Argo CD")])
        self.assertIn("Argo CD may not delete eshop-app-default-deny", failed)

    def test_a_port_that_others_can_reach_fails(self) -> None:
        name = "every published port of the cluster is bound to 127.0.0.1"
        self.assertNotIn(name, self.prove(0, "", "30080/tcp -> 127.0.0.1:30080\n6443/tcp -> 127.0.0.1:6443"))
        for ports in ("", "30080/tcp -> 0.0.0.0:30080", "6443/tcp -> 127.0.0.1:6443\n30080/tcp -> [::]:30080"):
            self.assertIn(name, self.prove(0, "", ports))


class StartTests(unittest.TestCase):
    def test_the_normal_rules_return_even_after_an_error(self) -> None:
        with (
            mock.patch.object(proofs.verify, "problems", return_value=[]),
            mock.patch.object(rights, "prove"),
            mock.patch.object(limits, "prove"),
            mock.patch.object(proofs, "Commits", side_effect=OSError),
            mock.patch.object(proofs.admission, "apply") as apply,
            self.assertRaises(OSError),
        ):
            proofs.prove(mock.Mock(), LOCAL, Report())
        self.assertEqual([len(call.args) for call in apply.call_args_list], [2, 1])

    def test_never_on_main_and_only_on_a_healthy_cluster(self) -> None:
        main = source.Source(source.REPOSITORY, "main", "c" * 40)
        with self.assertRaisesRegex(source.Refused, "need a test source"):
            proofs.prove(mock.Mock(), main, Report())
        with (
            mock.patch.object(proofs.verify, "problems", return_value=["worker: no pod"]),
            mock.patch.object(rights, "prove") as first,
        ):
            with self.assertRaisesRegex(source.Refused, "healthy cluster.*worker: no pod"):
                proofs.prove(mock.Mock(), LOCAL, Report())
        first.assert_not_called()


if __name__ == "__main__":
    unittest.main()
