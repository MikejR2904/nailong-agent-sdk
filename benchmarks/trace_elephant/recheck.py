"""A blamed turn is judged again from only what it had been shown, on runs others recorded.

    python -m benchmarks.trace_elephant.recheck pro TEXT_JSONL LEDGER LIMIT OUT [RUNS]
    python -m benchmarks.trace_elephant.recheck elephant DATA RECORDS FINAL LEDGER LIMIT OUT

This is the part of ``benchmarks/blame_replay/method.py`` that needs no replay. Replaying would need
the teams themselves, which the saved files do not hold. So nothing is proven, and the question is
only whether judging the blamed turn again finds the right one more often.

``pro``: the model reads a run of Who&When Pro and names a turn. ``elephant``: the turns are those
of ``picker.py`` in its order (FINAL is the file it writes), on the development half. In both, a
blamed turn is judged three times without the later turns. When two say it was sound, the blame
falls and the next one is tried, up to four. When all fall, the first stands.
"""

from __future__ import annotations

import json
import math
import random
import re
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from benchmarks.trace_elephant.ask import Asker
from benchmarks.trace_elephant.picker import MODEL, shorten
from benchmarks.trace_elephant.records import Turn, labels, turns
from benchmarks.trace_elephant.whowhen_pro import planted

VOTES, BLAMES, RUNS, SEED = 3, 4, 80, 20261228
READ = """An AI agent system failed this task. One turn made a mistake that led to the failure.

TASK
{task}

THE RUN
{run}

Find that turn: the earliest one whose own mistake led to the failure. A turn that worked soundly \
from a wrong earlier turn made no mistake.{fallen}

Answer with one JSON object and nothing else: {{"turn": number, "why": one sentence}}"""
FALLEN = "\nAlready looked at again and found sound: turn {turns}. Name another one."
JUDGE = """An AI agent system works on this task.

TASK
{task}

WHAT THE NEXT TURN WAS SHOWN LAST
{shown}

THE TURN, BY {agent}
{turn}

Judge this turn by itself, given only what it had been shown. Did it make a mistake of its own, \
such as a wrong fact, a wrong calculation, a wrong reading, a step that cannot work or an ignored \
instruction? Work it out yourself where you can. A turn that follows rightly from a wrong earlier \
one is sound.

Answer with one JSON object and nothing else: {{"mistake": true or false, "why": one sentence}}"""

type Ask = Callable[[str, int], str]


def did(turn: Turn) -> str:
    return turn.said + " " + " ".join(f"{name} {arguments}" for name, arguments in turn.calls)


