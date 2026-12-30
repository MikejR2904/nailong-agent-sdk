"""Failures with two planted faults: which of them decided the outcome?

    python -m benchmarks.blame_replay.two_faults OUT [COUNT]

Nothing here calls a real model. A stand-in does the sizing tasks of ``long_tasks`` and two of its
findings are spoilt, so a program knows which faults the run needed put right. Four kinds of run:

- ``both``: two mistakes, each enough to spoil the plan;
- ``one harmless``: a mistake that spoils it and a slip that nothing uses;
- ``one repeated``: one mistake, and the turn that passed it on, named as a repetition;
- ``repeated, read wrongly``: the same, but named as two mistakes of their own.

The reader is scripted too, so this tests what is done with a reader's answer and not how well a
model reads. The stand-in that goes on in the replays is either faultless or gets each step wrong
with a chance of SLIPS. ``one at a time`` is the test as it was before: each named turn is put right
with every later turn done again, and the first that saves the run is blamed.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

from benchmarks.blame_replay.long_runs import Worker, faultless, turn_for, work
from benchmarks.blame_replay.long_tasks import LongTask, make_long_tasks
from benchmarks.blame_replay.real_model import Ask, findings_of, workspace_of
from benchmarks.blame_replay.tasks import Finding, write
from nailong_agent_sdk.agent.model_replay import load_recorded_run, measure_fidelity
from nailong_agent_sdk.developer_tools import (
    NamedFault,
    ProofVerdict,
    do_again,
    prove_blame,
    settle_faults,
)

SEED, SLIPS, WORKERS, PATHS = 41, 0.03, 10, 2
GAIN, ASIDE, AREA, OTHER_GAIN = 3, 6, 4, 7
KINDS: dict[str, tuple[int, ...]] = {
    "both": (GAIN, OTHER_GAIN),
    "one harmless": (GAIN, ASIDE),
    "one repeated": (GAIN,),
    "repeated, read wrongly": (GAIN,),
}


def spoilt(job: LongTask, turns: tuple[int, ...]) -> Ask:
    """A model that gets these steps wrong and every other one right."""

    sound = faultless(job)

    def ask(question: str) -> str:
        finding: Finding = json.loads(sound(question))
        if any(f"\nSTEP {turn}\n" in question for turn in turns):
            finding = {name: int(value) + 90 for name, value in finding.items()}
        return json.dumps(finding)

    return ask


def needed(job: LongTask, found: dict[int, Finding]) -> list[int]:
    """The mistakes that each spoil the plan when it is the only one not put right."""

    right, slips = job.carried_on({}, 0), job.slips(found)

    def plan(kept: int) -> Finding:
        state: dict[int, Finding] = {}
        for number in range(1, job.steps + 1):
            state[number] = found[number] if number == kept else job.right(number, state)
        return state[job.steps]

    return [turn for turn in slips if plan(turn) != right]


def named(job: LongTask, kind: str, found: dict[int, Finding]) -> list[NamedFault]:
    turns = [GAIN, AREA] if kind.startswith(("one repeated", "repeated")) else list(KINDS[kind])
    return [
        NamedFault(
            turn=turn,
            what=f"The finding of step {turn} is wrong",
            repeats=GAIN if kind == "one repeated" and turn == AREA else None,
            corrected={"text": write(job.right(turn, found if turn != AREA else {**found, **fix}))},
        )
        for fix in [{GAIN: job.right(GAIN, found)}]
        for turn in turns
    ]


async def examine(job: LongTask, kind: str, slips: float) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        await work(job, Worker(job, spoilt(job, KINDS[kind])), root)
        found = findings_of(root)
        right = write(job.carried_on({}, 0)).encode()
        live: Callable[[], Worker] = partial(Worker, job, faultless(job, slips))
        sound: Callable[[], Worker] = partial(Worker, job, faultless(job))
        recorded = load_recorded_run(root / "service", "t1")
        common: dict[str, Any] = {
            "runner": lambda model, place: work(job, model, place),
            "live_model": live,
            "gate": lambda state: state.get("plan.txt") == right,
            "fidelity": await measure_fidelity("t1", recorded, live(), repeats=1, threshold=0.5),
            "source_workspace": workspace_of(root),
            "workspace_of": workspace_of,
            "scratch": root,
        }
        faults = named(job, kind, found)
        redone = {
            fault.turn: await do_again(root / "service", "t1", fault.turn, sound())
            for fault in faults
        }
        finding = await settle_faults(
            root / "service", "t1", faults, redone=redone, careful=sound, **common
        )
        blamed: list[int] = []
        for fault in faults:
            answer = turn_for(fault.turn, _finding(job, fault, found))
            proof = await prove_blame(root / "service", "t1", fault.turn, answer, **common)
            if proof.verdict is ProofVerdict.PROVEN:
                blamed = [fault.turn]
                break
    return {
        "task": job.name,
        "kind": kind,
        "slips": slips,
        "needed": needed(job, found),
        "decided by": finding.decided_by,
        "roles": {str(fault.turn): fault.role.value for fault in finding.faults},
        "one at a time": blamed,
        "summary": finding.summary,
    }


def _finding(job: LongTask, fault: NamedFault, found: dict[int, Finding]) -> Finding:
    assert isinstance(fault.corrected, dict)
    pairs = dict(part.split("=") for part in str(fault.corrected["text"]).split(", "))
    return {
        name: int(pairs[name]) if isinstance(found[fault.turn][name], int) else pairs[name]
        for name in job.needs(fault.turn)
    }


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    told: dict[str, Any] = {}
    for slips in sorted({row["slips"] for row in rows}):
        for kind in KINDS:
            mine = [row for row in rows if row["kind"] == kind and row["slips"] == slips]
            told[f"{kind}, slips {slips:g}"] = {
                "runs": len(mine),
                "exactly the needed turns": sum(r["decided by"] == r["needed"] for r in mine),
                "nothing proven": sum(not r["decided by"] for r in mine),
                "one at a time, exactly": sum(r["one at a time"] == r["needed"] for r in mine),
            }
    return told


def run(job: tuple[LongTask, str, float]) -> dict[str, Any]:
    return asyncio.run(examine(*job))


def main() -> None:
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    jobs = [
        (job, kind, slips)
        for slips in (0.0, SLIPS)
        for kind in KINDS
        for job in make_long_tasks(count, SEED, paths=PATHS)
    ]
    with ProcessPoolExecutor(WORKERS) as pool:
        rows = list(pool.map(run, jobs))
    report = {"summary": score(rows), "runs": rows}
    text = json.dumps(report, indent=1) + "\n"
    Path(sys.argv[1]).write_text(text, encoding="utf-8", newline="\n")
    print(json.dumps(report["summary"], indent=1))


if __name__ == "__main__":
    main()
