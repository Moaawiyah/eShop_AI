"""When the reported state of a component changes: after several rounds that agree, never sooner."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import IntEnum


class State(IntEnum):
    """In the order of the overall status: the highest one wins."""

    OK = 0
    UNKNOWN = 1  # could not be read, for example because PostgreSQL is down
    DEGRADED = 2
    FAILED = 3

    @property
    def label(self) -> str:
        return self.name.lower()


@dataclass(frozen=True, slots=True)
class Verdict:
    """What one round found. `reason` is for the log: a fixed word or the name of an
    exception type, never a message or an address."""

    state: State
    reason: str = ""


OK = Verdict(State.OK)


@dataclass(frozen=True, slots=True)
class Change:
    before: State
    after: State
    reason: str


class Tracker:
    """The state of one component.

    It gets worse when each of the last `rounds` rounds was worse than it, and only as bad as the
    mildest of them; it gets better by the same rule. A component that alternates keeps its state.
    Rounds without an answer (`UNKNOWN`) prove nothing: only as many of them in a row count.
    The first result is always a change, so the log also says why a component starts as unknown.
    """

    def __init__(self, rounds: int, now: float) -> None:
        self.state = State.UNKNOWN
        self.since = now
        self._rounds = rounds
        self._recent: deque[Verdict] = deque(maxlen=rounds)
        self._unknown = 0
        self._settled = False

    def observe(self, verdict: Verdict, now: float) -> Change | None:
        if verdict.state is State.UNKNOWN:
            self._unknown += 1
            if self._unknown < self._rounds:
                return None
            self._recent.clear()
            return self._change(verdict, now)
        self._unknown = 0
        self._recent.append(verdict)
        if len(self._recent) < self._rounds:
            return None
        mildest = min(self._recent, key=lambda item: item.state)
        worst = max(self._recent, key=lambda item: item.state)
        if self.state is State.UNKNOWN or mildest.state > self.state:
            return self._change(mildest, now)
        if worst.state < self.state:
            return self._change(worst, now)
        return None

    def _change(self, verdict: Verdict, now: float) -> Change | None:
        if self._settled and verdict.state is self.state:
            return None
        self._settled = True
        change = Change(self.state, verdict.state, verdict.reason)
        self.state, self.since = verdict.state, now
        return change
