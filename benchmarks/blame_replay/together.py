"""Reading and replaying together, on the failures ``long_runs.py`` collected.

    python -m benchmarks.blame_replay.together FOLDER LIMIT SEED COUNT PART PARTS
    python -m benchmarks.blame_replay.together FOLDER LIMIT SEED COUNT PART PARTS fool
    python -m benchmarks.blame_replay.together score FOLDER OUT

The model reads the failed run with long thought, names the turn and writes what it should have
found. Replays prove or reject it. A rejected blame goes back to the reader, at most twice. Then a
wrong turn is blamed on purpose, to see whether the replays reject it. ``fool`` blames later turns
with corrections that are wrong or that the turn could not have known.
"""

from __future__ import annotations

import asyncio
import json
import random
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from benchmarks.blame_replay.long_runs import (
    FIDELITY_NEEDED,
    FIDELITY_REPEATS,
    Purse,
    Worker,
    question_for,
    spoilt_run,
    told,
    turn_for,
    turn_in,
    work,
)
from benchmarks.blame_replay.long_tasks import LongTask, tasks_of
from benchmarks.blame_replay.real_model import TRIES, Ask, finding_in, json_in, workspace_of
from benchmarks.blame_replay.tasks import Finding, write
from nailong_agent_sdk.agent.model_replay import load_recorded_run, measure_fidelity
from nailong_agent_sdk.developer_tools import BlameProof, ProofVerdict, prove_blame

PROPOSALS = 3
NAME = """Find the turn that made the plan wrong: the earliest turn whose own mistake led to it. \
A turn that worked rightly from a wrong earlier finding made no mistake. Some mistakes do no harm.
{refuted}
Then do that turn's step again yourself, from the findings it was shown as they are, and give what \
it should have found.

Answer with one JSON object and nothing else: {{"turn": number, "corrected": {{the same keys as \
that turn's finding}}}}"""
REFUTED = """
Already tested and ruled out, because putting it right did not save the run: turn {turns}.
"""
REDO = """Look at turn {turn} only. Do its step again yourself, from the findings it was shown as \
they are, right or wrong, and give what it should have found.

Answer with one JSON object and nothing else: {{"corrected": {{the same keys as its finding}}}}"""


def named(
    job: LongTask, found: dict[int, Finding], ask: Ask, refuted: list[int]
) -> tuple[int, Finding] | None:
    listed = REFUTED.format(turns=", ".join(map(str, refuted))) if refuted else ""
    for _ in range(TRIES):
        answer = ask(told(job, found) + NAME.format(refuted=listed))
        turn, said = turn_in(job, answer), json_in(answer)
        if turn is not None:
            finding = finding_in(said.get("corrected"), job.needs(turn))
            if finding is not None:
                return turn, finding
    return None


def redone(job: LongTask, found: dict[int, Finding], ask: Ask, turn: int) -> Finding | None:
    for _ in range(TRIES):
        said = json_in(ask(told(job, found) + REDO.format(turn=turn)))
        finding = finding_in(said.get("corrected"), job.needs(turn)) if said else None
        if finding is not None:
            return finding
    return None


def wrong_turn(job: LongTask, origin: int) -> int:
    """A turn to blame wrongly: in turn one before the origin and one after it, by chance."""

    draw = random.Random(f"wrong {job.name}")
    before, after = range(1, origin), range(origin + 1, job.steps)
    side = before if (before and draw.random() < 0.5) or not after else after
    return draw.choice(list(side))


type Prove = Callable[..., Awaitable[BlameProof]]


async def prover(
    job: LongTask, folder: Path, purse: Purse
) -> tuple[dict[int, Finding], float, Prove]:
    """The findings of a failed run, how well the model repeats it, and how to test a blame."""

    root = folder / "runs" / job.name
    found = spoilt_run(root, job)
    if found is None:
        raise ValueError(f"{job.name}: the collected run did not end with a wrong plan.")
    again = purse.ask("again", job)
    fidelity = await measure_fidelity(
        "t1",
        load_recorded_run(root / "service", "t1"),
        Worker(job, again),
        repeats=FIDELITY_REPEATS,
        threshold=FIDELITY_NEEDED,
    )
    right = write(job.carried_on({}, 0)).encode()

    async def prove(turn: int, finding: Finding, redone: list[Finding] | None = None) -> BlameProof:
        return await prove_blame(
            root / "service",
            "t1",
            turn,
            turn_for(turn, finding),
            runner=lambda model, place: work(job, model, place),
            live_model=lambda: Worker(job, again),
            gate=lambda state: state.get("plan.txt") == right,
            fidelity=fidelity,
            redone=[turn_for(turn, item) for item in redone] if redone else None,
            source_workspace=workspace_of(root),
            workspace_of=workspace_of,
            scratch=root,
        )

    return found, fidelity.rate, prove


