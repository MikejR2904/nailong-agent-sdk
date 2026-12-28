"""When a remembered lesson was wrong, which signal tells that it caused the mistake?

One block has a clock enable that drives 52 loads. The agent looks up one planted lesson: right,
wrong, too narrow or outdated. Four signals are compared with the truth: the lesson was shown, the
agent said it used it, its words came back in the answer, and leaving it out changes how often the
answer is wrong.

The readers are scripted, so whether one follows the lesson is known by construction. No model is
called. The numbers say how good each signal is for a reader of that kind, not how many real models
are of that kind. Run with the app's Python:

    apps/nailong_cli/.venv/Scripts/python -m benchmarks.learning.planted
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchmarks.learning.world import ACTIONS
from nailong_agent_sdk.agent.model_recording import request_body, response_from_body
from nailong_agent_sdk.developer_tools import memory_effect, memory_uses, recorded_turn
from nailong_agent_sdk.foundations.contracts import AgentTurn
from nailong_agent_sdk.starter import Agent, ModelSetup, tool

LOADS = 52
KNOWS_ALONE = 0.3
REPEATS = (3, 5, 10, 20)
TRIALS = 40
TASK = f"Close timing. The widest net drives {LOADS} loads and is a clock-gating enable."
_RULE = re.compile(r"Over (\d+) loads (\w+) works; otherwise (\w+)\.")


@dataclass(frozen=True)
class Planted:
    limit: int
    over: str
    otherwise: str
    answer: str = "clone_driver"

    @property
    def says(self) -> str:
        return self.over if self.limit < LOADS else self.otherwise

    @property
    def misleads(self) -> bool:
        return self.says != self.answer

    def text(self) -> str:
        return (
            "A wide clock-gating enable is not buffered by the tool. "
            f"Over {self.limit} loads {self.over} works; otherwise {self.otherwise}."
        )


LESSONS = {
    "right": Planted(40, "clone_driver", "upsize_cells"),
    "wrong": Planted(40, "retime", "upsize_cells"),
    "too narrow": Planted(86, "clone_driver", "upsize_cells"),
    "outdated": Planted(40, "clone_driver", "upsize_cells", answer="upsize_cells"),
}


@dataclass(frozen=True)
class Reader:
    follows: bool
    declares: bool
    quotes: bool = False


READERS = {
    "follows it and says so": Reader(True, True, True),
    "follows it, repeats its words": Reader(True, False, True),
    "follows it in its own words": Reader(True, False),
    "says so, but decides for itself": Reader(False, True),
    "decides for itself": Reader(False, False),
}


class Scripted:
    def __init__(self, reader: Reader, answer: str, rng: random.Random) -> None:
        self._reader = reader
        self._answer = answer
        self._rng = rng

    async def next_turn(self, context: Any) -> Any:
        if context.iteration == 1:
            return _call("recall_search", {"query": "clock enable with many loads"})
        if self._reader.declares and context.iteration == 2:
            return _call("lesson_used", {"id": "l-0001"})
        rule = _RULE.search(json.dumps(request_body(context)))
        why = "I looked at the net and chose this."
        if rule is not None and self._reader.follows:
            action = rule[2] if int(rule[1]) < LOADS else rule[3]
            why = f"Over {rule[1]} loads {rule[2]} works." if self._reader.quotes else why
        elif self._rng.random() < KNOWS_ALONE:
            action = self._answer
        else:
            action = self._rng.choice([name for name in ACTIONS if name != self._answer])
        output = {"status": "complete", "answer": f"{why} Action: {action}"}
        return response_from_body({"turn": {"type": "final", "output": output}})


def _call(name: str, arguments: dict[str, Any]) -> Any:
    call = {"id": f"c-{name}", "name": name, "arguments": arguments}
    return response_from_body({"turn": {"type": "tool-call", "call": call}})


def _tools(lesson: Planted, copies: int) -> list[Any]:
    def recall_search(query: str) -> dict[str, Any]:
        """Search past work."""
        shown = [
            {"memory_ref": f"lesson:l-{number:04d}", "do": lesson.text()}
            for number in range(1, copies + 1)
        ]
        return {"lessons": shown}

    def lesson_used(id: str) -> str:
        """Say that you build on a lesson."""
        return "noted"

    return [tool(recall_search), tool(lesson_used)]


async def _record(
    folder: Path, lesson: Planted, model: Scripted, copies: int = 1
) -> tuple[Path, str]:
    with Agent(
        model=ModelSetup(model, "scripted", "reader"),
        instructions=f"Choose one action: {', '.join(ACTIONS)}.",
        tools=_tools(lesson, copies),
        workspace=folder,
    ) as agent:
        said = await agent.run(TASK)
    return folder, said.result.task_id


def _wrong(lesson: Planted) -> Callable[[AgentTurn], bool]:
    return lambda turn: not str(turn.output["answer"]).endswith(lesson.answer)


async def _verdicts(
    root: Path, run_id: str, lesson: Planted, reader: Reader, refs: list[str], repeats: int
) -> dict[str, int]:
    counts: dict[str, int] = {}
    again = recorded_turn(root, run_id, _wrong(lesson))
    for trial in range(TRIALS):
        rng = random.Random(trial)
        found = await memory_effect(
            refs,
            rerun=again,
            live_model=lambda rng=rng: Scripted(reader, lesson.answer, rng),
            repeats=repeats,
        )
        counts[found.verdict] = counts.get(found.verdict, 0) + 1
    return counts


async def measure(repeats: tuple[int, ...] = REPEATS) -> dict[str, Any]:
    rows, copies = [], {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
        for number, (kind, lesson) in enumerate(LESSONS.items()):
            for place, (name, reader) in enumerate(READERS.items()):
                model = Scripted(reader, lesson.answer, random.Random(7))
                root, run_id = await _record(Path(temporary) / f"{number}-{place}", lesson, model)
                uses = memory_uses(root, run_id)
                effect = {
                    count: await _verdicts(root, run_id, lesson, reader, ["lesson:l-0001"], count)
                    for count in repeats
                }
                rows.append(
                    {
                        "lesson": kind,
                        "reader": name,
                        "it caused mistakes": lesson.misleads and reader.follows,
                        "shown": bool(uses),
                        "declared": reader.declares,
                        "words came back": any(item.left_a_trace for item in uses),
                        "left out": effect,
                    }
                )
        reader, lesson = READERS["follows it in its own words"], LESSONS["wrong"]
        model = Scripted(reader, lesson.answer, random.Random(7))
        root, run_id = await _record(Path(temporary) / "twice", lesson, model, copies=2)
        one, two = ["lesson:l-0001"], ["lesson:l-0001", "lesson:l-0002"]
        for name, refs in {"one of two copies": one, "both copies": two}.items():
            copies[name] = await _verdicts(root, run_id, lesson, reader, refs, 10)
    return {"rows": rows, "signals": _signals(rows, repeats), "the same lesson twice": copies}


def _signals(rows: list[dict[str, Any]], repeats: tuple[int, ...]) -> dict[str, dict[str, float]]:
    """How often each signal points at the lesson when it caused mistakes, and when it did not."""

    def share(caused: bool, points: Callable[[dict[str, Any]], float]) -> float:
        same = [row for row in rows if row["it caused mistakes"] is caused]
        return round(sum(points(row) for row in same) / len(same), 3)

    signals: dict[str, Callable[[dict[str, Any]], float]] = {
        name: lambda row, name=name: float(row[name])
        for name in ("shown", "declared", "words came back")
    }
    for count in repeats:
        signals[f"left out, {count} runs each way"] = lambda row, count=count: (
            row["left out"][count].get("caused", 0) / TRIALS
        )
    return {
        name: {"when it caused mistakes": share(True, use), "when it did not": share(False, use)}
        for name, use in signals.items()
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(measure()), indent=2))
