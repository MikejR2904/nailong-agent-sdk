"""Failure attribution on a design task: an agent settles the parameters of a small matrix unit.

    python -m benchmarks.blame_replay.tensor_v OUT RUNS [KIND ...]

Nothing here calls a real model. The design is Tensor-V: an 8 x 8 array fed by a DMA engine through
tiles that a scoreboard guards. The run ends with a plan, and a small model of the unit then
executes it: it multiplies two matrices with the hazards the plan names, reads the result back
through a data cache, and counts the cycles. The plan fails when the product is wrong, when the
processor reads stale data, or when the cycles are more than SLACK away from those promised. So a
failure shows only at the end, as in a real flow, and says nothing about the turn that caused it.

The planted mistakes are ones a reader of the proposal could make. The mistakes to be put right are
found by trying every set of them on the plan itself, without any replay. RUNS runs of each kind go
on with an agent that slips by itself with the chance SLIPS, and one with an agent that never does.
KIND is the number of a kind, from 0; without one, all are run.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import random
import sys
import tempfile
from collections.abc import Mapping
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

from benchmarks.blame_replay.long_runs import turn_for, work
from benchmarks.blame_replay.real_model import TURN, shown_to, workspace_of
from benchmarks.blame_replay.tasks import Finding, read, write
from nailong_agent_sdk.agent.model import ModelContext
from nailong_agent_sdk.agent.model_replay import load_recorded_run, measure_fidelity
from nailong_agent_sdk.developer_tools import NamedFault, do_again, settle_faults
from nailong_agent_sdk.foundations.contracts import AgentTurn

SIDE, ROWS, COLUMNS, DEPTH, NAMES = 8, 2, 4, 8, 12
BEATS, BUDGET, SLACK, SLIPS, WORKERS = 8, 700, 0.1, 0.02, 10
ALL_HAZARDS = "RAW+WAR+WAW"
PEAK, HAZARDS, CACHE, SAMPLES, COMPUTE = 1, 4, 5, 6, 7
WRONG: dict[int, Finding] = {
    PEAK: {"macs": 128},
    HAZARDS: {"hazards": "RAW"},
    CACHE: {"after_store": "nothing"},
    SAMPLES: {"samples": 100},
}
KINDS: dict[str, tuple[int, ...]] = {
    "one mistake": (HAZARDS,),
    "one mistake and a harmless one": (CACHE, SAMPLES),
    "one mistake passed on": (PEAK,),
    "two mistakes": (HAZARDS, CACHE),
    "three mistakes": (PEAK, HAZARDS, CACHE),
}
NEEDED = {
    1: ("macs",),
    2: ("inputs", "sums"),
    3: ("beats",),
    4: ("hazards",),
    5: ("after_store",),
    6: ("samples",),
    7: ("compute",),
    8: ("loads", "stores"),
    9: ("cycles",),
    10: ("hazards", "after_store", "cycles", "left"),
}
STEPS = {
    1: "The array has 8 x 8 cells and each does one multiply-accumulate a cycle. Give the most "
    "multiply-accumulates in a cycle (macs).",
    2: "A buffer has 6144 bytes for input tiles of 64 bytes and 2048 for sum tiles of 256 bytes. "
    "Give how many of each it holds (inputs, sums).",
    3: "The bus moves 64 bits a cycle. Give the cycles for a tile of 64 bytes (beats).",
    4: "Tile names are used again while the DMA engine and the array run side by side. Give the "
    "hazards the scoreboard must stop for, joined by + (hazards).",
    5: "The DMA engine writes results to memory past the data cache of the processor. Give what "
    "software must do before it reads them: invalidate or nothing (after_store).",
    6: "The 99th percentile of the run time is wanted, with ten runs above it. Give the number of "
    "runs (samples).",
    7: "The product takes 32768 multiply-accumulates. Divide by the finding of step 1 (compute).",
    8: "48 input tiles are loaded and 8 result tiles of 64 bytes stored. Multiply each by the "
    "finding of step 3 (loads, stores).",
    9: "Take the larger of the compute cycles of step 7 and the loads of step 8. Add the time to "
    "load two tiles (step 3) and the stores of step 8 (cycles).",
    10: f"Repeat the findings of steps 4, 5 and 9 and take the cycles from {BUDGET} (left).",
}


class TensorV:
    name, steps = "tensor-v", 10
    goal = "Settle the parameters of a small matrix unit and promise its cycles for one product."

    def needs(self, number: int) -> tuple[str, ...]:
        return NEEDED[number]

    def step(self, number: int) -> str:
        return STEPS[number]

    def right(self, number: int, before: Mapping[int, Finding]) -> Finding:
        def of(step: int, key: str) -> int:
            return int(before[step][key])

        fixed: dict[int, Finding] = {
            1: {"macs": SIDE * SIDE},
            2: {"inputs": 96, "sums": 8},
            3: {"beats": BEATS},
            4: {"hazards": ALL_HAZARDS},
            5: {"after_store": "invalidate"},
            6: {"samples": 1000},
        }
        if number in fixed:
            return fixed[number]
        if number == COMPUTE:
            return {"compute": 32768 // max(1, of(1, "macs"))}
        if number == 8:
            return {"loads": 48 * of(3, "beats"), "stores": 8 * of(3, "beats")}
        if number == 9:
            longest = max(of(7, "compute"), of(8, "loads"))
            return {"cycles": longest + 2 * of(3, "beats") + of(8, "stores")}
        cycles = of(9, "cycles")
        return {**before[4], **before[5], "cycles": cycles, "left": BUDGET - cycles}

    def ended(self, found: Mapping[int, Finding]) -> Finding:
        """The plan when ``found`` stands and every other step is done rightly."""

        state: dict[int, Finding] = {}
        for number in range(1, self.steps + 1):
            state[number] = found.get(number) or self.right(number, state)
        return state[self.steps]


def execute(hazards: str, invalidate: bool) -> tuple[bool, int]:
    """Multiply two matrices on the unit. Returns whether the processor reads the right product,
    and the cycles. A tile is one number here, since only when it arrives matters."""

    draw = random.Random(3)
    left = [[draw.randrange(1, 99) for _ in range(ROWS)] for _ in range(DEPTH)]
    top = [[draw.randrange(1, 99) for _ in range(COLUMNS)] for _ in range(DEPTH)]
    held: dict[int, list[tuple[int, int]]] = {name: [] for name in range(NAMES)}
    used = dict.fromkeys(range(NAMES), 0)
    products: list[tuple[int, int, int, int, int]] = []
    bus = array = 0
    for depth in range(DEPTH):
        first = depth * (ROWS + COLUMNS) % NAMES
        for name, value in enumerate(left[depth] + top[depth], first):
            bus = max(bus, used[name] if "WAR" in hazards else 0) + BEATS
            held[name].append((bus, value))
        for column, row in itertools.product(range(COLUMNS), range(ROWS)):
            names = first + row, first + ROWS + column
            ready = max(held[name][-1][0] for name in names) if "RAW" in hazards else 0
            start = max(array, ready)
            array = start + SIDE
            used.update(dict.fromkeys(names, array))
            products.append((row, column, *names, start))

    def shown(name: int, at: int) -> int:
        return next((value for done, value in reversed(held[name]) if done <= at), 0)

    sums = {(row, column): 0 for row in range(ROWS) for column in range(COLUMNS)}
    for row, column, one, other, start in products:
        sums[row, column] += shown(one, start) * shown(other, start)
    right = {
        (row, column): sum(left[depth][row] * top[depth][column] for depth in range(DEPTH))
        for row, column in sums
    }
    stored = max(bus, array - (len(sums) - 1) * SIDE)
    for at in range(len(sums)):
        stored = max(stored, array - (len(sums) - 1 - at) * SIDE) + BEATS
    seen = sums if invalidate else dict.fromkeys(sums, 0)
    return seen == right, stored


def works(plan: Finding) -> bool:
    right, cycles = execute(str(plan["hazards"]), plan["after_store"] == "invalidate")
    return right and abs(int(plan["cycles"]) - cycles) <= SLACK * cycles


def gate(state: Mapping[str, bytes]) -> bool:
    return "plan.txt" in state and works(read(state["plan.txt"].decode()))


class Designer:
    """Does each step rightly from the findings it is shown, except those in ``wrong`` and, with
    the chance ``slips``, any other that has a wrong answer."""

    def __init__(self, job: TensorV, wrong: tuple[int, ...] = (), slips: float = 0.0) -> None:
        self.job, self.wrong, self.slips = job, wrong, slips
        self.draw = random.Random()

    async def next_turn(self, context: ModelContext) -> AgentTurn:
        number = context.iteration
        if number > self.job.steps:
            return TURN.validate_python({"type": "final", "output": {"status": "complete"}})
        before = {at: read(text) for at, text in enumerate(shown_to(context), 1)}
        spoilt = number in self.wrong or (number in WRONG and self.draw.random() < self.slips)
        return turn_for(number, WRONG[number] if spoilt else self.job.right(number, before))


def needed(job: TensorV, planted: tuple[int, ...]) -> list[list[int]]:
    """The smallest sets of planted mistakes after whose repair the plan works."""

    for size in range(1, len(planted) + 1):
        found = [
            list(fixed)
            for fixed in itertools.combinations(planted, size)
            if works(job.ended({turn: WRONG[turn] for turn in planted if turn not in fixed}))
        ]
        if found:
            return found
    return []


def named(job: TensorV, kind: str) -> list[NamedFault]:
    """What a reader who sees every planted mistake would name; one that was passed on is named
    twice, the second time as a mistake of its own."""

    planted = KINDS[kind]
    faults = [
        NamedFault(
            turn=turn,
            what=f"Step {turn} gave {write(WRONG[turn])}",
            corrected={"text": write(job.right(turn, {}))},
        )
        for turn in planted
    ]
    if kind == "one mistake passed on":
        text = write(job.right(COMPUTE, {PEAK: job.right(PEAK, {})}))
        what = f"Step {COMPUTE} promised too few cycles"
        faults.append(NamedFault(turn=COMPUTE, what=what, corrected={"text": text}))
    return faults


async def examine(kind: str, slips: float, seed: int, paired: bool = False) -> dict[str, Any]:
    job: Any = TensorV()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        await work(job, Designer(job, KINDS[kind]), root)
        if gate({"plan.txt": (workspace_of(root) / "plan.txt").read_bytes()}):
            raise ValueError(f'The plan of "{kind}" works, so there is no failure to explain.')
        recorded = load_recorded_run(root / "service", "t1")
        faults = named(job, kind)
        live = partial(Designer, job, (), slips)
        finding = await settle_faults(
            root / "service",
            "t1",
            faults,
            runner=lambda model, place: work(job, model, place),
            live_model=live,
            gate=gate,
            fidelity=None
            if paired
            else await measure_fidelity("t1", recorded, live(), repeats=2, threshold=0.5),
            paired=paired,
            redone={
                fault.turn: await do_again(root / "service", "t1", fault.turn, Designer(job))
                for fault in faults
            },
            careful=partial(Designer, job),
            source_workspace=workspace_of(root),
            workspace_of=workspace_of,
            scratch=root,
        )
    return {
        "kind": kind,
        "slips": slips,
        "run": seed,
        "paired": paired,
        "needed": needed(job, KINDS[kind]),
        "decided by": finding.decided_by,
        "alone": {
            str(fault.turn): fault.proof.verdict.value if fault.proof else "not tested"
            for fault in finding.faults
        },
        "roles": {str(fault.turn): fault.role.value for fault in finding.faults},
        "summary": finding.summary,
    }


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    told: dict[str, Any] = {}
    for slips, kind in itertools.product(sorted({row["slips"] for row in rows}), KINDS):
        mine = [row for row in rows if row["kind"] == kind and row["slips"] == slips]
        told[f"{kind}, slips {slips:g}"] = {
            "runs": len(mine),
            "exactly the needed turns": sum(r["decided by"] in r["needed"] for r in mine),
            "nothing proven": sum(not r["decided by"] for r in mine),
            "one repair was enough": sum("proven" in r["alone"].values() for r in mine),
        }
    return told


def run(job: tuple[str, float, int]) -> dict[str, Any]:
    return asyncio.run(examine(*job))


def main() -> None:
    kinds = [list(KINDS)[int(at)] for at in sys.argv[3:]] or list(KINDS)
    jobs = [(kind, SLIPS, seed) for kind in kinds for seed in range(1, int(sys.argv[2]) + 1)]
    jobs += [(kind, 0.0, 0) for kind in kinds]
    with ProcessPoolExecutor(WORKERS) as pool:
        rows = list(pool.map(run, jobs))
    report = {"summary": score(rows), "runs": rows}
    text = json.dumps(report, indent=1) + "\n"
    Path(sys.argv[1]).write_text(text, encoding="utf-8", newline="\n")
    print(json.dumps(report["summary"], indent=1))


if __name__ == "__main__":
    main()