def said_in(answer: str) -> dict[str, Any]:
    found = re.findall(r"\{.*\}", answer, re.DOTALL)
    try:
        said = json.loads(found[-1])
    except (IndexError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


def named(task: str, run: list[Turn], ask: Ask, fallen: list[int]) -> int | None:
    room = max(400, 60_000 // len(run))
    question = READ.format(
        task=shorten(task, 3_000),
        run="\n\n".join(
            f"--- turn {turn.number}, {turn.agent}\n{shorten(did(turn), room)}" for turn in run
        ),
        fallen=FALLEN.format(turns=", ".join(map(str, fallen))) if fallen else "",
    )
    for draw in (1, 2):
        turn = str(said_in(ask(question, draw)).get("turn"))
        if turn.isdigit() and 1 <= int(turn) <= len(run):
            return int(turn)
    return None


def sound(task: str, turn: Turn, ask: Ask) -> bool | None:
    """Whether most judges find the turn sound; None when too few gave a usable answer."""

    question = JUDGE.format(
        task=shorten(task, 3_000),
        shown=shorten("\n".join(turn.shown)[-9_000:], 9_000) or "only the task",
        agent=turn.agent,
        turn=shorten(did(turn), 8_000),
    )
    votes = [said_in(ask(question, draw)).get("mistake") for draw in range(1, VOTES + 1)]
    if votes.count(False) >= 2:
        return True
    return False if votes.count(True) >= 2 else None


def settle(
    task: str, run: list[Turn], ask: Ask, following: Callable[[list[int]], int | None]
) -> list[tuple[int, bool | None]]:
    """The blames in turn, each with whether it was found sound."""

    tried: list[tuple[int, bool | None]] = []
    while len(tried) < BLAMES:
        fallen = [turn for turn, _ in tried]
        blamed = following(fallen)
        if blamed is None or blamed in fallen:
            break
        tried.append((blamed, sound(task, run[blamed - 1], ask)))
        if not tried[-1][1]:
            break
    return tried


def last_standing(tried: list[tuple[int, bool | None]]) -> int | None:
    if not tried:
        return None
    return tried[0][0] if tried[-1][1] else tried[-1][0]


def on_pro(path: Path, ask: Ask, count: int) -> list[dict[str, Any]]:
    runs = [run for run in planted(path) if run.right]
    chosen = random.Random(SEED).sample(sorted(runs, key=lambda run: run.name), count)

    def examine(at: int) -> dict[str, Any]:
        run = chosen[at]
        tried = settle(
            run.task, run.turns, ask, lambda fallen: named(run.task, run.turns, ask, fallen)
        )
        return {
            "run": run.name,
            "framework": run.framework,
            "turns": len(run.turns),
            "right": sorted(run.right),
            "tried": tried,
        }

    with ThreadPoolExecutor(12) as pool:
        return list(pool.map(examine, range(count)))


def on_elephant(data: Path, records: Path, final: Path, ask: Ask) -> list[dict[str, Any]]:
    scores = json.loads(final.read_text(encoding="utf-8"))
    found = [(source, label) for source, label in labels(data)[0] if not label.held_out]

    def examine(at: int) -> dict[str, Any]:
        source, label = found[at]
        about = json.loads((source / "trace_metadata.json").read_text(encoding="utf-8"))
        run = turns(records / label.name, label.name)
        ranked = sorted(range(1, len(run) + 1), key=lambda turn: -scores[label.name][turn - 1])
        tried = settle(str(about["task_instruction"]), run, ask, lambda fallen: ranked[len(fallen)])
        row = {"run": label.name, "framework": label.group, "turns": len(run)}
        return row | {"right": [label.step], "tried": tried}

    with ThreadPoolExecutor(12) as pool:
        return list(pool.map(examine, range(len(found))))


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    before = [bool(row["tried"]) and row["tried"][0][0] in row["right"] for row in rows]
    after = [last_standing(row["tried"]) in row["right"] for row in rows]
    gained = sum(new and not old for old, new in zip(before, after, strict=True))
    lost = sum(old and not new for old, new in zip(before, after, strict=True))
    changed, least = gained + lost, min(gained, lost)
    chance = sum(math.comb(changed, count) for count in range(least + 1)) / 2**changed
    verdicts = [(turn in row["right"], fell) for row in rows for turn, fell in row["tried"]]
    return {
        "runs": len(rows),
        "right turn, first blame": sum(before),
        "right turn, after judging again": sum(after),
        "gained": gained,
        "lost": lost,
        "by chance": round(min(1.0, 2 * chance), 3),
        "right blames judged": sum(right for right, _ in verdicts),
        "right blames found sound": sum(right and fell is True for right, fell in verdicts),
        "wrong blames judged": sum(not right for right, _ in verdicts),
        "wrong blames found sound": sum(not right and fell is True for right, fell in verdicts),
    }


def main() -> None:
    what, rest = sys.argv[1], sys.argv[2:]
    ledger, limit, out = rest[1:4] if what == "pro" else rest[3:6]
    asker = Asker(MODEL, Path(ledger), float(limit), "low", 3_000, 0.0025, temperature=0.7)
    if what == "pro":
        rows = on_pro(Path(rest[0]), asker.ask, int(rest[4]) if len(rest) > 4 else RUNS)
    else:
        rows = on_elephant(Path(rest[0]), Path(rest[1]), Path(rest[2]), asker.ask)
    report = {"summary": score(rows), "runs": rows}
    Path(out).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report["summary"], indent=1))
    print(f"spent {asker.spent:.4f} dollars")


if __name__ == "__main__":
    main()