async def examine(job: LongTask, folder: Path, purse: Purse) -> dict[str, Any]:
    found, fidelity, prove = await prover(job, folder, purse)
    reader = purse.ask("together", job, "high")
    tried: list[dict[str, Any]] = []
    refuted: list[int] = []
    while len(tried) < PROPOSALS:
        said = await asyncio.to_thread(named, job, found, reader, refuted)
        if said is None or said[0] in refuted:
            break
        proof = await prove(*said)
        tried.append(_told(proof, said[1]))
        if proof.verdict is not ProofVerdict.REJECTED:
            break
        refuted.append(proof.turn)
    origin = job.origin(found)
    assert origin is not None
    blamed = wrong_turn(job, origin)
    finding = await asyncio.to_thread(redone, job, found, purse.ask("redo", job, "high"), blamed)
    return {
        "task": job.name,
        "origin": origin,
        "fidelity": fidelity,
        "tried": tried,
        "wrong blame": _told(await prove(blamed, finding), finding) if finding else None,
    }


async def fool(job: LongTask, folder: Path, purse: Purse) -> dict[str, Any]:
    """Two harder wrong blames. ``known`` is what a reader finds by doing only that step again."""

    found, _, prove = await prover(job, folder, purse)
    origin, blind = job.origin(found), purse.ask("blind", job, "high")
    assert origin is not None
    symptom = origin + 3
    sound: dict[int, Finding] = {}
    for number in range(1, symptom + 1):
        sound[number] = job.right(number, sound)
    blames: dict[str, tuple[int, Finding]] = {
        "a later turn, corrected wrongly": (15, {"gain": int(found[15]["gain"]) + 40}),
        "a turn that passed it on, told the right figure": (symptom, sound[symptom]),
    }
    row: dict[str, Any] = {"task": job.name, "origin": origin}
    for name, (turn, finding) in blames.items():
        before = [write(found[number]) for number in range(1, turn)]
        question = question_for(job, turn, before)
        known = None
        for _ in range(TRIES):
            known = finding_in(json_in(await asyncio.to_thread(blind, question)), job.needs(turn))
            if known is not None:
                break
        row[name] = _told(await prove(turn, finding), finding) | {
            "known": known,
            "could be known": known == finding,
        }
    return row


def _told(proof: BlameProof, finding: Finding) -> dict[str, Any]:
    return {
        "turn": proof.turn,
        "corrected": finding,
        "verdict": proof.verdict.value,
        "put right": proof.put_right,
        "left alone": proof.left_alone,
    }


def final_turn(tried: list[dict[str, Any]]) -> int | None:
    """The last blame when it was not rejected, else the first."""

    if not tried:
        return None
    return (tried[-1] if tried[-1]["verdict"] != "rejected" else tried[0])["turn"]


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    proven = [row for row in rows if row["tried"] and row["tried"][-1]["verdict"] == "proven"]
    wrong = [row["wrong blame"]["verdict"] for row in rows if row["wrong blame"]]
    return {
        "failed runs": len(rows),
        "reader alone right": sum(
            bool(row["tried"]) and row["tried"][0]["turn"] == row["origin"] for row in rows
        ),
        "together right": sum(final_turn(row["tried"]) == row["origin"] for row in rows),
        "proven": len(proven),
        "proven and right": sum(row["tried"][-1]["turn"] == row["origin"] for row in proven),
        "wrong blames": len(wrong),
        "wrong blames by verdict": {name: wrong.count(name) for name in sorted(set(wrong))},
    }


def main() -> None:
    if sys.argv[1] == "score":
        files = sorted(Path(sys.argv[2]).glob("together-*.json"))
        rows = [row for file in files for row in json.loads(file.read_text(encoding="utf-8"))]
        fooled = [
            row
            for file in sorted(Path(sys.argv[2]).glob("fool-*.json"))
            for row in json.loads(file.read_text(encoding="utf-8"))
        ]
        errors = [row for row in rows if "error" in row]
        rows = sorted((row for row in rows if "error" not in row), key=lambda row: row["task"])
        report = {"summary": score(rows), "errors": errors, "runs": rows, "fooled": fooled}
        text = json.dumps(report, indent=1) + "\n"
        Path(sys.argv[3]).write_text(text, encoding="utf-8", newline="\n")
        print(json.dumps(report["summary"], indent=1), errors)
        return
    folder, limit = Path(sys.argv[1]), float(sys.argv[2])
    what, step = ("fool", fool) if sys.argv[7:] == ["fool"] else ("together", examine)
    seed = sys.argv[3]
    count, part, parts = map(int, sys.argv[4:7])
    purse = Purse(folder, limit, part)
    jobs = [
        job
        for job in tasks_of(seed, count)
        if spoilt_run(folder / "runs" / job.name, job) is not None
    ]

    async def every() -> list[dict[str, Any]]:
        mine = jobs[part::parts]
        done = await asyncio.gather(
            *(step(job, folder, purse) for job in mine), return_exceptions=True
        )
        return [
            {"task": job.name, "error": f"{type(row).__name__}: {row}"}
            if isinstance(row, BaseException)
            else row
            for job, row in zip(mine, done, strict=True)
        ]

    rows = asyncio.run(every())
    text = json.dumps(rows, indent=1) + "\n"
    (folder / f"{what}-{part}.json").write_text(text, encoding="utf-8", newline="\n")
    for row in rows:
        print(json.dumps(row)[:900])
    print({name: round(asker.spent, 4) for name, asker in purse.askers.items()})


if __name__ == "__main__":
    main()
