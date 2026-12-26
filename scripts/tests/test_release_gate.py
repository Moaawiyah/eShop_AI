"""scripts/release_gate.py (m7-08): publish only a commit whose `main` runs of CI and Security passed.
The GitHub API is a fake; every case that is not a proven success must be refused."""

from __future__ import annotations

import importlib.util
import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any
from urllib.error import URLError

SCRIPT = Path(__file__).resolve().parents[1] / "release_gate.py"
REPO, SHA = "owner/repo", "a" * 40
NAMES = {"ci.yml": ("CI result",), "security.yml": ("Security result", "Gitleaks")}


def load_module() -> Any:
    spec = importlib.util.spec_from_file_location("release_gate", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(workflow: str, **over: Any) -> dict[str, Any]:
    return {"id": list(NAMES).index(workflow) * 100 + over.get("run_number", 1), "run_number": 1,
            "path": f".github/workflows/{workflow}", "event": "push", "head_branch": "main", "head_sha": SHA,
            "head_repository": {"full_name": REPO}, "status": "completed", "conclusion": "success",
            "run_started_at": f"2026-01-0{over.get('run_number', 1)}T00:00:00Z", **over}


def job(name: str, **over: Any) -> dict[str, Any]:
    return {"name": name, "status": "completed", "conclusion": "success", **over}


class Api:
    def __init__(self) -> None:
        self.runs = {w: [run(w)] for w in NAMES}
        self.jobs = {w: [job(n) for n in names] for w, names in NAMES.items()}
        self.paths: list[str] = []

    def __call__(self, path: str) -> dict[str, Any]:
        self.paths.append(path)
        for index, workflow in enumerate(NAMES):
            if f"/workflows/{workflow}/runs?" in path:
                return {"total_count": len(self.runs[workflow]), "workflow_runs": self.runs[workflow]}
            if any(f"/runs/{r['id']}/jobs?" in path for r in self.runs[workflow]):
                assert index == list(NAMES).index(workflow)
                return {"total_count": len(self.jobs[workflow]), "jobs": self.jobs[workflow]}
        raise AssertionError(path)


class ReleaseGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.gate = load_module()
        self.api = Api()

    def check(self) -> list[str]:
        return self.gate.problems(self.api, REPO, SHA)

    def refused(self, expected: str) -> None:
        found = self.check()
        self.assertTrue(found)
        self.assertIn(expected, "\n".join(found))

    def test_successful_runs_of_the_exact_commit_on_main_pass(self) -> None:
        self.assertEqual(self.check(), [])
        for path in self.api.paths[::2]:
            self.assertIn(f"head_sha={SHA}", path)
            self.assertIn("branch=main", path)
        self.assertFalse([p for p in self.api.paths if "check-runs" in p or "/statuses" in p])

    def test_no_run_at_all_is_refused(self) -> None:
        for workflow in NAMES:
            api, self.api.runs[workflow] = self.api.runs[workflow], []
            self.refused(f"no {workflow} run")
            self.api.runs[workflow] = api

    def test_runs_that_do_not_count_are_refused(self) -> None:
        # A pull request run, another commit, another branch, a tag push, another repository (fork),
        # and a same-named job in another workflow file.
        for over in ({"event": "pull_request"}, {"head_sha": "b" * 40}, {"head_branch": "v1.0.0"},
                     {"head_repository": {"full_name": "fork/repo"}}, {"head_repository": None},
                     {"path": ".github/workflows/other.yml"}):
            self.api.runs["ci.yml"] = [run("ci.yml", **over)]
            self.refused("no ci.yml run")

    def test_a_run_that_is_still_going_is_refused_with_what_to_do(self) -> None:
        for status in ("in_progress", "queued", "waiting", "pending", "requested"):
            self.api.runs["security.yml"] = [run("security.yml", status=status, conclusion=None)]
            self.refused(f"is still {status}")
            self.refused("re-run the failed jobs")

    def test_only_a_successful_run_counts(self) -> None:
        for conclusion in ("failure", "cancelled", "skipped", "timed_out", "neutral", None):
            self.api.runs["ci.yml"] = [run("ci.yml", conclusion=conclusion)]
            self.refused(f"concluded {conclusion}")

    def test_the_latest_run_decides(self) -> None:
        self.api.runs["security.yml"] = [run("security.yml"), run("security.yml", run_number=2, event="schedule",
                                                                  conclusion="failure")]
        self.refused("concluded failure")
        self.api.runs["security.yml"] = [run("security.yml", conclusion="failure"),
                                         run("security.yml", run_number=2, event="workflow_dispatch")]
        self.assertEqual(self.check(), [])

    def test_a_later_rerun_of_an_older_run_decides(self) -> None:
        newer = run("security.yml", run_number=2, event="workflow_dispatch")
        for status, conclusion, expected in (("completed", "failure", "concluded failure"),
                                             ("in_progress", None, "is still in_progress")):
            rerun = run("security.yml", run_started_at="2026-01-03T00:00:00Z", status=status, conclusion=conclusion)
            self.api.runs["security.yml"] = [newer, rerun]
            self.refused(expected)

    def test_every_required_job_must_have_succeeded(self) -> None:
        for workflow, names in NAMES.items():
            for name in names:
                others = [job(n) for n in names if n != name]
                for bad in ([], [job(name, conclusion="failure")], [job(name, conclusion="skipped")],
                            [job(name, conclusion="cancelled")], [job(name, status="in_progress", conclusion=None)],
                            [job(name), job(name, conclusion="failure")], [job(f"{name} (all refs)")]):
                    self.api.jobs[workflow] = others + bad
                    self.refused(f"'{name}'")
                self.api.jobs[workflow] = [job(n) for n in names]

    def test_a_partial_listing_is_refused(self) -> None:
        def truncated(path: str) -> dict[str, Any]:
            data = self.api(path)
            return {**data, "total_count": data["total_count"] + 1}

        code, out = self.main(truncated)
        self.assertEqual(code, 1)
        self.assertIn("partial listing", out)

    def main(self, fetch: Any, sha: str = SHA) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out):
            code = self.gate.main({"GITHUB_REPOSITORY": REPO, "COMMIT": sha, "GITHUB_TOKEN": "t"}, fetch)
        return code, out.getvalue()

    def test_exit_status_and_messages(self) -> None:
        self.assertEqual(self.main(self.api)[0], 0)
        self.api.runs["ci.yml"] = []
        code, out = self.main(self.api)
        self.assertEqual(code, 1)
        self.assertIn("::error::", out)

    def test_an_unreachable_or_malformed_api_refuses(self) -> None:
        def offline(path: str) -> dict[str, Any]:
            raise URLError("offline")

        self.assertEqual(self.main(offline)[0], 1)
        self.assertEqual(self.main(lambda path: {"message": "rate limited"})[0], 1)
        self.assertEqual(self.main(self.api, sha="")[0], 1)


if __name__ == "__main__":
    unittest.main()
