"""Read the text runs of Who&When Pro (arXiv 2607.09996, CC BY 4.0).

Each run had succeeded until one error was planted in it, so the right step is known and not
judged. The published file also says which turns were replayed and which one was planted. Those
marks give the answer away, so only the fields named here are ever read into a turn. Steps are
counted as in the authors' own scorer: in ``debate`` and ``dylan`` any turn of the marked round is
right, and in ``macnet`` a second reading of the same error is accepted too.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchmarks.trace_elephant.records import Turn

BY_ROUND = ("debate", "dylan")
SINGLE = "agent"
ROLES = {"author": "0.0", "critic": "1.0", "rewriter": "1.1", "sink": "2.0"}


@dataclass(frozen=True)
class Planted:
    name: str
    framework: str
    source: str
    mode: str
    task: str
    truth: str | None
    turns: list[Turn]
    right: frozenset[int]
    agents: frozenset[str]


@dataclass(frozen=True)
class Part:
    """One turn before it is numbered: its place in the authors' count, and what came back."""

    place: str
    agent: str
    said: str
    calls: tuple[tuple[str, str], ...] = ()
    result: str = ""


def planted(path: Path) -> Iterator[Planted]:
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            yield convert(json.loads(line))


def convert(row: dict[str, Any]) -> Planted:
    entries, answer = json.loads(row["trajectory"]), json.loads(row["ground_truth"])
    task = json.loads(row["task"])
    framework = row["framework"]
    opening = [str(entry["content"]) for entry in entries if entry.get("kind") == "user"]
    parts = [part for entry in entries for part in _parts(entry, framework)]
    shown, run = opening or [str(task.get("query"))], []
    for number, part in enumerate(parts, 1):
        run.append(Turn(number, part.agent, list(shown), part.said, list(part.calls)))
        shown = [*shown, *(text for text in (part.said, part.result) if text)]
    others = answer.get("accepted_predictions") or []
    places = {_place(answer, framework)} | {str(other["step_coord"]) for other in others}
    named = answer.get("agents") or [answer.get("agent") or SINGLE]
    return Planted(
        name=str(row["id"]),
        framework=framework,
        source=row["benchmark"],
        mode=str(answer.get("mode")),
        task=str(task.get("query") or opening[0]),
        truth=None if task.get("answer") is None else str(task["answer"]),
        turns=run,
        right=frozenset(at for at, part in enumerate(parts, 1) if part.place in places),
        agents=frozenset([*named, *(str(other["agent_name"]) for other in others)]),
    )


def _place(answer: dict[str, Any], framework: str) -> str:
    if answer.get("step") is not None:
        return str(answer["step"])
    if framework == "metagpt":
        return str(answer["stage"])
    if framework in BY_ROUND:
        return str(answer["round"])
    return f"{answer['round']}.{answer['position']}"


def _parts(entry: dict[str, Any], framework: str) -> Iterator[Part]:
    kind = entry.get("kind")
    if kind == "planning":
        yield Part("0", SINGLE, str(entry["plan"]))
    elif kind == "action":
        did = str(entry.get("code") or entry.get("action") or "")
        back = "\n".join(str(entry[name]) for name in ("observation", "error") if entry.get(name))
        name = "python" if "code" in entry else "act"
        calls = ((name, did),) if did else ()
        yield Part(
            str(entry["step_number"]), SINGLE, str(entry.get("reasoning") or ""), calls, back
        )
    elif kind == "round":
        for turn in entry["turns"]:
            yield Part(str(entry["round"]), str(turn["agent_id"]), str(turn["output"]))
    elif kind == "agent":
        place = f"{entry['round']}.{entry['position']}"
        ledger = json.dumps(entry["ledger"]) if entry.get("ledger") else ""
        calls = (("tool", json.dumps(entry["tool_actions"])),) if entry.get("tool_actions") else ()
        said = "\n".join(text for text in (ledger, str(entry.get("output") or "")) if text)
        yield Part(place, str(entry["agent"]), said, calls)
    elif kind is None:
        first = entry.get("position") == 0 == entry.get("round")
        if framework == "mathchat" and first:
            return
        yield Part(_stage(entry), str(entry["agent_id"]), str(entry["output"]))


def _stage(entry: dict[str, Any]) -> str:
    if entry["role"] in ROLES:
        return ROLES[entry["role"]]
    if "position" in entry:
        return f"{entry['round']}.{entry['position']}"
    return str(entry["stage"])
