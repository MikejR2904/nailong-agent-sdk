"""Let a stronger model compare only the three likeliest turns, when the first choice is unsure.

    python -m benchmarks.trace_elephant.closest DATA RECORDS SCORES LEDGER LIMIT MODEL COUNT [ask]

SCORES is what ``picker.py`` writes: its final score for every turn. Its first three turns hold the
marked one far more often than its first does, so what is left is to choose among them. The model
sees those three in full, what happened between them, and the rest in outline. For each it says what
the turn should have done and whether the task would have succeeded had only that turn been right.
A run whose first choice already has a high chance is left alone. COUNT limits how many unsure
development runs are taken, in an order that does not depend on the labels. Without ``ask`` nothing
is sent: the size of the questions is printed.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from benchmarks.trace_elephant.ask import Asker
from benchmarks.trace_elephant.picker import action, read, shorten, together, verdict
from benchmarks.trace_elephant.records import Label, labels, turns
from benchmarks.trace_elephant.signs import Seen, look

NAMED, SURE, MOST_TOKENS = 3, 0.7, 4_000
FULL_SAID, FULL_RESULT, BETWEEN, OUTLINE = 4_000, 2_500, 400, 110
ASK = """A team of AI agents failed this task. The failure most likely began in one of three \
turns. Decide which.

TASK
{task}
{truth}
THE RUN. The three turns are given in full, the others shortened.
{run}

For each of the turns {names}, work out:
1. What it should have done with what it had been given, and what it did instead.
2. Whether the task would have succeeded had only this turn been right and the team gone on \
normally.
3. Whether its mistake was only carried over from an earlier turn, or was put right later.
The failure began at the earliest turn whose own mistake, if corrected, would have let the task \
succeed. A turn that met an obstacle others got past is not it, and neither is a later turn that \
only shows the damage.

Give two sentences on each turn. Then end with one line of JSON with the chance, in percent, that \
the failure began at each, adding up to 100, such as {{"{first}": 20, "{last}": 50}}."""


def chances(scores: Sequence[float]) -> list[float]:
    top = max(scores)
    odds = [math.exp(score - top) for score in scores]
    return [odd / sum(odds) for odd in odds]


def closest(scores: Sequence[float]) -> list[int]:
    order = sorted(range(1, len(scores) + 1), key=lambda turn: -scores[turn - 1])
    return sorted(order[:NAMED])


def unsure(scores: Sequence[float]) -> bool:
    return len(scores) > 1 and max(chances(scores)) < SURE


def question(seen: Sequence[Seen], named: Sequence[int], task: str, truth: str | None) -> str:
    lines = []
    for number, turn in enumerate(seen, 1):
        result = " ".join(turn.result)
        if number in named:
            lines.append(
                f"=== turn {number}, {turn.agent}, IN FULL\n{shorten(action(turn), FULL_SAID)}\n"
                f"RESULT: {shorten(result, FULL_RESULT)}\n==="
            )
        else:
            room = BETWEEN if named[0] <= number <= named[-1] else OUTLINE
            lines.append(f"{number}. {turn.agent}: {shorten(action(turn), room)}")
    return ASK.format(
        task=shorten(task, 2_500),
        truth=f"\nCORRECT ANSWER\n{truth[:500]}\n" if truth and truth != "None" else "",
        run="\n".join(lines),
        names=", ".join(map(str, named)),
        first=named[0],
        last=named[-1],
    )


def settle(scores: Sequence[float], given: dict[int, float] | None) -> list[float]:
    """Both opinions, for the named turns only. The others keep no chance of being first."""

    if not given or not sum(given.values()):
        return list(scores)
    mixed = together(scores, given)
    return [score if turn in given else -math.inf for turn, score in enumerate(mixed, 1)]


def prepare(job: tuple[Path, Label, Path, list[float]]) -> tuple[str, list[int], list[str]]:
    source, label, records, scores = job
    about = json.loads((source / "trace_metadata.json").read_text(encoding="utf-8"))
    seen = look(turns(records / label.name, label.name))
    named = closest(scores)
    asked = question(seen, named, str(about["task_instruction"]), label.truth)
    return asked, named, [turn.agent for turn in seen]


def main() -> None:
    data, records, ledger = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[4])
    scores = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
    found = [
        (source, label)
        for source, label in labels(data)[0]
        if not label.held_out and unsure(scores[label.name])
    ]
    found.sort(key=lambda pair: hashlib.sha256(f"closest {pair[1].name}".encode()).hexdigest())
    found = found[: int(sys.argv[7])]
    with ProcessPoolExecutor(3) as pool:
        jobs = [(source, label, records, scores[label.name]) for source, label in found]
        made = list(pool.map(prepare, jobs))
    report = {
        "unsure runs": len(found),
        "characters": sum(len(asked) for asked, _, _ in made),
        "marked turn among the three": sum(
            label.step in named for (_, label), (_, named, _) in zip(found, made, strict=True)
        ),
    }
    if sys.argv[8:] == ["ask"]:
        asker = Asker(sys.argv[6], ledger, float(sys.argv[5]), "medium", MOST_TOKENS, 0.012)
        answers = asker.ask_all([asked for asked, _, _ in made])
        report |= {"answered": 0, "step before": 0, "step": 0, "step by the model alone": 0}
        for (_, label), (_, named, agents), answer in zip(found, made, answers, strict=True):
            given = read(answer, named)
            before = scores[label.name]
            report["answered"] += bool(given)
            report["step before"] += verdict(before, agents)[0] == label.step
            report["step"] += verdict(settle(before, given), agents)[0] == label.step
            alone = max(given, key=lambda turn: given[turn]) if given else 0
            report["step by the model alone"] += alone == label.step
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
