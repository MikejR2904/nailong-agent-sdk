"""A fuller description of each turn than ``learned.py`` gives, still from the records alone.

It adds the kind of turn and of its neighbours, phrases that go with common mistakes, how much of a
turn is new, whether its result differs from the one before, and what an orchestrator's ledger says.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from benchmarks.trace_elephant.learned import Row
from benchmarks.trace_elephant.records import Turn

_WORD = re.compile(r"[^\W_]{3,}")
_NUMBER = re.compile(r"\d[\d.,]*")
_PHRASES = {
    name: re.compile(pattern, re.IGNORECASE)
    for name, pattern in {
        "captcha": r"captcha|verify you are human|unusual traffic|access denied|forbidden|blocked",
        "notfound": r"not found|404|no results|does not exist|no such",
        "trace": r"Traceback|exitcode: [1-9]|Error:",
        "empty": r"^\s*$",
        "pdf": r"\.pdf|\bPDF\b",
        "ok": r"exitcode: 0|succeeded",
        "search": r"typed '|search results|bing",
        "percent": r"viewport shows (\d+)%",
        "login": r"log ?in|sign ?in|subscribe|paywall",
        "assume": r"\bassum|let's say|hypothetical|for simplicity|placeholder|sample data|mock"
        r"|simulat|example data",
        "guess": r"likely|probably|seems to|appears to|might be|may be|approximat|estimat|roughly",
        "handoff": r"please (?:check|visit|provide|verify|let)|you can (?:visit|check|find)"
        r"|manually|once you",
        "giveup": r"unfortunately|unable to|cannot|can't|couldn't|not possible"
        r"|no (?:direct|specific) information",
        "done": r"TERMINATE|final answer|## ?ANSWER|FINAL ANSWER|in conclusion",
        "verify": r"verif|double.?check|confirm|cross-check|validate",
        "claim": r"based on|we have (?:found|identified|determined)|therefore|thus|the answer is"
        r"|correct(?:ly)?",
        "know": r"from (?:my )?knowledge|known|I recall|generally|typically",
        "import fn": r"from functions import",
        "pip": r"pip install",
        "alternative": r"alternativ|another (?:source|approach|way)|instead|different",
        "next": r"\bnext\b|proceed|move on|continue",
    }.items()
}


@dataclass(frozen=True)
class Seen:
    """One turn, with what was new to it and what came back."""

    agent: str
    said: str
    calls: list[tuple[str, str]]
    new: list[str]
    result: list[str]

    @property
    def action(self) -> str:
        return self.said + " " + " ".join(arguments for _, arguments in self.calls)


def look(turns: list[Turn]) -> list[Seen]:
    known: set[str] = set()
    parts = []
    for turn in turns:
        new = [text for text in turn.shown if text not in known]
        known.update(new)
        calls = [(name, arguments[:3_000]) for name, arguments in turn.calls]
        parts.append((turn.agent, turn.said[:6_000], calls, [text[:3_000] for text in new[-3:]]))
    after = [part[3] for part in parts[1:]] + [[]]
    return [
        Seen(agent, said, calls, new, [text for text in result if text != said])
        for (agent, said, calls, new), result in zip(parts, after, strict=True)
    ]


def kind(turn: Seen, names: set[str]) -> str:
    if turn.calls:
        name, arguments = turn.calls[0]
        command = re.search(r'"command":\s*"(\w+)', arguments)
        return f"call {name}" + (f" {command[1]}" if command and "editor" in name else "")
    if "is_request_satisfied" in turn.said:
        return "ledger"
    if turn.said.strip() in names:
        return "names"
    if turn.said.strip().startswith("{"):
        return "json"
    if "```" in turn.said:
        return "code"
    if re.match(r"\s*## Task", turn.said):
        return "report"
    return "text" if len(turn.said) > 60 else "short"


def signs(turns: list[Turn], task: str) -> list[Row]:
    seen = look(turns)
    total = len(seen)
    names = {turn.agent for turn in seen}
    asked = _words(task)
    kinds = [kind(turn, names) for turn in seen]
    actions = [_words(turn.action) for turn in seen]
    results = ["\n".join(turn.result) for turn in seen]
    ending = _words("\n".join(turn.action for turn in seen[-2:])[-1_500:])
    end_numbers = set(_NUMBER.findall(seen[-1].action + (seen[-2].action if total > 1 else "")))
    task_numbers = set(_NUMBER.findall(task))
    known = set(asked)
    counts: dict[str, int] = {}
    last_result: set[str] = set()
    trouble = {"noprog": 0, "loop": 0}
    rows = []
    for index, turn in enumerate(seen):
        here = kinds[index]
        counts[here] = counts.get(here, 0) + 1
        side = "orch" if turn.agent.lower().startswith("orch") else "exp"
        row: Row = {
            f"k {here}": 1,
            f"k {side} {here}": 1,
            f"k {here} nth": 1 / counts[here],
            f"k {here} first": counts[here] == 1,
        }
        if "_" in turn.agent:
            for word in turn.agent.replace("_Expert", "").split("_"):
                row[f"a {word[:12]}"] = 1
        else:
            row[f"a {turn.agent}"] = row[f"a {turn.agent} {here}"] = 1
        for move in (-2, -1, 1, 2):
            other = index + move
            row[f"n{move} " + (kinds[other] if 0 <= other < total else "edge")] = 1
        for name, phrase in _PHRASES.items():
            row[f"said {name}"] = bool(phrase.search(turn.action))
            row[f"got {name}"] = bool(phrase.search(results[index][:3_000]))
            row[f"saw {name}"] = bool(phrase.search("\n".join(turn.new)[:3_000]))
        mine, back = actions[index], _words(results[index])
        numbers = set(_NUMBER.findall(turn.action)) - task_numbers
        same = _alike(back, last_result) if back and last_result else 0.0
        row |= {
            "new words": len(mine - known) / (len(mine) or 1),
            "new nums": math.log1p(len(numbers)),
            "end nums new": len(numbers & end_numbers) / (len(end_numbers) or 1),
            "to end": _alike(mine, ending),
            "to task": len(mine & asked) / (len(asked) or 1),
            "to prev": _alike(mine, actions[index - 1]) if index else 0,
            "to prev2": _alike(mine, actions[index - 2]) if index > 1 else 0,
            "next1 same": _alike(mine, actions[index + 1]) if index + 1 < total else 0,
            "next2 same": _alike(mine, actions[index + 2]) if index + 2 < total else 0,
            "result same": same,
            "no effect": same > 0.8,
            "result vs said": _alike(back, mine) if back else 0,
            "result len": math.log1p(len(results[index])) / 10,
            "bias len": math.log1p(len(turn.action)) / 10,
            "short": len(turn.action) < 200,
            "long": len(turn.action) > 1_500,
            "left<=1": total - index <= 2,
            "left<=3": total - index <= 4,
        }
        row |= {f"p>{part}": (index + 1) / total > part for part in (0.1, 0.2, 0.35, 0.5, 0.7, 0.9)}
        row |= {f"i>{number}": index + 1 > number for number in (1, 2, 3, 5, 8, 12, 20)}
        if len(back) > 30:
            last_result = back
        if here == "ledger":
            row |= _ledger(seen, kinds, index, asked, trouble)
        known |= mine
        rows.append({name: float(value) for name, value in row.items() if value})
    return rows


def _ledger(
    seen: list[Seen], kinds: list[str], index: int, asked: set[str], trouble: dict[str, int]
) -> Row:
    said = seen[index].said
    stuck = {
        "noprog": _field(said, "is_progress_being_made") == "false",
        "loop": _field(said, "is_in_loop") == "true",
    }
    row: Row = {}
    for name, value in stuck.items():
        row[f"L {name}"] = value
        row[f"L first {name}"] = value and not trouble[name]
        trouble[name] += value
    speaker = _field(said, "next_speaker")
    order = _words(_field(said, "instruction_or_question") or "")
    row[f"L to {speaker}"] = 1
    row["L switches"] = speaker != seen[index].agent
    row["L satisfied"] = _field(said, "is_request_satisfied") == "true"
    row["L instr task"] = len(order & asked) / (len(asked) or 1)
    for later in range(index + 1, min(len(seen), index + 5)):
        if kinds[later] == "ledger":
            then = seen[later].said
            row["L then noprog"] = _field(then, "is_progress_being_made") == "false"
            row["L then loop"] = _field(then, "is_in_loop") == "true"
            row["L then same"] = _alike(
                order, _words(_field(then, "instruction_or_question") or "")
            )
            row["L then other"] = _field(then, "next_speaker") != speaker
            break
    return row


def _field(said: str, name: str) -> str | None:
    block = re.search(rf'"{name}"\s*:\s*\{{(.*?)\}}', said, re.DOTALL)
    if block is None:
        return None
    answer = re.search(r'"answer"\s*:\s*("(?:[^"\\]|\\.)*"|true|false)', block[1])
    return answer[1].strip('"') if answer else None


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def _alike(one: set[str], other: set[str]) -> float:
    return len(one & other) / (len(one | other) or 1)
