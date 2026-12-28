"""Score the ranker on all 218 runs, each by weights fitted on other runs, with settings as fixed.

    python -m benchmarks.trace_elephant.everything DATA RECORDS

Published results are averages over all runs, so this is the number to set beside them. Fitting on
fewer runs shows whether more labelled failures would help.
"""

from __future__ import annotations

import json
import random
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from benchmarks.trace_elephant.learn import FOLDS, judge, learn, prepare, total
from benchmarks.trace_elephant.records import labels

Judged = list[dict[str, Any]]


def one_way(job: tuple[list[dict[str, Any]], int, int]) -> tuple[int, Judged]:
    rows, seed, size = job
    order = list(rows)
    random.Random(seed).shuffle(order)
    judged: Judged = []
    for fold in range(FOLDS):
        rest = [row for index, row in enumerate(order) if index % FOLDS != fold]
        judged += judge(learn(rest[:size]), order[fold::FOLDS])
    return size, judged


def question(row: dict[str, Any]) -> str:
    """The task a run was given; two systems were given many of the same ones."""

    found = re.search(r"task_\d+", row["label"].name)
    source = row["label"].group.split("-", 1)[1].replace("-", "")
    return f"{source}/{found[0]}" if found else row["label"].name


def system(row: dict[str, Any]) -> str:
    return str(row["label"].group.split("-")[0])


def leaving_out(job: tuple[list[dict[str, Any]], str, str]) -> Judged:
    """Rank the runs of one part by weights fitted on all the others."""

    rows, by, part = job
    key = system if by == "system" else question
    if by == "system":
        inside = [row for row in rows if key(row) == part]
        return judge(learn([row for row in rows if key(row) != part]), inside)
    names = sorted({key(row) for row in rows})
    random.Random(0).shuffle(names)
    mine = set(names[int(part) :: FOLDS])
    inside = [row for row in rows if key(row) in mine]
    return judge(learn([row for row in rows if key(row) not in mine]), inside)


def shares(ways: list[Judged]) -> dict[str, float]:
    found = [total(judged) for judged in ways]
    names = ("agent", "step", "first three", "first five", "within 2")
    return {
        name: round(sum(item[name] for item in found) / sum(item["runs"] for item in found), 3)
        for name in names
    }


def main() -> None:
    data, records = Path(sys.argv[1]), Path(sys.argv[2])
    with ProcessPoolExecutor(3) as pool:
        wanted = [(source, label, records) for source, label in labels(data)[0]]
        rows = list(pool.map(prepare, wanted))
        jobs = [(rows, seed, size) for size in (45, 90, 182) for seed in range(3)]
        done = list(pool.map(one_way, jobs))
        parts = [(rows, "question", str(fold)) for fold in range(FOLDS)]
        by_question = [row for judged in pool.map(leaving_out, parts) for row in judged]
        systems = sorted({system(row) for row in rows})
        new_system = list(pool.map(leaving_out, [(rows, "system", name) for name in systems]))
    report: dict[str, Any] = {}
    for size in (45, 90, 182):
        report[f"fitted on {size}"] = shares([judged for used, judged in done if used == size])
    full = [judged for used, judged in done if used == 182]
    for group in sorted({row["group"] for row in full[0]}):
        report[group] = shares([[row for row in way if row["group"] == group] for way in full])
    report["no question in both parts"] = shares([by_question])
    for name, judged in zip(systems, new_system, strict=True):
        report[f"{name}, fitted on the other systems"] = shares([judged])
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
