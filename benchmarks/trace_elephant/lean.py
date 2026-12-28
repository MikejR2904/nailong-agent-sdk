"""A cheaper question than ``picker.py`` asks, aimed at the runs that one gets wrong.

Three things differ. Long runs send more candidates, each cut shorter, since there the marked turn
often never reached the model. A candidate is not also listed in the outline. And the guide says
whose mistake a flaw in a plan is that an agent was only handed. No question is asked twice.

    python -m benchmarks.trace_elephant.lean DATA RECORDS SCORES LEDGER LIMIT

This scores the development runs with two models, alone and together. It was no better than
``picker.py`` over both datasets, so that one stays the method; see the README.
"""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from benchmarks.trace_elephant.ask import Asker
from benchmarks.trace_elephant.picker import ASK, FLOOR, GUIDE, action, read, shorten, verdict
from benchmarks.trace_elephant.records import Label, Turn, labels, turns
from benchmarks.trace_elephant.signs import look

MODELS = {
    "MiniMax": ("minimax/minimax-m3.1-flash", 1_500, 0.0025, None),
    "DeepSeek": ("deepseek/deepseek-v4.1-flash-1214", 4_000, 0.0009, (0.05, 0.25)),
}
FEW, SOME, MANY = 8, 14, 20
ROOM = 14_000
LINE = 110
INHERITED = (
    "- A first message often repeats a task and a plan its author was handed. Flaws in what was "
    "handed over are not that agent's mistake: mark the first turn whose own work went wrong.\n"
    "- When an agent writes code or an answer that cannot be right, mark that turn, even if the "
    "damage shows only later.\n"
)


def reach(length: int) -> int:
    """How many turns of a run of this length are shown in full."""

    return FEW if length <= 16 else SOME if length <= 35 else MANY


def candidates(scores: Sequence[float]) -> list[int]:
    order = sorted(range(1, len(scores) + 1), key=lambda turn: -scores[turn - 1])
    return sorted(order[: reach(len(scores))])


def question(run: list[Turn], named: Sequence[int], task: str, truth: str | None = None) -> str:
    seen = look(run)
    room = ROOM // len(named)
    outline = "\n".join(
        f"{number}. {turn.agent}: "
        + ("(in full below)" if number in named else shorten(action(turn), LINE))
        for number, turn in enumerate(seen, 1)
    )
    full = "\n\n".join(
        f"--- turn {number}, {seen[number - 1].agent}\n"
        f"{shorten(action(seen[number - 1]), room * 2 // 3)}\n"
        f"RESULT: {shorten(' '.join(seen[number - 1].result), room // 3)}"
        for number in named
    )
    return ASK.format(
        task=shorten(task, 2_000),
        truth=f"\nCORRECT ANSWER\n{truth[:500]}\n" if truth else "",
        outline=outline,
        candidates=full,
        guide=GUIDE + INHERITED,
        names=", ".join(map(str, named)),
        first=named[0],
        last=named[-1],
    )


def together(scores: Sequence[float], opinions: list[dict[int, float]]) -> list[float]:
    """The ranker's scores plus the mean opinion of the models that answered."""

    mixed = list(scores)
    for given in opinions:
        whole = sum(given.values())
        for at in range(len(mixed)):
            share = given.get(at + 1, 0.0) / whole
            mixed[at] += math.log(FLOOR + share) / len(opinions)
    return mixed


def prepare(job: tuple[Path, Label, Path, list[float]]) -> tuple[str, list[int], list[str]]:
    source, label, records, scores = job
    about = json.loads((source / "trace_metadata.json").read_text(encoding="utf-8"))
    run = turns(records / label.name, label.name)
    named = candidates(scores)
    asked = question(run, named, str(about["task_instruction"])[:3_000], label.truth)
    return asked, named, [turn.agent for turn in run]


def main() -> None:
    data, records, ledger = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[4])
    scores = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
    found = [(source, label) for source, label in labels(data)[0] if not label.held_out]
    with ProcessPoolExecutor(3) as pool:
        jobs = [(source, label, records, scores[label.name]) for source, label in found]
        made = list(pool.map(prepare, jobs))
    opinions = {}
    for name, (model, tokens, worst, price) in MODELS.items():
        asker = Asker(model, ledger, float(sys.argv[5]), "medium", tokens, worst, price)
        answers = asker.ask_all([asked for asked, _, _ in made])
        read_out = [read(answer, row[1]) for answer, row in zip(answers, made, strict=True)]
        opinions[name] = [given if given and sum(given.values()) else None for given in read_out]
    report = {}
    for names in (["MiniMax"], ["DeepSeek"], ["MiniMax", "DeepSeek"]):
        step = agent = 0
        for at, ((_, label), (_, _, agents)) in enumerate(zip(found, made, strict=True)):
            given = [each for name in names if (each := opinions[name][at]) is not None]
            turn, who = verdict(together(scores[label.name], given), agents)
            step += turn == label.step
            agent += who.lower() == label.agent.lower()
        answered = sum(any(opinions[name][at] for name in names) for at in range(len(found)))
        report[" and ".join(names)] = {
            "runs": len(found),
            "answered": answered,
            "step": step,
            "agent": agent,
        }
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
