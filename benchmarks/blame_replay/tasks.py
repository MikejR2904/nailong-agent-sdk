"""Small sizing tasks whose every step is known, with one planted mistake that spoils the result.

Five steps: find the worst case, note an unrelated figure, work out what is missing, how many parts
that takes, and the plan. The second step never matters. Each step is shown its own data and the
findings before it, as an agent that opens one file at a time would be.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

WORST, ASIDE, MISSING, COUNT, PLAN = 1, 2, 3, 4, 5
KEYS = {
    WORST: ("case", "value"),
    ASIDE: ("figure",),
    MISSING: ("missing",),
    COUNT: ("count",),
    PLAN: ("count", "total"),
}
type Finding = dict[str, str | int]

FREQUENCY = "The clock period is {aside} ps. Give the clock frequency in MHz (figure)."
WORDS = {
    "timing": {
        "goal": "Close the setup timing of a path by adding buffers.",
        "worst": "The path is too slow by this many ps in each corner:\n{table}\n"
        "Give the corner (key: case) where it is too slow by the most, and by how much (value).",
        "missing": "Buffers must win back the value of step 1 plus {margin} ps of margin. "
        "Give the sum (missing).",
        "count": "One buffer wins back this many ps in each corner:\n{gains}\n"
        "Take the corner of step 1. Divide the sum of step 3 by what one buffer wins back there "
        "and round up to a whole number (count).",
        "plan": "One buffer takes {size} units of area. Give the number of buffers of step 4 "
        "(count) and the area they take together (total).",
        "cases": ("slow cold", "slow hot", "typical"),
    },
    "power": {
        "goal": "Bring the power of a block under its limit by gating banks of registers.",
        "worst": "The block is above its power limit by this many uW in each mode:\n{table}\n"
        "Give the mode (key: case) where it is above by the most, and by how much (value).",
        "missing": "Gating must save the value of step 1 plus {margin} uW of reserve. "
        "Give the sum (missing).",
        "count": "Gating one bank saves this many uW in each mode:\n{gains}\n"
        "Take the mode of step 1. Divide the sum of step 3 by what one bank saves there and "
        "round up to a whole number (count).",
        "plan": "Gating one bank takes {size} units of area. Give the number of banks of step 4 "
        "(count) and the area they take together (total).",
        "cases": ("video", "camera", "idle"),
    },
}


@dataclass(frozen=True)
class SizingTask:
    name: str
    kind: str
    values: dict[str, int]
    gains: dict[str, int]
    margin: int
    size: int
    period: int
    origin: int

    def step(self, number: int) -> str:
        words = WORDS[self.kind]
        listed = {
            "table": "\n".join(f"- {case}: {value}" for case, value in self.values.items()),
            "gains": "\n".join(f"- {case}: {gain}" for case, gain in self.gains.items()),
        }
        name = ("worst", "aside", "missing", "count", "plan")[number - 1]
        text = str(words.get(name, FREQUENCY))
        return text.format(aside=self.period, margin=self.margin, size=self.size, **listed)

    @property
    def goal(self) -> str:
        return str(WORDS[self.kind]["goal"])

    def right(self, number: int, before: dict[int, Finding] | None = None) -> Finding:
        """What the step should find given the findings ``before`` it, right or wrong."""

        before = before or {}
        if number == WORST:
            case = max(self.values, key=lambda name: self.values[name])
            return {"case": case, "value": self.values[case]}
        if number == ASIDE:
            return {"figure": round(1_000_000 / self.period)}
        worst = before.get(WORST) or self.right(WORST)
        if number == MISSING:
            return {"missing": int(worst["value"]) + self.margin}
        missing = before.get(MISSING) or self.right(MISSING, before)
        if number == COUNT:
            return {"count": math.ceil(int(missing["missing"]) / self.gains[str(worst["case"])])}
        count = int((before.get(COUNT) or self.right(COUNT, before))["count"])
        return {"count": count, "total": count * self.size}

    def planted(self, number: int) -> Finding | None:
        """The mistake this step makes in the recorded run, if it makes one."""

        if number == ASIDE:
            return {"figure": round(1_000_000 / self.period) // 2}
        if number != self.origin:
            return None
        if number == WORST:
            case = sorted(self.values, key=lambda name: self.values[name])[-2]
            return {"case": case, "value": self.values[case]}
        if number == MISSING:
            return {"missing": self.values[str(self.right(WORST)["case"])]}
        return {"count": int(self.right(COUNT)["count"]) - 1}


def write(finding: Finding) -> str:
    return ", ".join(f"{name}={value}" for name, value in finding.items())


def read(text: str) -> Finding:
    pairs = (part.split("=", 1) for part in text.split(", ") if "=" in part)
    return {name: int(value) if value.isdigit() else value for name, value in pairs}


def make_tasks(count: int, seed: int = 20261228) -> list[SizingTask]:
    """Tasks whose planted mistake changes the plan, three origins and two kinds in turn."""

    draw = random.Random(seed)
    made: list[SizingTask] = []
    while len(made) < count:
        kind = ("timing", "power")[len(made) % 2]
        cases = list(WORDS[kind]["cases"])
        draw.shuffle(cases)
        found = SizingTask(
            name=f"{kind}-{len(made) + 1:02d}",
            kind=kind,
            values={case: draw.randrange(20, 160) for case in cases},
            gains={case: draw.randrange(7, 24) for case in cases},
            margin=draw.randrange(15, 60),
            size=draw.randrange(3, 13),
            period=draw.choice([400, 500, 625, 800, 1_250, 2_000]),
            origin=(WORST, MISSING, COUNT)[(len(made) // 2) % 3],
        )
        wrong = {found.origin: found.planted(found.origin) or {}}
        distinct = len(set(found.values.values())) == len(cases)
        if distinct and found.right(PLAN, wrong) != found.right(PLAN):
            made.append(found)
    return made
