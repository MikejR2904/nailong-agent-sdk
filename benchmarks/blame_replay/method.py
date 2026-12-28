"""The whole method on fresh failures: read, redo, replay, and ask again when a blame falls.

    python -m benchmarks.blame_replay.method FOLDER LIMIT SEED COUNT PART PARTS
    python -m benchmarks.blame_replay.method score FOLDER OUT

1. The reader names a turn and what it should have found.
2. The turn's step is done again three times from only what the turn was shown. When two agree on
   something new, that is the correction to test. Otherwise the model is asked three times which of
   the two findings, the turn's or the reader's, follows from what the turn was shown. The blame
   falls when that is the turn's own.
3. Replays prove or reject it. A blame that falls goes back to the reader, at most three times.

The first answer of the reader is also the answer of the reader alone. FOLDER holds the runs that
``long_runs.py collect`` made; the published ways of reading are asked about the same runs.
"""

from __future__ import annotations

import asyncio
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from benchmarks.blame_replay.long_runs import (
    Purse,
    question_for,
    reading_often,
    spoilt_run,
    turn_by_turn,
)
from benchmarks.blame_replay.long_tasks import LongTask, tasks_of
from benchmarks.blame_replay.real_model import Ask, finding_in, json_in
from benchmarks.blame_replay.tasks import Finding, write
from benchmarks.blame_replay.together import Prove, final_turn, named, prover

PROPOSALS, REDOS = 4, 3
WHICH = """Two people did this step from exactly these findings and disagree.
A: {first}
B: {second}

Do the step yourself, using the findings as they are, right or wrong. Which answer is right?

Answer with one JSON object and nothing else: {{"right": "A" or "B" or "neither"}}"""
READERS = {
    "reading three times": reading_often,
    "turn by turn": turn_by_turn,
}


def redone(job: LongTask, found: dict[int, Finding], turn: int, ask: Ask) -> list[Finding]:
    question = question_for(job, turn, [write(found[number]) for number in range(1, turn)])
    with ThreadPoolExecutor(REDOS) as pool:
        answers = list(pool.map(ask, [question] * REDOS))
    drawn = [finding_in(json_in(answer), job.needs(turn)) for answer in answers]
    return [finding for finding in drawn if finding is not None]


def judged(job: LongTask, found: dict[int, Finding], turn: int, said: Finding, ask: Ask) -> int:
    """In how many of three tries the reader's finding was preferred, its place changing."""

    shown = question_for(job, turn, [write(found[number]) for number in range(1, turn)])
    shown = shown.split("Use the findings above")[0]
    questions = []
    for at in range(REDOS):
        pair = [found[turn], said] if at % 2 == 0 else [said, found[turn]]
        questions.append(
            shown + WHICH.format(first=json.dumps(pair[0]), second=json.dumps(pair[1]))
        )
    with ThreadPoolExecutor(REDOS) as pool:
        answers = [json_in(answer) for answer in pool.map(ask, questions)]
    picked = [answer.get("right") if isinstance(answer, dict) else None for answer in answers]
    return sum(pick == ("B" if at % 2 == 0 else "A") for at, pick in enumerate(picked))


async def settle(
    job: LongTask, found: dict[int, Finding], reader: Ask, blind: Ask, prove: Prove
) -> list[dict[str, Any]]:
    """Every blame in turn, with what became of it."""

    tried: list[dict[str, Any]] = []
    fallen: list[int] = []
    while len(tried) < PROPOSALS:
        blame = await asyncio.to_thread(named, job, found, reader, fallen)
        if blame is None or blame[0] in fallen:
            break
        turn, said = blame
        again = await asyncio.to_thread(redone, job, found, turn, blind)
        row: dict[str, Any] = {"turn": turn, "said": said, "redone": again}
        agreed = [item for item in again if again.count(item) >= 2 and item != found[turn]]
        finding = agreed[0] if agreed else said
        if not agreed:
            votes = 0
            if said != found[turn]:
                votes = await asyncio.to_thread(judged, job, found, turn, said, blind)
            row["votes for the reader"] = votes
            if votes < 2:
                tried.append(row | {"verdict": "rejected", "by": "redoing"})
                fallen.append(turn)
                continue
        proof = await prove(turn, finding)
        tried.append(
            row
            | {
                "verdict": proof.verdict.value,
                "by": "replaying",
                "put right": proof.put_right,
                "left alone": proof.left_alone,
            }
        )
        if proof.verdict.value != "rejected":
            break
        fallen.append(turn)
    return tried


async def examine(job: LongTask, folder: Path, purse: Purse) -> dict[str, Any]:
    found, fidelity, prove = await prover(job, folder, purse)
    readers = asyncio.gather(
        *(
            asyncio.to_thread(method, job, found, purse.ask(name, job))
            for name, method in READERS.items()
        )
    )
    tried = await settle(
        job, found, purse.ask("reader", job, "high"), purse.ask("blind", job, "high"), prove
    )
    row: dict[str, Any] = {"task": job.name, "origin": job.origin(found), "slips": job.slips(found)}
    row |= {"fidelity": fidelity, "tried": tried, "method": final_turn(tried)}
    row["reading with long thought"] = tried[0]["turn"] if tried else None
    return row | dict(zip(READERS, await readers, strict=True))


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    names = ["method", "reading with long thought", *READERS]
    proven = [row for row in rows if row["tried"] and row["tried"][-1]["verdict"] == "proven"]
    return {
        "failed runs": len(rows),
        "right turn": {name: sum(row[name] == row["origin"] for row in rows) for name in names},
        "proven": len(proven),
        "proven and right": sum(row["method"] == row["origin"] for row in proven),
        "blames that fell": sum(
            blame["verdict"] == "rejected" for row in rows for blame in row["tried"]
        ),
        "right blames that fell": sum(
            blame["verdict"] == "rejected" and blame["turn"] == row["origin"]
            for row in rows
            for blame in row["tried"]
        ),
    }


def main() -> None:
    if sys.argv[1] == "score":
        files = sorted(Path(sys.argv[2]).glob("method-*.json"))
        rows = [row for file in files for row in json.loads(file.read_text(encoding="utf-8"))]
        errors = [row for row in rows if "error" in row]
        rows = sorted((row for row in rows if "error" not in row), key=lambda row: row["task"])
        report = {"summary": score(rows), "errors": errors, "runs": rows}
        text = json.dumps(report, indent=1) + "\n"
        Path(sys.argv[3]).write_text(text, encoding="utf-8", newline="\n")
        print(json.dumps(report["summary"], indent=1), errors)
        return
    folder, limit, seed = Path(sys.argv[1]), float(sys.argv[2]), sys.argv[3]
    count, part, parts = map(int, sys.argv[4:7])
    purse = Purse(folder, limit, part)
    jobs = [job for job in tasks_of(seed, count) if spoilt_run(folder / "runs" / job.name, job)]

    async def every() -> list[dict[str, Any]]:
        mine = jobs[part::parts]
        done = await asyncio.gather(
            *(examine(job, folder, purse) for job in mine), return_exceptions=True
        )
        return [
            {"task": job.name, "error": f"{type(row).__name__}: {row}"}
            if isinstance(row, BaseException)
            else row
            for job, row in zip(mine, done, strict=True)
        ]

    rows = asyncio.run(every())
    text = json.dumps(rows, indent=1) + "\n"
    (folder / f"method-{part}.json").write_text(text, encoding="utf-8", newline="\n")
    for row in rows:
        print(json.dumps(row)[:1500])
    print({name: round(asker.spent, 4) for name, asker in purse.askers.items()})


if __name__ == "__main__":
    main()
