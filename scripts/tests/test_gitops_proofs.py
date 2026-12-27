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
from gitops.proofs import attempts, commits, isolation, rights

LOCAL = source.Source(source.LOCAL_REPOSITORY, "local", "d" * 40)


def tally(**words: int) -> isolation.TALLY:
    """Everything as it should be: forbidden connections closed, allowed ones open."""
    found: isolation.TALLY = {}
    for name in ("proof-worker", "proof-stranger", "proof-outsider"):
        for place in [*isolation.SERVICES.values(), "last:1"]:
            found[name, place] = Counter(open=5) if isolation.allowed(name, place) else Counter(closed=5)
    return found


class JudgeTests(unittest.TestCase):
    INTRUDER = ("proof-outsider", isolation.SERVICES["postgres"])

    def test_closed_connections_pass(self) -> None:
        good, text = isolation.judge(tally())
        self.assertTrue(good, text)
        self.assertEqual(len(tally()), isolation.places())

    def test_one_open_attempt_among_many_fails(self) -> None:
        found = tally()
        found[self.INTRUDER] = Counter(closed=500, open=1)
        self.assertEqual(isolation.judge(found)[0], False)
        self.assertIn("OPEN proof-outsider", isolation.judge(found)[1])

    def test_a_probe_that_shows_nothing_fails(self) -> None:
        for count in (Counter(other=50), Counter(closed=2), Counter[str]()):
            found = tally()
            found[self.INTRUDER] = count
            self.assertIn("not tried", isolation.judge(found)[1])
        found = tally()
        del found[self.INTRUDER]
        self.assertFalse(isolation.judge(found)[0])
        self.assertFalse(isolation.judge({})[0])

    def test_the_control_must_work(self) -> None:
        found = tally()
        found["proof-worker", isolation.SERVICES["postgres"]] = Counter(closed=5)
        good, text = isolation.judge(found)
        self.assertFalse(good)
        self.assertIn("control dead", text)

    def test_only_new_lines_count(self) -> None:
        target = mock.Mock()
        target.kubectl.return_value.stdout = "a:1 open\na:1 closed\n"
        watch = isolation.Watch(target, "0" * 12)
        self.assertEqual(watch.tally()["proof-worker", "a:1"], Counter(open=1, closed=1))
        target.kubectl.return_value.stdout += "a:1 closed\n"
        self.assertEqual(watch.tally()["proof-worker", "a:1"], Counter(closed=1))


class RightsTests(unittest.TestCase):
    def ask(self, answers: Any) -> Report:
        target, report = mock.Mock(), Report()

        def kubectl(*args: str, **_: Any) -> Any:
            if args[0] == "create":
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
    def prove(self, phase: str, text: str, created: bool) -> tuple[Report, Any]:
        target, report, copy = mock.Mock(), Report(), mock.Mock()
        with (
            mock.patch.object(attempts, "sync", return_value=(phase, text)),
            mock.patch.object(attempts, "exists", return_value=created),
        ):
            with contextlib.redirect_stdout(io.StringIO()):
                attempts.prove(target, report, copy)
        return report, target

    def test_only_the_right_refusal_counts(self) -> None:
        every = "namespace default is not permitted in project | do not match any of the allowed destinations | " + " | ".join(
            f"{kind} proof-object is excluded" for kind in ("Secret", "Role", "ClusterRole", "Namespace"))  # fmt: skip
        self.assertEqual(
            [c.name for c in self.prove("Failed", every, False)[0].failed], ["a network policy in eshop is deployed"]
        )
        self.assertEqual(len(self.prove("Failed", "path does not exist", False)[0].failed), len(attempts.ATTEMPTS) + 1)
        self.assertEqual(len(self.prove("Succeeded", every, True)[0].failed), len(attempts.ATTEMPTS))

    def test_the_wide_project_goes_away_even_after_an_error(self) -> None:
        target = mock.Mock()
        with mock.patch.object(attempts, "sync", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            attempts.prove(target, Report(), mock.Mock())
        calls = [" ".join(call.args) for call in target.kubectl.call_args_list]
        self.assertIn("-n argocd delete appproject proof-wide --ignore-not-found", calls)
        self.assertIn("-n eshop delete networkpolicy proof-object --ignore-not-found", calls)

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
            raise OSError
        publish.assert_called_once_with(base)
        self.assertFalse(copy.folder.exists())
        self.assertEqual(self.git("for-each-ref") + self.git("status", "--porcelain"), before)


class StartTests(unittest.TestCase):
    def test_never_on_main_and_only_on_a_healthy_cluster(self) -> None:
        main = source.Source(source.REPOSITORY, "main", "c" * 40)
        with self.assertRaisesRegex(source.Refused, "need a test source"):
            proofs.prove(mock.Mock(), main)
        with (
            mock.patch.object(proofs.verify, "problems", return_value=["worker: no pod"]),
            mock.patch.object(rights, "prove") as first,
        ):
            with self.assertRaisesRegex(source.Refused, "healthy cluster.*worker: no pod"):
                proofs.prove(mock.Mock(), LOCAL)
        first.assert_not_called()


if __name__ == "__main__":
    unittest.main()
