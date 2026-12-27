"""What can be measured without a model: does the search bring the right case, and how far does
copying the nearest past case get? Run with the app's Python:

    apps/nailong_cli/.venv/Scripts/python -m benchmarks.learning.free_arms
"""

from __future__ import annotations

import json
import math
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from statistics import mean

from nailong_cli.lessons import Case, LessonDraft, Lessons
from nailong_cli.recall import Recall

from benchmarks.learning.world import (
    ACTIONS,
    CROWDED_ABOVE,
    RIGHT,
    Task,
    cause,
    gain,
    past_cases,
    unseen_tasks,
)
from nailong_agent_sdk.starter.session_store import SessionStore

SEEDS = range(20)
PER_CAUSE = 4
SHOWN = 5
_KEPT = re.compile(r"With (\w+) the path meets timing")

PERFECT = {
    "memory": (
        "The launching element is a memory, SRAM macro or register file, whose output comes late.",
        "The path starts at an SRAM macro or the read port of a register file.",
    ),
    "regions": (
        "Crossing supply regions or power domains adds a delay that no cell change removes.",
        "Start and end are in different power domains or supply regions.",
    ),
    "gated-net": (
        "A wide clock-gating enable is not buffered by the tool.",
        "A net that switches a clock on and off, a clock-gating enable, drives over 40 loads or "
        "pins.",
    ),
    "crowded": (
        "In a crowded place there is no room, so stronger cells are pushed apart.",
        f"Packing is over {CROWDED_ABOVE}%: that percent of the sites nearby are taken.",
    ),
    "weak": (
        "Nothing structural is wrong and the cells are too weak.",
        "A register or flip-flop start, one supply region or power domain, packing under "
        f"{CROWDED_ABOVE} percent.",
    ),
}


def fill(folder: Path, seed: int) -> tuple[Recall, dict[str, str]]:
    """Each past case as the one turn of its own conversation."""

    store = SessionStore(folder)
    causes = {}
    for number, (block, asked, answered) in enumerate(past_cases(seed)):
        name = f"case-{number:02d}"
        store.create(name, "nailong")
        turn = {"prompt": asked, "answer": answered, "status": "completed", "tools": []}
        store.append(name, {**turn, "run_id": f"run-{number}"})
        causes[name] = cause(block)
    return Recall(folder), causes


def perfect_lessons(folder: Path, recall: Recall, causes: dict[str, str]) -> Lessons:
    """The lessons a flawless learner would write, through the same checks as any other."""

    lessons = Lessons(folder / "lessons", recall)
    for kind, (why, signs) in PERFECT.items():
        cases = [
            Case(session=name, turn=1, quote=f"With {RIGHT[kind]} the path meets timing")
            for name, found in causes.items()
            if found == kind
        ][:4]
        draft = LessonDraft(
            cause=why, signs=signs, do=f"Use {RIGHT[kind]}.", limits="Only seen here.", cases=cases
        )
        lessons.accept(lessons.propose(draft)["id"])
    return lessons


def score(tasks: list[Task], choose: Callable[[Task], str | None]) -> dict[str, float]:
    chosen = [(task, choose(task)) for task in tasks]

    def right(kind: str) -> float:
        return mean(action == task.answer for task, action in chosen if task.kind == kind)

    won = mean(gain(task.block, action) if action else 0 for task, action in chosen)
    return {"transfer": right("transfer"), "trap": right("trap"), "picoseconds": won}


def measure() -> dict[str, dict[str, float]]:
    rows: dict[str, list[dict[str, float]]] = {}
    for seed in SEEDS:
        tasks = unseen_tasks(seed)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
            folder = Path(temporary)
            recall, causes = fill(folder, seed)
            hits = {task.text: recall.search(task.text)["found"] for task in tasks}
            lessons = perfect_lessons(folder, recall, causes)
            taught = {task.text: lessons.search(task.text) for task in tasks}

        def copy_nearest(task: Task, hits=hits, recall=recall) -> str | None:
            found = hits[task.text]
            kept = _KEPT.search(f"{found[0]} ") if found else None
            return kept[1] if kept else None

        def first_lesson(task: Task, taught=taught) -> str | None:
            found = taught[task.text]
            return found[0]["do"][4:-1] if found else None

        for name, choose in {
            "always the most usual fix (upsize_cells)": lambda task: "upsize_cells",
            "copy the nearest past case": copy_nearest,
            "follow the first of five perfect lessons": first_lesson,
            "know the five rules": lambda task: task.answer,
        }.items():
            rows.setdefault(name, []).append(score(tasks, choose))
        for kind in ("transfer", "trap"):
            same = [task for task in tasks if task.kind == kind]
            rows.setdefault("search", []).append(
                {
                    f"{kind}: a case with the same cause in the first five": mean(
                        any(causes[hit["session"]] == cause(task.block) for hit in hits[task.text])
                        for task in same
                    ),
                    f"{kind}: the right lesson is among those shown": mean(
                        any(RIGHT[cause(task.block)] in item["do"] for item in taught[task.text])
                        for task in same
                    ),
                }
            )
    same, others = PER_CAUSE, PER_CAUSE * (len(RIGHT) - 1)
    chance = 1 - math.comb(others, SHOWN) / math.comb(same + others, SHOWN)
    rows["search"].append({"by chance: a case with the same cause in the first five": chance})
    rows["guess at random"] = [dict.fromkeys(("transfer", "trap"), 1 / len(ACTIONS))]
    return {
        name: {
            key: round(mean(item[key] for item in items if key in item), 3)
            for key in dict.fromkeys(key for item in items for key in item)
        }
        for name, items in rows.items()
    }


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
