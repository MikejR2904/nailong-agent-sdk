"""Learn from the labelled failures of TraceElephant and Who&When together, and score both.

    python -m benchmarks.trace_elephant.both_sets TE_DATA TE_RECORDS WW_DATA WW_RECORDS [OUT]

Every run is ranked by weights fitted on runs that share no question with it. The set being scored
counts fully, the other one half. The settings were fixed on the development halves. OUT, if
given, receives the score of every turn, for ``picker.py``.
"""

from __future__ import annotations

import json
import math
import random
import re
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from benchmarks.trace_elephant.learn import judge, total
from benchmarks.trace_elephant.learned import Ranker, Row, features
from benchmarks.trace_elephant.records import Label, labels, turns
from benchmarks.trace_elephant.score import examine
from benchmarks.trace_elephant.signs import signs

PENALTY, ROUNDS, FOLDS, OTHER, RUNS_WITH = 10.0, 150, 6, 0.5, 4
Kept = list[dict[str, Any]]


def prepare(job: tuple[str, Path, Label, Path]) -> dict[str, Any]:
    dataset, source, label, records = job
    row = examine((source, label, records))
    about = json.loads((source / "trace_metadata.json").read_text(encoding="utf-8"))
    task = str(about["task_instruction"])
    run = turns(records / label.name, label.name)
    system = label.group.split("-")[0]
    described = [
        first | second | {f"{system}: {name}": value for name, value in second.items()}
        for first, second in zip(
            features(run, row["signals"], label.group), signs(run, task[:3_000]), strict=True
        )
    ]
    question = re.sub(r"\W+", "", task.lower())[:4_000]
    return row | {"features": described, "dataset": dataset, "question": question}


def fit(rows: Kept, target: str) -> Ranker:
    """As ``learned.fit``, with a weight for each run and without names few runs have."""

    common = Counter(name for row in rows for name in {n for turn in row["features"] for n in turn})
    place = {name: at for at, name in enumerate(sorted(common)) if common[name] >= RUNS_WITH}
    place = {name: at for at, name in enumerate(place)}
    runs = [
        (
            [[(place[n], v) for n, v in turn.items() if n in place] for turn in row["features"]],
            row["label"].step - 1,
            1.0 if row["dataset"] == target else OTHER,
        )
        for row in rows
    ]
    weights, memory = [0.0] * len(place), [0.0] * len(place)
    for _ in range(ROUNDS):
        slope = [-PENALTY * weight for weight in weights]
        for described, marked, share in runs:
            scores = [sum(weights[at] * value for at, value in turn) for turn in described]
            top = max(scores)
            odds = [math.exp(score - top) for score in scores]
            whole = sum(odds)
            for index, turn in enumerate(described):
                gap = share * ((index == marked) - odds[index] / whole)
                for at, value in turn:
                    slope[at] += gap * value
        for at, value in enumerate(slope):
            memory[at] += value * value
            weights[at] += 0.3 * value / math.sqrt(memory[at] + 1e-9)
    found: Row = {name: weights[at] for name, at in place.items()}
    return Ranker(found)


def rank(job: tuple[Kept, Kept, str]) -> tuple[Kept, dict[str, list[float]]]:
    known, asked, target = job
    ranker = fit(known, target)
    scores = {row["label"].name: chances(ranker.scores(row["features"])) for row in asked}
    return judge(ranker, asked), scores


def chances(scores: list[float]) -> list[float]:
    """The scores of one run as logarithms of chances that add up to one."""

    top = max(scores)
    whole = math.log(sum(math.exp(score - top) for score in scores))
    return [score - top - whole for score in scores]


def parts(rows: Kept, target: str) -> list[tuple[Kept, Kept, str]]:
    questions = sorted({row["question"] for row in rows if row["dataset"] == target})
    random.Random(0).shuffle(questions)
    jobs = []
    for fold in range(FOLDS):
        asked = set(questions[fold::FOLDS])
        jobs.append(
            (
                [row for row in rows if row["question"] not in asked],
                [row for row in rows if row["question"] in asked and row["dataset"] == target],
                target,
            )
        )
    return jobs


def main() -> None:
    folders = [Path(name) for name in sys.argv[1:5]]
    wanted = [
        (dataset, source, label, records)
        for dataset, data, records in (
            ("TraceElephant", folders[0], folders[1]),
            ("Who&When", folders[2], folders[3]),
        )
        for source, label in labels(data)[0]
    ]
    report: dict[str, Any] = {}
    scores: dict[str, list[float]] = {}
    with ProcessPoolExecutor(3) as pool:
        rows = list(pool.map(prepare, wanted))
        for target in ("TraceElephant", "Who&When"):
            done = list(pool.map(rank, parts(rows, target)))
            judged = [row for part, _ in done for row in part]
            for _, named in done:
                scores |= named
            report[target] = total(judged)
            for group in sorted({row["group"] for row in judged}):
                report[group] = total([row for row in judged if row["group"] == group])
    print(json.dumps(report, indent=1))
    if len(sys.argv) > 5:
        Path(sys.argv[5]).write_text(json.dumps(scores), encoding="utf-8")


if __name__ == "__main__":
    main()
