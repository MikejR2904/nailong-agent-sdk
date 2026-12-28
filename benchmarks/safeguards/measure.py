"""Switch off one safeguard at a time: what is saved, and which faults are then missed.

python -m benchmarks.safeguards.measure faults
python -m benchmarks.safeguards.measure cost [--files 200] [--reps 15]
"""

from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from benchmarks.safeguards.faults import FAULTS
from benchmarks.safeguards.workload import CONFIGURATIONS, perform

TURNS = 16


@contextmanager
def folder() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        os.environ["NAILONG_ANCHOR_HOME"] = str(Path(name) / "anchors")
        yield Path(name) / "run"


def faults() -> list[dict[str, Any]]:
    rows = []
    for name, guards in CONFIGURATIONS.items():
        found = {}
        for fault, plant in FAULTS.items():
            with folder() as base:
                found[fault] = plant(base, guards)
        missed = [fault for fault, by in found.items() if not by]
        rows.append({"configuration": name, "found by": found, "missed": missed})
    return rows


def cost(files: int, reps: int, only: list[str]) -> list[dict[str, Any]]:
    chosen = {name: CONFIGURATIONS[name] for name in only or CONFIGURATIONS}
    seconds: dict[str, list[float]] = {name: [] for name in chosen}
    size: dict[str, int] = {}
    order = [name for name in chosen for _ in range(reps)]
    random.Random(0).shuffle(order)
    with folder() as base:
        perform(base, CONFIGURATIONS["all"])
    for name in order:
        with folder() as base:
            run = perform(base, CONFIGURATIONS[name], files=files)
            seconds[name].append(run.seconds)
            kept = [run.workspace, base.parent / "anchors"]
            size[name] = sum(
                item.stat().st_size for root in kept for item in root.rglob("*") if item.is_file()
            )
    whole, whole_size = statistics.median(seconds["all"]), size["all"]
    rows = []
    for name, taken in seconds.items():
        quarter = statistics.quantiles(taken, n=4)
        middle = statistics.median(taken)
        rows.append(
            {
                "configuration": name,
                "files": files,
                "repeats": reps,
                "ms": round(middle * 1000, 1),
                "ms quartiles": [round(quarter[0] * 1000, 1), round(quarter[2] * 1000, 1)],
                "ms saved per model turn": round((whole - middle) * 1000 / TURNS, 2),
                "kilobytes": round(size[name] / 1024, 1),
                "kilobytes saved": round((whole_size - size[name]) / 1024, 1),
            }
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=["faults", "cost"])
    parser.add_argument("--files", type=int, default=200)
    parser.add_argument("--reps", type=int, default=15)
    parser.add_argument("--only", nargs="*", default=[], help='always with "all" among them')
    options = parser.parse_args()
    rows = faults() if options.what == "faults" else cost(options.files, options.reps, options.only)
    for row in rows:
        print(json.dumps(row))


if __name__ == "__main__":
    main()
