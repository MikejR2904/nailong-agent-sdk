"""A harder test: paths with one, two or three causes at once, found by checks that cost something.

The report shows only the missing time and facts that mislead: a memory at the start or a crowded
place that costs nothing here. Each check gives one figure that a cause raises above its usual
range; one check sees three causes together. A fix wins back the share of its cause and nothing
else. A check costs 1 and a fix 4. The path is closed when no time is missing.

Pruning helps here, and pruning too much fails: the first cause found is often not the only one.
Without a model, the ways to work are compared by rule:

    apps/nailong_cli/.venv/Scripts/python -m benchmarks.learning.mixed
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from statistics import mean

from benchmarks.learning.world import ACTIONS, RIGHT
from nailong_agent_sdk.starter import FunctionTool, tool

CHECKS = {
    "launch_delay": ("memory", 45, 60),
    "crossing_delay": ("regions", 0, 6),
    "enable_net_delay": ("gated-net", 15, 28),
    "detour_delay": ("crowded", 4, 14),
    "cell_delay": ("weak", 70, 90),
}
WIRES = "all_wire_delay"
IN_WIRES = ("regions", "gated-net", "crowded")
CHECK_COST = 1
FIX_COST = 4
BUDGET = 26
SMALLEST_SHARE = 24
HARM = 14


@dataclass(frozen=True)
class Path:
    name: str
    shares: dict[str, int]
    usual: dict[str, int]
    misleading: str

    @property
    def missing(self) -> int:
        return sum(self.shares.values())

    def figure(self, check: str) -> int:
        if check == WIRES:
            parts = [name for name, (cause, _, _) in CHECKS.items() if cause in IN_WIRES]
            return sum(self.figure(name) for name in parts)
        return self.usual[check] + self.shares.get(CHECKS[check][0], 0)

    def report(self) -> str:
        return (
            f"Block {self.name}. Setup slack is -{self.missing} ps. {self.misleading} "
            "One or more causes add to the missing time."
        )


def paths(seed: int, each: int = 4) -> list[Path]:
    """``each`` paths with one cause, as many with two and as many with three."""

    rng = random.Random(seed)
    misleading = {
        "memory": "The path starts at an SRAM macro.",
        "regions": "The path runs along the edge of a supply region.",
        "gated-net": "The path ends in a clock-gating enable.",
        "crowded": "Packing nearby is 84%.",
        "weak": "There are 21 levels of logic.",
    }
    found = []
    for count in (1, 2, 3):
        for number in range(each):
            present = rng.sample(sorted(RIGHT), count)
            absent = [name for name in sorted(RIGHT) if name not in present]
            found.append(
                Path(
                    f"mix{count}{number}",
                    {name: rng.randint(SMALLEST_SHARE, 60) for name in present},
                    {name: rng.randint(low, high) for name, (_, low, high) in CHECKS.items()},
                    misleading[rng.choice(absent)],
                )
            )
    return found


@dataclass
class Attempt:
    """One path being worked on: what was won so far and what it cost."""

    path: Path
    cost: int = 0
    fixed: set[str] = field(default_factory=set)
    harm: int = 0

    @property
    def missing(self) -> int:
        won = sum(share for cause, share in self.path.shares.items() if cause in self.fixed)
        return self.path.missing - won + self.harm

    @property
    def closed(self) -> bool:
        return self.missing <= 0

    def check(self, name: str) -> int:
        self._pay(CHECK_COST)
        known = CHECKS.get(name)
        done = 0
        if known is not None and known[0] in self.fixed:
            done = self.path.shares.get(known[0], 0)
        elif name == WIRES:
            done = sum(self.path.shares.get(c, 0) for c in IN_WIRES if c in self.fixed)
        elif known is None:
            raise ValueError(f'There is no check "{name}"; checks: {[*CHECKS, WIRES]}.')
        return self.path.figure(name) - done

    def fix(self, action: str) -> int:
        """Apply one fix and return the time still missing."""

        if action not in ACTIONS:
            raise ValueError(f'There is no fix "{action}"; fixes: {[*ACTIONS]}.')
        self._pay(FIX_COST)
        cause = next((name for name, right in RIGHT.items() if right == action), "")
        crowded = "crowded" in self.path.shares and "crowded" not in self.fixed
        if action == "upsize_cells" and crowded:
            self.harm += HARM
        elif cause in self.path.shares:
            self.fixed.add(cause)
        return self.missing

    def _pay(self, cost: int) -> None:
        if self.cost + cost > BUDGET:
            raise ValueError(f"The budget of {BUDGET} is spent ({self.cost} used).")
        self.cost += cost

    def tools(self) -> list[FunctionTool]:
        def run_check(name: str) -> str:
            """Measure one figure of the path. It costs 1."""
            return f"{name} is {self.check(name)} ps. Cost so far {self.cost} of {BUDGET}."

        def apply_fix(name: str) -> str:
            """Apply one fix to the path and time it again. It costs 4."""
            slack = -self.fix(name)
            return f"After {name} the slack is {slack} ps. Cost so far {self.cost} of {BUDGET}."

        return [tool(run_check), tool(apply_fix)]


def _excess(attempt: Attempt, name: str) -> int:
    """What a figure has beyond its usual range, taken from the middle of the range."""

    _, low, high = CHECKS[name]
    found = attempt.check(name)
    return found - (low + high) // 2 if found > high else 0


def _apply(attempt: Attempt, causes: list[str]) -> None:
    for cause in sorted(causes, key=lambda name: name == "weak"):
        if not attempt.closed:
            attempt.fix(RIGHT[cause])


def try_each_fix(attempt: Attempt) -> None:
    for action in ACTIONS:
        if not attempt.closed:
            attempt.fix(action)


def check_everything(attempt: Attempt) -> None:
    _apply(attempt, [CHECKS[name][0] for name in CHECKS if _excess(attempt, name)])


def stop_at_the_first_cause(attempt: Attempt) -> None:
    for name in CHECKS:
        if _excess(attempt, name):
            attempt.fix(RIGHT[CHECKS[name][0]])
            return


def stop_when_the_figures_explain_it(attempt: Attempt) -> None:
    """Look until the causes found add up to the missing time, then fix them."""

    left, found = attempt.path.missing, []
    for name in CHECKS:
        if left < SMALLEST_SHARE // 2:
            break
        if extra := _excess(attempt, name):
            found.append(CHECKS[name][0])
            left -= extra
    _apply(attempt, found)


WAYS: dict[str, Callable[[Attempt], None]] = {
    "try each fix in turn": try_each_fix,
    "check everything, then fix": check_everything,
    "stop at the first cause found": stop_at_the_first_cause,
    "stop when the causes found explain the missing time": stop_when_the_figures_explain_it,
}


def measure(seeds: range = range(50)) -> dict[str, dict[str, float]]:
    rows = {}
    for name, way in WAYS.items():
        tried = [Attempt(path) for seed in seeds for path in paths(seed)]
        for attempt in tried:
            way(attempt)
        rows[name] = {
            "closed": round(mean(item.closed for item in tried), 3),
            "cost": round(mean(item.cost for item in tried), 2),
        }
    return rows


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
