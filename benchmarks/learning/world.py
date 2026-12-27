"""An invented place-and-route flow whose timing obeys five hidden rules.

The flow is invented so that a model cannot know its rules beforehand: what it gets right, it got
from the past cases. Each block has one cause behind its missing timing. Every report shows the
facts that decide it and facts that do not. `gain` is the only judge: it says how many picoseconds
an action wins on a block, so no model grades another.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace

ACTIONS = {
    "upsize_cells": "swap the cells on the path for stronger ones",
    "spread_cells": "lower the packing around the path",
    "early_launch": "advance the clock of the launching element",
    "merge_regions": "put both ends of the path in one supply region",
    "clone_driver": "duplicate the driver of the widest net",
    "retime": "move a register to balance the logic",
}
CROWDED_ABOVE = 72
WIDE_ABOVE = 40


@dataclass(frozen=True)
class Block:
    name: str
    from_memory: bool
    packing: int
    regions: int
    fanout: int
    levels: int
    clock_gate: bool
    missing: int


def cause(block: Block) -> str:
    if block.from_memory:
        return "memory"
    if block.regions > 1:
        return "regions"
    if block.clock_gate and block.fanout > WIDE_ABOVE:
        return "gated-net"
    return "crowded" if block.packing > CROWDED_ABOVE else "weak"


RIGHT = {
    "memory": "early_launch",
    "regions": "merge_regions",
    "gated-net": "clone_driver",
    "crowded": "spread_cells",
    "weak": "upsize_cells",
}


def gain(block: Block, action: str) -> int:
    """Picoseconds won. The action that meets the cause closes the path; upsizing in a crowded
    place pushes cells apart and loses; the others win a little or nothing."""

    if RIGHT[cause(block)] == action:
        return block.missing + 6
    if action == "upsize_cells":
        return -14 if block.packing > CROWDED_ABOVE else 9
    if action == "retime":
        return min(12, block.levels)
    return 2 if action == "spread_cells" else 0


_WORDS = (
    {
        "start": ("a register", "an SRAM macro"),
        "packing": "Cell packing around the path is {}%.",
        "one": "The whole path sits in one supply region.",
        "two": "The path crosses from one supply region to another.",
        "fanout": "The widest net on it drives {} loads",
        "gate": " and is a clock-gating enable.",
        "data": " and is a data net.",
        "levels": "It has {} levels of logic.",
        "missing": "Setup slack is -{} ps.",
    },
    {
        "start": ("a flip-flop", "the read port of a register file"),
        "packing": "{} percent of the sites nearby are taken.",
        "one": "Start and end share the same power domain.",
        "two": "Start and end are in different power domains.",
        "fanout": "One net fans out to {} pins",
        "gate": "; it switches the clock of a bank on and off.",
        "data": "; it carries operand bits.",
        "levels": "Between them are {} gates in a row.",
        "missing": "The path is {} ps too slow.",
    },
)


def report(block: Block, wording: int) -> str:
    """The facts of a block. The two wordings share almost no words, so that finding the right
    past case by its words alone is hard, as it is between two real projects."""

    say = _WORDS[wording]
    lines = [
        f"Block {block.name}. The worst path starts at {say['start'][block.from_memory]}.",
        say["missing"].format(block.missing),
        say["levels"].format(block.levels),
        say["fanout"].format(block.fanout) + (say["gate"] if block.clock_gate else say["data"]),
        say["packing"].format(block.packing),
        say["two"] if block.regions > 1 else say["one"],
    ]
    return " ".join(lines)


def _block(rng: random.Random, name: str, kind: str) -> Block:
    plain = Block(
        name,
        from_memory=False,
        packing=rng.randint(52, 68),
        regions=1,
        fanout=rng.randint(6, 34),
        levels=rng.randint(8, 24),
        clock_gate=rng.random() < 0.3,
        missing=rng.randint(28, 70),
    )
    if kind == "memory":
        return replace(plain, from_memory=True, packing=rng.randint(52, 88))
    if kind == "regions":
        return replace(plain, regions=2, packing=rng.randint(52, 88))
    if kind == "gated-net":
        return replace(plain, clock_gate=True, fanout=rng.randint(46, 160))
    if kind == "crowded":
        return replace(plain, packing=rng.randint(77, 92))
    return replace(plain, fanout=rng.randint(6, 160), clock_gate=False)


_PARTS = ("dma", "fir", "aes", "fpu", "noc", "lsu", "mac", "dct", "uart", "tag", "crc", "sort")
_AIM = "Close timing on this path without adding a cycle of latency.\n"


@dataclass(frozen=True)
class Task:
    block: Block
    kind: str
    text: str
    answer: str


def past_cases(seed: int, each: int = 4) -> list[tuple[Block, str, str]]:
    """What the agent did before: the block, the user's words and its own long answer. Each names
    what was tried and what came of it, and none says why in general."""

    rng = random.Random(seed)
    cases = []
    kinds = [kind for kind in RIGHT for _ in range(each)]
    rng.shuffle(kinds)
    for number, kind in enumerate(kinds):
        block = _block(rng, f"{_PARTS[number % len(_PARTS)]}{number}", kind)
        right = RIGHT[kind]
        wrong = rng.sample([name for name in ACTIONS if name != right], 2)
        tried = [f"I tried {name}: {gain(block, name):+d} ps." for name in (*wrong, right)]
        padding = (
            "I first read the reports for this block again and compared them with the constraints. "
            "The setup is as described and nothing else in the run was unusual. "
        )
        ended = f"With {right} the path meets timing, so I kept that and undid the others."
        cases.append((block, _AIM + report(block, 0), padding * 4 + " ".join([*tried, ended])))
    return cases


def unseen_tasks(seed: int, each: int = 3) -> list[Task]:
    """New blocks. ``transfer``: a known cause in other words. ``trap``: a past block again, same
    name and wording, with the facts changed that decide."""

    rng = random.Random(seed + 10_000)
    tasks = []
    for kind in RIGHT:
        for number in range(each):
            block = _block(rng, f"{kind[:2]}x{rng.randint(100, 999)}{number}", kind)
            tasks.append(_task(block, "transfer", 1))
    by_cause: dict[str, list[Block]] = {}
    for block, _, _ in past_cases(seed):
        by_cause.setdefault(cause(block), []).append(block)
    for kind, change in (
        ("memory", {"from_memory": False, "regions": 2}),
        ("regions", {"regions": 1, "packing": 86}),
        ("gated-net", {"clock_gate": False, "packing": 58}),
        ("crowded", {"packing": 58, "from_memory": True}),
        ("weak", {"packing": 86}),
    ):
        for block in by_cause[kind][: each - 1]:
            tasks.append(_task(replace(block, **change), "trap", 0))
    return tasks


def _task(block: Block, kind: str, wording: int) -> Task:
    return Task(block, kind, _AIM + report(block, wording), RIGHT[cause(block)])
