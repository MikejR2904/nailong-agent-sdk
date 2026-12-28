"""Fit the ranker on the development half and score it on the held-out half.

    python -m benchmarks.trace_elephant.learn DATA RECORDS [--held-out]

Without ``--held-out`` it is scored inside the development half: six folds, each ranked by weights
fitted on the other five, for three ways of making the folds.
"""

from __future__ import annotations

import argparse
import json
import random
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from benchmarks.trace_elephant.learned import Ranker, features, fit
from benchmarks.trace_elephant.records import Label, turns
from benchmarks.trace_elephant.score import examine
from nailong_agent_sdk.foundations.proportions import wilson_interval

PENALTY, ROUNDS, FOLDS = 3.0, 100, 6


def prepare(job: tuple[Path, Label, Path]) -> dict[str, Any]:
    row = examine(job)
    _, label, records = job
    run = turns(records / label.name, label.name)
    return row | {"features": features(run, row["signals"], label.group)}


def judge(ranker: Ranker, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    judged = []
    for row in rows:
        scores = ranker.scores(row["features"])
        order = sorted(range(1, len(scores) + 1), key=lambda turn: -scores[turn - 1])
        label = row["label"]
        judged.append(
            {
                "group": label.group,
                "agent": row["agents"][order[0]] == label.agent,
                "step": order[0] == label.step,
                "first three": label.step in order[:3],
                "first five": label.step in order[:5],
                "within 2": abs(order[0] - label.step) <= 2,
            }
        )
    return judged


def total(judged: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {name: sum(row[name] for row in judged) for name in judged[0] if name != "group"}
    low, high = wilson_interval(counts["step"], len(judged))
    return {"runs": len(judged), **counts, "step 95%": [round(low, 3), round(high, 3)]}


def learn(rows: list[dict[str, Any]]) -> Ranker:
    return fit([(row["features"], row["label"].step) for row in rows], PENALTY, ROUNDS)


def across_folds(rows: list[dict[str, Any]], seed: int) -> dict[str, Any]:
    order = list(rows)
    random.Random(seed).shuffle(order)
    judged = []
    for fold in range(FOLDS):
        rest = [row for index, row in enumerate(order) if index % FOLDS != fold]
        judged += judge(learn(rest), order[fold::FOLDS])
    return total(judged)


def main() -> None:
    from benchmarks.trace_elephant.records import labels

    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("records", type=Path)
    parser.add_argument("--held-out", action="store_true")
    options = parser.parse_args()
    wanted = [
        (source, label, options.records)
        for source, label in labels(options.data)[0]
        if options.held_out or not label.held_out
    ]
    with ProcessPoolExecutor(3) as pool:
        rows = list(pool.map(prepare, wanted))
    development = [row for row in rows if not row["label"].held_out]
    report: dict[str, Any] = {}
    if options.held_out:
        ranker = learn(development)
        judged = judge(ranker, [row for row in rows if row["label"].held_out])
        report["held out"] = total(judged)
        for group in sorted({row["group"] for row in judged}):
            report[group] = total([row for row in judged if row["group"] == group])
        heaviest = sorted(ranker.weights.items(), key=lambda item: -abs(item[1]))[:15]
        report["heaviest weights"] = {name: round(value, 2) for name, value in heaviest}
    else:
        for seed in range(3):
            report[f"folds {seed}"] = across_folds(development, seed)
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
