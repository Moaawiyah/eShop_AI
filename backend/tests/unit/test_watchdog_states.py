"""When a state changes, and what the answers of a round mean (SHOP-090)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core.settings import Settings
from app.core.telemetry.catalog import WATCHDOG_STATE
from app.platform.gatekeeper import BudgetReading
from app.platform.jobs import JobSignals, JobStats
from app.watchdog.checks import Round, judge
from app.watchdog.probes import Answer, JobReading
from app.watchdog.states import State, Tracker, Verdict

NOW = datetime(2027, 1, 1, 12, tzinfo=UTC)
UPTIME = 3600.0
STATES = {"o": State.OK, "d": State.DEGRADED, "f": State.FAILED, "u": State.UNKNOWN}


def states_after(rounds: str) -> str:
    tracker = Tracker(3, now=0)
    letters = {state: letter for letter, state in STATES.items()}
    seen = ""
    for number, letter in enumerate(rounds, start=1):
        change = tracker.observe(Verdict(STATES[letter]), number)
        assert (change is not None) == (tracker.since == number)
        seen += letters[tracker.state]
    return seen


@pytest.mark.parametrize(
    ("rounds", "expected"),
    [
        ("ooo", "uuo"),  # unknown until enough rounds agree
        ("oooffo", "uuoooo"),  # two bad rounds are no failure
        ("ooofff", "uuooof"),
        ("ooofffoo", "uuooofff"),  # two good rounds are no recovery
        ("ooofffooo", "uuooofffo"),
        ("ooofofofof", "uuoooooooo"),  # alternating never flaps
        ("ooofdfdfd", "uuooodddd"),  # always bad, never settled: the milder one
        ("ooofffdod", "uuooofffd"),  # better by the same rule: the worst of the last three
        ("ooouufo", "uuooooo"),  # a gap proves nothing
        ("ooouuu", "uuooou"),
        ("ooouuufff", "uuooouuuf"),
        ("fuffo", "uuuff"),
    ],
)
def test_a_state_changes_only_after_three_rounds(rounds: str, expected: str) -> None:
    assert states_after(rounds) == expected


def test_a_change_names_both_states_and_the_reason() -> None:
    tracker = Tracker(2, now=0)
    tracker.observe(Verdict(State.FAILED, "timeout"), 1)
    change = tracker.observe(Verdict(State.FAILED, "timeout"), 2)
    assert change is not None
    assert (change.before, change.after, change.reason) == (
        State.UNKNOWN,
        State.FAILED,
        "timeout",
    )


def test_a_start_without_an_answer_is_reported_once() -> None:
    tracker = Tracker(2, now=0)
    changes = [tracker.observe(Verdict(State.UNKNOWN, "timeout"), n) for n in range(1, 6)]
    assert [change.reason for change in changes if change] == ["timeout"]


def ago(seconds: float | None) -> datetime | None:
    return None if seconds is None else NOW - timedelta(seconds=seconds)


def jobs(
    beat: float | None = 5,
    waits: float | None = None,
    activity: float | None = None,
    leased: int = 0,
    due: int = 0,
    retrying: int = 0,
    letters: int = 0,
    overdue: bool = False,
    fired: bool = True,
    fresh: int | None = None,
    stale: int = 0,
    started: float | None = 5000,
) -> Answer[JobReading]:
    """`beat=None`: no worker ever; `started`: when the newest one started."""
    stats = JobStats(due, 0, leased, 7, {"cleanup": overdue})
    if fresh is None:
        fresh = int(beat is not None and beat <= 90)
    signals = JobSignals(
        new_dead_letters=letters,
        retrying=retrying,
        oldest_due_at=ago(waits),
        leased=leased,
        last_activity_at=ago(activity),
        last_beat_at=ago(beat),
        fresh_workers=fresh,
        stale_workers=stale,
        newest_start_at=None if beat is None else ago(started),
        fired_schedules=frozenset({"cleanup"}) if fired else frozenset(),
    )
    return Answer(JobReading(NOW, stats, signals, 9, 100), 0.01)


def found(**changes: Any) -> Round:
    good: dict[str, Any] = {
        "database": Answer(True, 0.01),
        "jobs": jobs(),
        "redis": Answer(True, 0.01),
        "budgets": Answer([], 0.01),
        "api": Answer(True, 0.01),
    }
    return Round(**(good | changes))


@pytest.fixture
def limits(make_settings: Callable[..., Settings]) -> Settings:
    return make_settings()


def test_a_quiet_system_is_ok_everywhere(limits: Settings) -> None:
    verdicts = judge(found(), limits, UPTIME)
    assert set(verdicts) == WATCHDOG_STATE.labels["component"]
    assert {verdict.state for verdict in verdicts.values()} == {State.OK}


@pytest.mark.parametrize("name", ["database", "redis", "api"])
def test_a_dependency_without_an_answer_failed_and_a_slow_one_is_degraded(
    limits: Settings, name: str
) -> None:
    down = judge(found(**{name: Answer(None, error="timeout")}), limits, UPTIME)[name]
    assert (down.state, down.reason) == (State.FAILED, "timeout")
    assert judge(found(**{name: Answer(False, 0.01)}), limits, UPTIME)[name].state is State.FAILED
    assert judge(found(**{name: Answer(True, 1.5)}), limits, UPTIME)[name].state is State.DEGRADED


def test_numbers_that_cannot_be_read_are_unknown_not_failed(limits: Settings) -> None:
    lost: Answer[Any] = Answer(None, error="timeout")
    verdicts = judge(found(jobs=lost, budgets=lost), limits, UPTIME)
    unknown = {name for name, verdict in verdicts.items() if verdict.state is State.UNKNOWN}
    assert unknown == {"worker", "queue", "jobs", "dead_letters", "schedules", "gatekeeper"}


@pytest.mark.parametrize(
    ("reading", "expected"),
    [
        ({"beat": 5}, State.OK),
        ({"beat": 90}, State.OK),
        ({"beat": 91}, State.FAILED),
        ({"beat": None}, State.FAILED),
        ({"beat": 5, "waits": 301}, State.FAILED),  # a beat somebody else writes
        ({"beat": 5, "waits": 301, "leased": 1}, State.OK),  # one long job, the others wait
        ({"beat": 5, "waits": 301, "activity": 20}, State.OK),  # a backlog that moves
        ({"beat": 5, "waits": 299}, State.OK),
        ({"beat": 500, "leased": 1}, State.DEGRADED),
        ({"beat": None, "activity": 20}, State.DEGRADED),
        ({"beat": 500, "activity": 500}, State.FAILED),
    ],
)
def test_the_worker_needs_a_beat_and_a_moving_queue(
    limits: Settings, reading: dict[str, Any], expected: State
) -> None:
    assert judge(found(jobs=jobs(**reading)), limits, UPTIME)["worker"].state is expected


def test_the_reason_tells_never_started_from_stopped(limits: Settings) -> None:
    never = judge(found(jobs=jobs(beat=None)), limits, UPTIME)["worker"]
    stopped = judge(found(jobs=jobs(beat=500)), limits, UPTIME)["worker"]
    assert (never.state, never.reason) == (State.FAILED, "never_started")
    assert (stopped.state, stopped.reason) == (State.FAILED, "no_beat")


@pytest.mark.parametrize("beat", [None, 500])
def test_a_missing_worker_may_still_be_starting(limits: Settings, beat: float | None) -> None:
    """Both processes start together; the state is not `ok` meanwhile, and nothing else waits."""
    missing = found(jobs=jobs(beat=beat))
    early = judge(missing, limits, 119)["worker"]
    assert (early.state, early.reason) == (State.UNKNOWN, "may_be_starting")
    assert judge(missing, limits, 120)["worker"].state is State.FAILED
    stuck = judge(found(jobs=jobs(beat=5, waits=301)), limits, 0)["worker"]
    assert stuck.state is State.FAILED


def test_a_healthy_worker_does_not_hide_a_silent_one(limits: Settings) -> None:
    verdict = judge(found(jobs=jobs(beat=5, fresh=1, stale=1)), limits, UPTIME)["worker"]
    assert (verdict.state, verdict.reason) == (State.DEGRADED, "a_worker_is_silent")


@pytest.mark.parametrize(
    ("reading", "expected"),
    [
        ({"beat": None}, State.UNKNOWN),  # a new installation: no worker yet
        ({"beat": 5, "started": 119}, State.UNKNOWN),  # it has not had the time
        ({"beat": 5, "started": 121}, State.DEGRADED),
    ],
)
def test_a_schedule_that_never_ran_is_late_only_after_a_worker_had_the_time(
    limits: Settings, reading: dict[str, Any], expected: State
) -> None:
    never = jobs(overdue=True, fired=False, **reading)
    assert judge(found(jobs=never), limits, UPTIME)["schedules"].state is expected


@pytest.mark.parametrize(
    ("component", "below", "reached"),
    [
        ("queue", {"waits": 300}, {"waits": 301}),
        ("queue", {"due": 100}, {"due": 101}),
        ("jobs", {"retrying": 4}, {"retrying": 5}),
        ("dead_letters", {"letters": 0}, {"letters": 1}),
        ("schedules", {"overdue": False}, {"overdue": True}),
    ],
)
def test_the_thresholds_of_the_job_system(
    limits: Settings, component: str, below: dict[str, Any], reached: dict[str, Any]
) -> None:
    assert judge(found(jobs=jobs(**below)), limits, UPTIME)[component].state is State.OK
    assert judge(found(jobs=jobs(**reached)), limits, UPTIME)[component].state is State.DEGRADED


@pytest.mark.parametrize(
    ("used", "limit", "expected"),
    [(79, 100, State.OK), (80, 100, State.DEGRADED), (0, 0, State.OK), (200, 100, State.DEGRADED)],
)
def test_a_budget_that_is_almost_used(
    limits: Settings, used: int, limit: int, expected: State
) -> None:
    readings = [BudgetReading("mock", "tokens_day", 0, 10), BudgetReading("x", "y", used, limit)]
    assert (
        judge(found(budgets=Answer(readings, 0.0)), limits, UPTIME)["gatekeeper"].state is expected
    )
