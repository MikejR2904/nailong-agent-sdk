"""Does the record of earlier inquiries teach which check to do first, on mixes never seen?

Each flow is drawn at random. It has ten kinds of causes, some common and some rare, and twelve
checks that take from ten seconds to half an hour. A check raises its figure for one or two of the
causes, misses them at times and gives false alarms. Three checks show nothing at all. The scripted
agent does not know this: what it believes a check is good for is wrong for a quarter of them. A
fix takes 15 minutes, or two hours in a second round, and always shows whether its cause was
real, so it is a check as well.

The record is filled with problems that have one cause each. The test problems have two or three
causes at once. Every way of choosing gets the same problems, and every check gives each of them
the same result. The agent runs through the app's own inquiry store; no model is called.

    apps/nailong_cli/.venv/Scripts/python -m benchmarks.learning.investigate
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean, stdev
from typing import Any

from nailong_cli.inquiry import Cause, Expected, Inquiries, follow
from nailong_cli.investigating import (
    ANY,
    CHANGE,
    STEP_SECONDS,
    Experience,
    Tried,
    check_of,
    said_and_came,
)

KINDS = 10
CHECKS = 12
EMPTY_CHECKS = 3
LISTED = 6
WRONG_BELIEF = 0.25
SECONDS = (10, 30, 120, 600, 1800)
FIX_SECONDS = (900, 7200)
FIX = "gain of fixing"
HIGH, LOW, EDGE = 100, 10, 50
HISTORY = (0, 5, 10, 20, 40)
MIXES = 12
FLOWS = 60
FIRST = 5_000
_NAMES = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu".split()


@dataclass(frozen=True)
class Check:
    name: str
    seconds: int
    shows: frozenset[str]
    believed: frozenset[str]
    hit: float
    false_alarm: float


@dataclass(frozen=True)
class Problem:
    causes: frozenset[str]
    listed: tuple[str, ...]
    high: dict[str, bool]


@dataclass(frozen=True)
class Flow:
    kinds: tuple[str, ...]
    weights: tuple[float, ...]
    checks: tuple[Check, ...]
    fix_seconds: int

    def problem(self, rng: random.Random, count: int, *, hidden: bool = False) -> Problem:
        causes: set[str] = set()
        while len(causes) < count:
            causes.add(rng.choices(self.kinds, self.weights)[0])
        others = [kind for kind in self.kinds if kind not in causes]
        listed = rng.sample(others, LISTED if hidden else LISTED - count)
        listed += [] if hidden else sorted(causes)
        rng.shuffle(listed)
        high = {
            check.name: rng.random() < (check.hit if check.shows & causes else check.false_alarm)
            for check in self.checks
        }
        return Problem(frozenset(causes), tuple(listed), high)


def flow(rng: random.Random, fix_seconds: int) -> Flow:
    kinds = tuple(f"cause {_NAMES[number]}" for number in range(KINDS))
    checks = []
    for number in range(CHECKS):
        empty = number < EMPTY_CHECKS
        shows = frozenset() if empty else frozenset(rng.sample(kinds, rng.choice((1, 2))))
        wrong = empty or rng.random() < WRONG_BELIEF
        believed = frozenset(rng.sample(kinds, rng.choice((1, 2)))) if wrong else shows
        alarm = rng.uniform(0.02, 0.35)
        hit = alarm if empty else rng.uniform(0.6, 0.98)
        name, seconds = f"check {_NAMES[number]}", rng.choice(SECONDS)
        checks.append(Check(name, seconds, shows, believed, hit, alarm))
    weights = tuple(1 / (rank + 1) for rank in rng.sample(range(KINDS), KINDS))
    return Flow(kinds, weights, tuple(rng.sample(checks, CHECKS)), fix_seconds)


class _Lines:
    """A journal in memory: what is measured is what the record teaches, not how it is sealed."""

    def __init__(self, events: list[dict[str, Any]]) -> None:
        self.events = list(events)

    def read(self) -> list[dict[str, Any]]:
        return self.events

    require = read

    def append(self, line: dict[str, Any]) -> None:
        self.events.append(line)


class _Store(Inquiries):
    def __init__(self, events: list[dict[str, Any]] = (), known: Experience | None = None) -> None:
        self._given = known
        super().__init__(Path("unused"))
        self.journal = _Lines(events)
        self._known: dict[str, dict[str, Any]] = {}
        self._read = 0
        self._taught: tuple[int, Experience] | None = None

    def _states(self) -> dict[str, dict[str, Any]]:
        for event in self.journal.events[self._read :]:
            follow(self._known, event)
        self._read = len(self.journal.events)
        return self._known

    def experience(self) -> Experience:
        """What the finished inquiries teach, counted again only when one more is finished."""

        if self._given is not None:
            return self._given
        done = [state for state in self.listing() if state["status"] == "closed"]
        if self._taught is None or self._taught[0] != len(done):
            self._taught = len(done), Experience(done)
        return self._taught[1]

    def _locked(self):
        return nullcontext()


@dataclass
class _Seen:
    """The results of one agent, with the time that the checks are said to take."""

    texts: list[str] = field(default_factory=list)
    took: list[float] = field(default_factory=list)

    def add(self, text: str, seconds: float) -> None:
        self.texts.append(text)
        self.took.append(seconds)

    def holding(self, quote: str) -> list[tuple[int, str]]:
        return [(n, "run_command") for n, text in enumerate(self.texts, 1) if quote in text]

    def text(self, number: int) -> str:
        return self.texts[number - 1]

    def seconds(self, after: int, until: int) -> float:
        return sum(self.took[after:until])


Choose = Callable[[list[Check]], Check]


class Agent:
    """Checks until each cause left has a result that fits it, then fixes until the goal is met."""

    def __init__(
        self, store: Inquiries, choose: Choose | None, flow_: Flow, problem: Problem
    ) -> None:
        self.store, self.choose, self.flow, self.problem = store, choose, flow_, problem
        self.seen = _Seen()
        self.found: list[str] = []
        self.fixed: set[str] = set()
        self.fitted: set[str] = set()
        causes = [
            Cause(cause=kind, wrong_if="its check is low", kind=kind) for kind in problem.listed
        ]
        self.ident = store.open("find it", "slack is met", causes)["id"]
        self.ids = {kind: f"c{number}" for number, kind in enumerate(problem.listed, 1)}

    def open_kinds(self) -> set[str]:
        state = self.store.get(self.ident)
        return {item["cause"] for item in state["causes"] if item["status"] == "open"}

    def test(
        self, name: str, kinds: set[str], high: bool, seconds: float, likely: float, change=False
    ) -> None:
        expected = [
            Expected(cause=self.ids[kind], at_least=EDGE, likely=likely) for kind in sorted(kinds)
        ]
        made = self.store.predict(
            self.ident, f"run {name}", name, expected, "the goal needs it", change
        )
        before = len(self.seen.texts)
        value = HIGH if high else LOW
        text = f"{name} gives: {value} [{before}]"
        self.seen.add(text, seconds)
        quote = f"{name} gives: {value}"
        self.store.observe(self.ident, made["prediction"], str(value), quote, self.seen, before)

    def unsettled(self) -> set[str]:
        return self.open_kinds() - self.fitted - set(self.found)

    def look(self) -> None:
        """Check until every open cause has a result that fits it. A fix counts as a check."""

        left = [*self.flow.checks, *(self.fixing(kind) for kind in self.problem.listed)]
        while set(self.found) != self.problem.causes and (unsettled := self.unsettled()):
            able = [check for check in left if check.believed & unsettled]
            check = self.choose(able)
            left.remove(check)
            if check.name.startswith(FIX):
                self.fix(*check.believed)
                continue
            high = self.problem.high[check.name]
            believed = set(check.believed & self.open_kinds()) - set(self.found)
            self.test(check.name, believed, high, check.seconds, _overconfident(check))
            self.fitted |= believed if high else set()

    def follow_the_record(self) -> None:
        """Do what the app says: act on a likely cause, else the check it suggests, else a quick
        one without a record. Causes that a check spoke against come last, the likeliest first."""

        left = list(self.flow.checks)
        while set(self.found) != self.problem.causes:
            told = self.store.experience().next_checks(self.store.get(self.ident))
            kinds = {ident: kind for kind, ident in self.ids.items()}
            open_ = self.open_kinds() - self.fixed
            if "act_on" in told and kinds[told["act_on"]] in open_:
                self.fix(kinds[told["act_on"]])
                continue
            able = [check for check in left if check.believed & open_]
            if able and (check := from_the_record(able, told)) is not None:
                left.remove(check)
                high = self.problem.high[check.name]
                self.test(check.name, set(check.believed & open_), high, check.seconds, 0.9)
                continue
            self.fix_likeliest(told.get("likely_by_record", {}))

    def fix_likeliest(self, chances: dict[str, float]) -> None:
        still = self.open_kinds()
        rest = [kind for kind in self.problem.listed if kind not in self.fixed]
        kind = max(rest, key=lambda kind: (kind in still, chances.get(self.ids[kind], 0.5)))
        if kind not in still:
            self.store.revise(self.ident, "goal not met", [], [self.ids[kind]], [], [])
        self.fix(kind)

    def fixing(self, kind: str) -> Check:
        alone = frozenset([kind])
        return Check(f"{FIX} {kind}", self.flow.fix_seconds, alone, alone, 1.0, 0.0)

    def fix(self, kind: str) -> None:
        real = kind in self.problem.causes
        self.fixed.add(kind)
        self.test(f"{FIX} {kind}", {kind}, real, self.flow.fix_seconds, 0.9, change=True)
        self.found += [kind] if real else []

    def solve(self) -> float:
        """Work until the goal is met and return the seconds it took."""

        if self.choose is None:
            self.follow_the_record()
        else:
            self.look()
        state, still = self.store.get(self.ident), self.open_kinds()
        held = {
            kind: sum(bool(item["fits"].get(self.ids[kind])) for item in state["predictions"])
            for kind in self.problem.listed
        }
        for kind in sorted(self.problem.listed, key=lambda kind: (kind not in still, -held[kind])):
            if kind in self.fixed or set(self.found) == self.problem.causes:
                continue
            if kind not in still:
                self.store.revise(self.ident, "goal not met", [], [self.ids[kind]], [], [])
            self.fix(kind)
        self.seen.add("slack is met", 0)
        self.store.close(
            self.ident,
            [self.ids[kind] for kind in self.found],
            "Found.",
            self.seen,
            "slack is met",
            "the goal is met",
            other_cause="something else",
        )
        return sum(self.seen.took) + STEP_SECONDS * len(self.seen.took)


def _overconfident(check: Check) -> float:
    return round(0.6 + 0.4 * check.hit, 2)


def as_listed(able: list[Check]) -> Check:
    return able[0]


def cheapest(able: list[Check]) -> Check:
    return min(able, key=lambda check: check.seconds)


def from_the_record(able: list[Check], told: dict[str, Any]) -> Check | None:
    little = set(told.get("told_little_before", ()))
    rows = [row["check"] for row in told.get("try_next", ())]
    by_name = {check.name: check for check in able}
    new = [check for check in able if check.name not in little and check.name not in rows]
    quick = min(new, key=lambda check: check.seconds) if new else None
    best = next((by_name[name] for name in rows if name in by_name), None)
    if best is None:
        return quick
    if quick is not None and quick.seconds < told.get("new_check_if_under_seconds", 0):
        return quick
    return best


def perfect(here: Flow, rng: random.Random) -> Experience:
    """The record that an endless past would leave: every check and cause with its true shares."""

    many = 100_000
    known = Experience([])
    known.finished = many
    drawn = [here.problem(rng, rng.choice((2, 3))) for _ in range(5_000)]
    for check in here.checks:
        known._last[check_of(check.name)] = {"measure": check.name, "action": "run it"}
        known._seconds[check_of(check.name)] = [float(check.seconds)]
        for kind in check.believed:
            for real, row in ((True, "real"), (False, "absent")):
                some = [
                    check.hit if check.shows & one.causes else check.false_alarm
                    for one in drawn
                    if kind in one.listed and (kind in one.causes) is real
                ]
                held = round(many * mean(some))
                setattr(known.tried[check_of(check.name), kind], row, [many - held, held])
    for kind in here.kinds:
        known.named[kind] = sum(kind in one.listed for one in drawn)
        known.real[kind] = sum(kind in one.causes for one in drawn)
    known.tried[CHANGE, ANY] = Tried([0, many], [many, 0])
    known._last[CHANGE] = {"measure": FIX, "action": "fix"}
    known._seconds[CHANGE] = [float(here.fix_seconds)]
    return known


def history(flow_: Flow, rng: random.Random, count: int) -> list[list[dict[str, Any]]]:
    """The record after each of ``count`` problems with one cause, solved as today."""

    store = _Store()
    after = [[]]
    for _ in range(count):
        Agent(store, cheapest, flow_, flow_.problem(rng, 1)).solve()
        after.append(list(store.journal.events))
    return after


def one_flow(seed: int, fix_seconds: int) -> dict[str, Any]:
    rng = random.Random(seed)
    here, elsewhere = flow(rng, fix_seconds), flow(rng, fix_seconds)
    past = history(here, rng, max(HISTORY))
    foreign = history(elsewhere, rng, max(HISTORY))[-1]
    mixes = [here.problem(rng, rng.choice((2, 3))) for _ in range(MIXES)]

    def spent(choose: Choose | None, events: list[dict[str, Any]] = (), known=None) -> float:
        return mean(Agent(_Store(events, known), choose, here, mix).solve() for mix in mixes)

    rows = {
        "as listed": spent(as_listed),
        "cheapest first": spent(cheapest),
        **{f"record of {size}": spent(None, past[size]) for size in HISTORY},
        "record of another flow": spent(None, foreign),
        "perfect record": spent(None, known=perfect(here, rng)),
    }
    return {"seconds": rows, **_certainty(here, past[-1], mixes), **_unnamed(here, past[-1], rng)}


def _certainty(here: Flow, events: list[dict[str, Any]], mixes: list[Problem]) -> dict[str, float]:
    known = _Store(events).experience()
    store = _Store()
    for mix in mixes:
        Agent(store, cheapest, here, mix).look()
    pairs = [pair for state in store.listing() for pair in said_and_came(state)]
    return {
        "brier_as_said": mean((said - held) ** 2 for said, held in pairs),
        "brier_corrected": mean((known.corrected(said) - held) ** 2 for said, held in pairs),
    }


def _unnamed(here: Flow, events: list[dict[str, Any]], rng: random.Random) -> dict[str, float]:
    """How often the questions before a conclusion name the real cause when nobody listed it."""

    hits, first = [], []
    for _ in range(MIXES):
        problem = here.problem(rng, 1, hidden=True)
        store = _Store(events)
        agent = Agent(store, cheapest, here, problem)
        agent.look()
        points = Experience(store.listing()).against(store.get(agent.ident), [])
        (real,) = problem.causes
        hits.append(any(f'"{real}"' in point for point in points))
        first.append(bool(points) and f'"{real}"' in points[0])
    return {"unnamed_cause_raised": mean(hits), "unnamed_cause_raised_first": mean(first)}


def measure(fix_seconds: int, flows: int = FLOWS, first: int = FIRST) -> dict[str, Any]:
    with ProcessPoolExecutor(max_workers=4) as pool:
        found = list(pool.map(one_flow, range(first, first + flows), [fix_seconds] * flows))
    base = [item["seconds"]["cheapest first"] for item in found]
    rows = {}
    for name in found[0]["seconds"]:
        saved = [1 - item["seconds"][name] / b for item, b in zip(found, base, strict=True)]
        rows[name] = {
            "minutes": round(mean(item["seconds"][name] for item in found) / 60, 1),
            "saved": round(mean(saved), 3),
            "standard_error": round(stdev(saved) / len(saved) ** 0.5, 3),
            "flows_better": sum(item > 0 for item in saved),
        }
    means = {
        name: round(mean(item[name] for item in found), 3) for name in found[0] if name != "seconds"
    }
    return {"flows": flows, "fix_minutes": fix_seconds // 60, "ways": rows, **means}


if __name__ == "__main__":
    print(json.dumps([measure(seconds) for seconds in FIX_SECONDS], indent=2))
