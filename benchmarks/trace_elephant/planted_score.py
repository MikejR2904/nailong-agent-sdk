"""Fit the ranker on runs with a planted error and score it on runs about other questions.

    python -m benchmarks.trace_elephant.planted_score TEXT_JSONL [FOLD ...]

TEXT_JSONL is the text file of Who&When Pro. No model is called. The questions are split into four
parts; without a FOLD all four are scored, which takes some minutes. The settings are those of
``both_sets.py`` and were not tuned here. Next to the ranker stand three guesses that read nothing:
any turn, the first turn and the last turn.
"""

from __future__ import annotations

import json
import math
import random
import re
import sys
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from benchmarks.trace_elephant.learned import Ranker, Row, features
from benchmarks.trace_elephant.rules import edited, failed, repeated
from benchmarks.trace_elephant.signs import signs
from benchmarks.trace_elephant.whowhen_pro import Planted, planted

PENALTY, ROUNDS, FOLDS, RUNS_WITH = 10.0, 150, 4, 4
Described = tuple[list[Row], frozenset[int]]


def describe(run: Planted) -> dict[str, Any]:
    """The rule that needs the SDK's records is left out: these runs are read straight from file."""

    found = {"REPEAT": repeated(run.turns), "FAILED": failed(run.turns), "EDIT": edited(run.turns)}
    rows = zip(
        features(run.turns, found, f"{run.framework.replace('-', ' ')}-pro"),
        signs(run.turns, run.task[:3_000]),
        strict=True,
    )
    return {
        "framework": run.framework,
        "question": re.sub(r"\W+", "", run.task.lower())[:200],
        "right": run.right,
        "features": [first | second for first, second in rows],
    }


def fit(runs: Sequence[Described]) -> Ranker:
    """As in ``both_sets.py``, but several turns of a run may be right."""

    counts = Counter(name for rows, _ in runs for name in {name for row in rows for name in row})
    names = sorted(name for name, count in counts.items() if count >= RUNS_WITH)
    place = {name: at for at, name in enumerate(names)}
    packed = [
        ([[(place[k], v) for k, v in row.items() if k in place] for row in rows], right)
        for rows, right in runs
    ]
    weights, memory = [0.0] * len(names), [0.0] * len(names)
    for _ in range(ROUNDS):
        slope = [-PENALTY * weight for weight in weights]
        for turns, right in packed:
            scores = [sum(weights[at] * value for at, value in turn) for turn in turns]
            top = max(scores)
            odds = [math.exp(score - top) for score in scores]
            whole = sum(odds)
            among = sum(odds[turn - 1] for turn in right) or 1.0
            for number, turn in enumerate(turns, 1):
                odd = odds[number - 1]
                gap = (odd / among if number in right else 0.0) - odd / whole
                for at, value in turn:
                    slope[at] += gap * value
        for at, value in enumerate(slope):
            memory[at] += value * value
            weights[at] += 0.3 * value / math.sqrt(memory[at] + 1e-9)
    return Ranker(dict(zip(names, weights, strict=True)))


def score(job: tuple[list[dict[str, Any]], int]) -> list[dict[str, Any]]:
    runs, fold = job
    questions = sorted({run["question"] for run in runs})
    random.Random(0).shuffle(questions)
    asked = set(questions[fold::FOLDS])
    known = [(run["features"], run["right"]) for run in runs if run["question"] not in asked]
    ranker = fit(known)
    return [
        {
            "framework": run["framework"],
            "ranker": ranker.pick(run["features"]) in run["right"],
            "any turn": len(run["right"]) / len(run["features"]),
            "first turn": 1 in run["right"],
            "last turn": len(run["features"]) in run["right"],
        }
        for run in runs
        if run["question"] in asked
    ]


def main() -> None:
    folds = [int(fold) for fold in sys.argv[2:]] or list(range(FOLDS))
    with ProcessPoolExecutor(2) as pool:
        described = pool.map(describe, planted(Path(sys.argv[1])), chunksize=40)
        runs = [run for run in described if run["right"]]
        done = [row for part in pool.map(score, [(runs, fold) for fold in folds]) for row in part]
    report = {}
    for name in ("all", *sorted({row["framework"] for row in done})):
        rows = [row for row in done if name in ("all", row["framework"])]
        shares = {
            guess: round(sum(row[guess] for row in rows) / len(rows), 3)
            for guess in ("ranker", "any turn", "first turn", "last turn")
        }
        report[name] = {"runs": len(rows)} | shares
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
