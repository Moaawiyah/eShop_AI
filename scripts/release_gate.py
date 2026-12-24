#!/usr/bin/env python3
"""Publish gate (m7-08, ADR-0025): refuse to publish a commit that is not proven green on `main`.

    GITHUB_REPOSITORY=owner/name COMMIT=<sha> GITHUB_TOKEN=... release_gate.py

For each workflow in REQUIRED, the latest run of that workflow file for exactly COMMIT on `main`
(push, weekly schedule or manual run; pull request and tag runs never count) must have completed with
success, and so must each named job in it. Anything that cannot be proven (no run, still running, any
other conclusion, a partial listing, an API error) fails. Only the GitHub Actions API is read
(`actions: read`), so a commit status or a check of another app or workflow cannot satisfy the gate.
It never waits: while a run is still going it says so, and the job is re-run afterwards.
Standard library only. Exit codes: 0 publish may continue, 1 refused.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

REQUIRED = (("ci.yml", ("CI result",)), ("security.yml", ("Security result", "Gitleaks")))
EVENTS = ("push", "schedule", "workflow_dispatch")
Fetch = Callable[[str], Any]


def listing(fetch: Fetch, path: str, key: str) -> list[dict[str, Any]]:
    data = fetch(path)
    items = data[key]
    if data["total_count"] > len(items):
        raise ValueError(f"partial listing of {key} ({len(items)} of {data['total_count']})")
    return list(items)


def counts(run: dict[str, Any], repo: str, sha: str, workflow: str) -> bool:
    return (
        run["head_sha"] == sha
        and run["head_branch"] == "main"
        and run["event"] in EVENTS
        and (run["head_repository"] or {}).get("full_name") == repo
        and run["path"].split("@")[0] == f".github/workflows/{workflow}"
    )


def check_workflow(fetch: Fetch, repo: str, sha: str, workflow: str, names: tuple[str, ...]) -> list[str]:
    query = f"head_sha={sha}&branch=main&per_page=100"
    runs = listing(fetch, f"/repos/{repo}/actions/workflows/{workflow}/runs?{query}", "workflow_runs")
    runs = [r for r in runs if counts(r, repo, sha, workflow)]
    if not runs:
        return [f"no {workflow} run on main for {sha}; only a commit that main's own runs tested is published"]
    run = max(runs, key=lambda r: (r["run_started_at"], r["run_number"]))  # a re-run starts anew
    where = f"{workflow} run {run['id']} for {sha}"
    if run["status"] != "completed":
        return [f"{where} is still {run['status']}; wait for it to finish, then re-run the failed jobs of this run"]
    if run["conclusion"] != "success":
        return [f"{where} concluded {run['conclusion']}; fix or re-run it, then re-run the failed jobs of this run"]
    jobs = listing(fetch, f"/repos/{repo}/actions/runs/{run['id']}/jobs?filter=latest&per_page=100", "jobs")
    problems = []
    for name in names:
        found = [(j["status"], j["conclusion"]) for j in jobs if j["name"] == name]
        if found != [("completed", "success")]:
            problems.append(f"{where}: job '{name}' did not succeed ({found or 'missing'})")
    return problems


def problems(fetch: Fetch, repo: str, sha: str) -> list[str]:
    found: list[str] = []
    for workflow, names in REQUIRED:
        found += check_workflow(fetch, repo, sha, workflow, names)
    return found


def github(api: str, token: str) -> Fetch:
    def fetch(path: str) -> Any:
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "release-gate"}
        with urllib.request.urlopen(urllib.request.Request(api + path, headers=headers), timeout=30) as reply:
            return json.load(reply)

    return fetch


def main(env: Mapping[str, str], fetch: Fetch | None = None) -> int:
    try:
        repo, sha, token = env["GITHUB_REPOSITORY"], env["COMMIT"], env["GITHUB_TOKEN"]
        if not (repo and sha and token):
            raise ValueError("GITHUB_REPOSITORY, COMMIT and GITHUB_TOKEN must be set")
        found = problems(fetch or github(env.get("GITHUB_API_URL", "https://api.github.com"), token), repo, sha)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        found = [f"cannot prove that the commit passed CI and Security: {type(error).__name__}: {error}"]
    for problem in found:
        print(f"::error::Not publishing: {problem}")
    if not found:
        print(f"CI and Security succeeded on main for {sha}.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(os.environ))
