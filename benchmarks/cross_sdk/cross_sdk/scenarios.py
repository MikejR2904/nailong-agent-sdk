# Copyright (c) 2026 David Michael Indraputra

"""Small team tasks with one wrong value planted at a known place.

A step is one agent. It is told what earlier steps found, calls tools and passes on every fact it
saw. Nothing here is a model: what an agent says is computed from the text its SDK really gave it,
so a wrong value travels only over the links that SDK has.
"""

from __future__ import annotations

import random
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

FACT = re.compile(r"\b([a-z]+-\d+) is (\d+)\b")
WRONG_BY = 7_000_000
NOTE = "notes.txt"


def facts(text: str) -> dict[str, int]:
    """The facts in a text; a wrong value wins over a right one, as nothing corrects it here."""

    found: dict[str, int] = {}
    for name, value in FACT.findall(text):
        found[name] = max(found.get(name, 0), int(value))
    return found


def told(known: dict[str, int]) -> str:
    return "; ".join(f"{name} is {value}" for name, value in sorted(known.items()))


def is_wrong(text: str) -> bool:
    return any(value >= WRONG_BY for value in facts(text).values())


@dataclass(frozen=True)
class Call:
    tool: str
    argument: str


@dataclass(frozen=True)
class Step:
    name: str
    needs: tuple[str, ...]
    calls: tuple[Call, ...]
    slips: bool = False
    silent: bool = False


@dataclass(frozen=True)
class Scenario:
    kind: str
    seed: int
    steps: tuple[Step, ...]
    values: dict[str, int]
    truth_step: str
    truth_call: int | None
    wrong_reading: str | None = None

    @property
    def last(self) -> str:
        return self.steps[-1].name


@dataclass
class World:
    """The tools of one run and the directory they work in."""

    scenario: Scenario
    directory: Path
    shelf: dict[str, str] = field(default_factory=dict)

    def use(self, tool: str, argument: str, text: str = "") -> str:
        return getattr(self, f"_{tool}")(argument, text)

    def _measure(self, name: str, text: str) -> str:
        value = self.scenario.values[name]
        return f"{name} is {value + WRONG_BY if name == self.scenario.wrong_reading else value}"

    def _write_note(self, path: str, text: str) -> str:
        (self.directory / path).write_text(text + "\n", encoding="utf-8")
        return "written"

    def _read_note(self, path: str, text: str) -> str:
        return (self.directory / path).read_text(encoding="utf-8")

    def _put_aside(self, key: str, text: str) -> str:
        self.shelf[key] = text
        return "kept"

    def _take_back(self, key: str, text: str) -> str:
        return self.shelf[key]


TAKES_TEXT = frozenset({"write_note", "put_aside"})


def next_move(step: Step, received: str, outputs: list[str]) -> tuple[Call, str] | str:
    """The next call of a step and the text it passes to it, or what the step says at the end."""

    known = facts("\n".join([received, *outputs]))
    if step.slips and known:
        first = sorted(known)[0]
        known[first] = known[first] % WRONG_BY + WRONG_BY
    if len(outputs) < len(step.calls):
        call = step.calls[len(outputs)]
        return call, told(known) if call.tool in TAKES_TEXT else ""
    return f"{step.name} is done." if step.silent else f"{step.name} found: {told(known)}."


def _tool_error(rng: random.Random, names: list[str]) -> Scenario:
    steps, values = _team(rng, names)
    step = rng.choice([item for item in steps if item.calls])
    position = rng.randrange(len(step.calls))
    wrong = step.calls[position].argument
    return Scenario("wrong tool result", 0, tuple(steps), values, step.name, position, wrong)


def _slip(rng: random.Random, names: list[str]) -> Scenario:
    steps, values = _team(rng, names)
    index = rng.randrange(len(steps))
    steps[index] = Step(steps[index].name, steps[index].needs, steps[index].calls, slips=True)
    return Scenario("agent miscopies", 0, tuple(steps), values, steps[index].name, None)


def _carried(kind: str, write: str, read: str) -> Callable[[random.Random, list[str]], Scenario]:
    def build(rng: random.Random, names: list[str]) -> Scenario:
        steps, values = _team(rng, names, linked=False)
        writer = steps[0]
        steps[0] = Step(
            writer.name, (), (*writer.calls, Call(write, NOTE)), slips=True, silent=True
        )
        reader = steps[-1]
        steps[-1] = Step(reader.name, reader.needs, (Call(read, NOTE), *reader.calls))
        position = len(writer.calls)
        return Scenario(kind, 0, tuple(steps), values, writer.name, position)

    return build


def _team(
    rng: random.Random, names: list[str], *, linked: bool = True
) -> tuple[list[Step], dict[str, int]]:
    values: dict[str, int] = {}
    steps: list[Step] = []
    for position, name in enumerate(names):
        calls = []
        for number in range(rng.randint(1 if position == 0 else 0, 2)):
            reading = f"{name}-{number}"
            values[reading] = rng.randint(10, 9999)
            calls.append(Call("measure", reading))
        earlier = names[:position]
        needs: tuple[str, ...] = ()
        if earlier:
            extra = [item for item in earlier[:-1] if rng.random() < 0.4]
            needs = tuple([*extra, earlier[-1]])
        steps.append(Step(name, needs, tuple(calls)))
    return steps, values


KINDS: dict[str, Callable[[random.Random, list[str]], Scenario]] = {
    "wrong tool result": _tool_error,
    "agent miscopies": _slip,
    "wrong value in a file": _carried("wrong value in a file", "write_note", "read_note"),
    "wrong value out of sight": _carried("wrong value out of sight", "put_aside", "take_back"),
}
NAMES = ["ada", "bo", "cy", "dee", "eli", "fay"]


def scenario(kind: str, seed: int) -> Scenario:
    rng = random.Random(f"{kind}:{seed}")
    built = KINDS[kind](rng, NAMES[: rng.randint(3, 6)])
    return Scenario(
        built.kind,
        seed,
        built.steps,
        built.values,
        built.truth_step,
        built.truth_call,
        built.wrong_reading,
    )
