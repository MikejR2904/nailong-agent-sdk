"""Score the rules against the annotators, on a development half and a held-out half.

    python -m benchmarks.trace_elephant.score DATA RECORDS [--held-out]

DATA is the folder with the runs of the dataset. RECORDS is where the imported records go; runs
already there are not imported again.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from benchmarks.trace_elephant.records import Label, bring_in, labels, turns
from benchmarks.trace_elephant.rules import signals
from nailong_agent_sdk.foundations.proportions import wilson_interval

Pick = Callable[[dict[str, Any]], int | None]


def examine(job: tuple[Path, Label, Path]) -> dict[str, Any]:
    source, label, records = job
    root = records / label.name
    if not root.exists():
        bring_in(source, root)
    run = turns(root, label.name)
    return {
        "label": label,
        "agents": {turn.number: turn.agent for turn in run},
        "signals": signals(root, label.name, run),
        "chars": sum(len(text) for text in run[-1].shown) + sum(len(turn.said) for turn in run),
    }


def score(rows: list[dict[str, Any]], pick: Pick) -> dict[str, Any]:
    named = agent = step = near = 0
    for row in rows:
        turn, label = pick(row), row["label"]
        if turn is None:
            continue
        named += 1
        agent += row["agents"].get(turn) == label.agent
        step += turn == label.step
        near += abs(turn - label.step) <= 2
    low, high = wilson_interval(step, len(rows))
    return {
        "runs": len(rows),
        "answered": named,
        "agent": agent,
        "step": step,
        "step 95%": [round(low, 3), round(high, 3)],
        "within 2": near,
    }


def baselines(development: list[Label]) -> dict[str, Pick]:
    usual = Counter(label.step for label in development).most_common(1)[0][0]
    return {
        "first turn": lambda row: 1,
        "last turn": lambda row: row["label"].steps,
        "middle turn": lambda row: (row["label"].steps + 1) // 2,
        f"always turn {usual}": lambda row: min(usual, row["label"].steps),
    }


def by_chance(rows: list[dict[str, Any]]) -> float:
    return sum(1 / row["label"].steps for row in rows) / len(rows)


def shortlist(rows: list[dict[str, Any]], around: int) -> dict[str, Any]:
    """How often the annotated turn is among all the turns the rules name, give or take
    ``around``, and how often as many turns picked at random would hold it."""

    held = size = 0
    chance = 0.0
    for row in rows:
        steps = row["label"].steps
        named = {turn for turn in row["signals"].values() if turn is not None}
        near = {turn + move for turn in named for move in range(-around, around + 1)}
        kept = {turn for turn in near if 1 <= turn <= steps}
        held += row["label"].step in kept
        size += len(kept)
        chance += len(kept) / steps
    return {
        "runs": len(rows),
        "held": held,
        "mean turns": round(size / len(rows), 2),
        "held by chance": round(chance, 1),
    }


def collect(data: Path, records: Path, held_out: bool, workers: int = 3) -> list[dict[str, Any]]:
    found = [item for item in labels(data)[0] if item[1].held_out == held_out]
    with ProcessPoolExecutor(workers) as pool:
        return list(pool.map(examine, [(source, label, records) for source, label in found]))


def main() -> None:
    from benchmarks.trace_elephant.choice import CHOSEN

    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("records", type=Path)
    parser.add_argument("--held-out", action="store_true")
    options = parser.parse_args()
    development = [label for _, label in labels(options.data)[0] if not label.held_out]
    chosen = collect(options.data, options.records, options.held_out)
    arms = baselines(development) | {
        name: lambda row, name=name: row["signals"][name] for name in chosen[0]["signals"]
    }
    arms["records only"] = CHOSEN
    report: dict[str, Any] = {"by chance": round(by_chance(chosen), 3)}
    for name, pick in arms.items():
        report[name] = score(chosen, pick)
    report["shortlist"] = shortlist(chosen, 0)
    report["shortlist, one turn either side"] = shortlist(chosen, 1)
    report["records only, by system"] = {
        group: score([row for row in chosen if row["label"].group == group], CHOSEN)
        for group in sorted({row["label"].group for row in chosen})
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
