"""Sizing tasks of eighteen steps, or more with more paths. A program knows the right finding of
every step, so when a model fails one by itself, the turn that spoilt the plan is known without a
judge.

Four or more paths are brought within the clock. Each path takes three steps that feed the plan and
one that does not, so a slip can also be harmless. Two last steps add up and compare.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from benchmarks.blame_replay.tasks import Finding

KINDS = ("delay", "aside", "gain", "area")
CORNERS = ("slow cold", "slow hot", "typical")
NEEDED = {
    "delay": ("case", "delay"),
    "aside": ("figure",),
    "gain": ("gain",),
    "area": ("count", "area"),
    "sum": ("total",),
    "plan": ("total", "left"),
}


@dataclass(frozen=True)
class LongTask:
    name: str
    delays: tuple[dict[str, tuple[int, ...]], ...]
    loads: tuple[tuple[int, ...], ...]
    limits: tuple[int, ...]
    margins: tuple[int, ...]
    gains: tuple[dict[str, int], ...]
    sizes: tuple[int, ...]
    room: int

    @property
    def paths(self) -> int:
        return len(self.limits)

    @property
    def steps(self) -> int:
        return self.paths * 4 + 2

    @property
    def goal(self) -> str:
        return (
            f"Bring {self.paths} paths of a circuit within their time limits by adding buffers, "
            f"and tell the area this takes and what is left of the {self.room} units of room."
        )

    def kind(self, number: int) -> str:
        if number > self.paths * 4:
            return "sum" if number == self.steps - 1 else "plan"
        return KINDS[(number - 1) % 4]

    def needs(self, number: int) -> tuple[str, ...]:
        return NEEDED[self.kind(number)]

    def step(self, number: int) -> str:
        kind, path = self.kind(number), (number - 1) // 4
        areas = ", ".join(str(4 * at) for at in range(1, self.paths + 1))
        if kind == "sum":
            return f"Add up the areas (area) of steps {areas}. Give the sum (total)."
        if kind == "plan":
            return (
                f"Repeat the sum of step {self.steps - 1} (total) and take it from the room of "
                f"{self.room} units. Give what is left (left), 0 if nothing is."
            )
        name = f"Path {path + 1}. "
        if kind == "delay":
            table = "\n".join(
                f"- {corner}: {' + '.join(map(str, parts))}"
                for corner, parts in self.delays[path].items()
            )
            return (
                f"{name}The delays of its gates, in ps, in each corner:\n{table}\n"
                "Add up each corner. Give the corner with the largest sum (case) and that sum "
                "(delay)."
            )
        if kind == "aside":
            loads = " + ".join(map(str, self.loads[path]))
            return f"{name}Its gates drive these loads, in fF: {loads}. Give the sum (figure)."
        if kind == "gain":
            return (
                f"{name}Its limit is {self.limits[path]} ps and the wanted margin "
                f"{self.margins[path]} ps. Work out: the delay of step {number - 2}, minus the "
                "limit, plus the margin. Give the result (gain)."
            )
        table = "\n".join(f"- {corner}: {gain}" for corner, gain in self.gains[path].items())
        return (
            f"{name}One buffer wins back this many ps in each corner:\n{table}\n"
            f"Take the corner (case) of step {number - 3}. Divide the gain of step {number - 1} by "
            "what one buffer wins back there and round up to a whole number (count). One buffer "
            f"takes {self.sizes[path]} units of area. Give the area of them all (area)."
        )

    def right(self, number: int, before: dict[int, Finding]) -> Finding:
        """What the step should find given the findings ``before`` it, right or wrong."""

        kind, path = self.kind(number), (number - 1) // 4
        if kind == "delay":
            sums = {corner: sum(parts) for corner, parts in self.delays[path].items()}
            case = max(sums, key=lambda corner: sums[corner])
            return {"case": case, "delay": sums[case]}
        if kind == "aside":
            return {"figure": sum(self.loads[path])}
        if kind == "gain":
            delay = int(before[number - 2]["delay"])
            return {"gain": delay - self.limits[path] + self.margins[path]}
        if kind == "area":
            each = self.gains[path].get(str(before[number - 3]["case"]), 1)
            count = max(0, math.ceil(int(before[number - 1]["gain"]) / each))
            return {"count": count, "area": count * self.sizes[path]}
        if kind == "sum":
            return {"total": sum(int(before[4 * at]["area"]) for at in range(1, self.paths + 1))}
        total = int(before[self.steps - 1]["total"])
        return {"total": total, "left": max(0, self.room - total)}

    def carried_on(self, found: dict[int, Finding], after: int) -> Finding:
        """The plan when ``found`` stands up to turn ``after`` and every later step is right."""

        kept = {number: finding for number, finding in found.items() if number <= after}
        for number in range(after + 1, self.steps + 1):
            kept[number] = self.right(number, kept)
        return kept[self.steps]

    def origin(self, found: dict[int, Finding]) -> int | None:
        """The turn after which a faultless agent could no longer reach the right plan."""

        right = self.carried_on({}, 0)
        if found[self.steps] == right:
            return None
        sound = [after for after in range(self.steps) if self.carried_on(found, after) == right]
        return max(sound) + 1

    def slips(self, found: dict[int, Finding]) -> list[int]:
        """Every turn that got its own step wrong, whether or not it did harm."""

        return [number for number in found if found[number] != self.right(number, found)]


def make_long_tasks(count: int, seed: int, gates: int = 14, paths: int = 4) -> list[LongTask]:
    draw = random.Random(seed)
    made: list[LongTask] = []
    while len(made) < count:
        delays = tuple(
            {
                corner: tuple(draw.randrange(23, 98) for _ in range(gates))
                for corner in draw.sample(CORNERS, len(CORNERS))
            }
            for _ in range(paths)
        )
        sums = [sorted(sum(parts) for parts in path.values()) for path in delays]
        if any(path[-1] == path[-2] for path in sums):
            continue
        worst = [max(sum(parts) for parts in path.values()) for path in delays]
        made.append(
            LongTask(
                name=f"paths-{seed}{'' if paths == 4 else f'x{paths}'}-{len(made) + 1:02d}",
                delays=delays,
                loads=tuple(tuple(draw.randrange(11, 98) for _ in range(gates)) for _ in worst),
                limits=tuple(delay - draw.randrange(90, 260) for delay in worst),
                margins=tuple(draw.randrange(13, 48) for _ in worst),
                gains=tuple({corner: draw.randrange(7, 24) for corner in CORNERS} for _ in worst),
                sizes=tuple(draw.randrange(3, 13) for _ in worst),
                room=draw.randrange(225 * paths, 375 * paths),
            )
        )
    return made


def tasks_of(name: str, count: int) -> list[LongTask]:
    """``7`` are the tasks of seed 7 with four paths, ``7x8`` those with eight."""

    seed, _, paths = name.partition("x")
    return make_long_tasks(count, int(seed), paths=int(paths or 4))
