"""Rank the turns of a failed run by how much each looks like the ones people marked before.

A small linear ranker over what the records say of each turn. It is fitted on labelled runs and
calls no model. The four rules are among its inputs.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from benchmarks.trace_elephant.records import Turn
from benchmarks.trace_elephant.rules import ERROR, final_answer

Row = dict[str, float]
_HEDGE = re.compile(r"\bassum|likely|might|seems|appears|approximate|estimate|hypothetical", re.I)
_GIVE_UP = re.compile(
    r"unfortunately|cannot directly|unable to|manually|you can|does not provide|not possible", re.I
)
_CLAIM = re.compile(r"we have (?:found|identified)|based on the|therefore|confirmed|verified", re.I)
_ANSWER = re.compile(r"##\s*ANSWER|TERMINATE|final answer", re.I)
_WORD = re.compile(r"[^\W_]{4,}")
_COMMAND = re.compile(r'"command":\s*"(\w+)')
_VALUE = re.compile(r"[^\W_][\w.\-]*\d[\w.\-]*|\d{2,}")


@dataclass
class Ranker:
    weights: Row = field(default_factory=dict)

    def scores(self, rows: Sequence[Row]) -> list[float]:
        return [sum(self.weights.get(k, 0.0) * v for k, v in row.items()) for row in rows]

    def pick(self, rows: Sequence[Row]) -> int:
        scores = self.scores(rows)
        return scores.index(max(scores)) + 1


def features(turns: list[Turn], signals: dict[str, int | None], group: str) -> list[Row]:
    """What the records say of each turn, as numbers."""

    system = group.split("-")[0]
    names = {turn.agent for turn in turns}
    total = len(turns)
    seen_agents: set[str] = set()
    known: set[str] = set()
    seen_text: set[str] = set()
    errors = 0
    rows = []
    actions = [_action(turn) for turn in turns]
    ending = set(_WORD.findall((final_answer(turns) or turns[-1].said[-600:]).lower()))
    for index, turn in enumerate(turns):
        new = [text for text in turn.shown if text not in seen_text]
        seen_text.update(new)
        for text in new:
            known.update(_VALUE.findall(text))
        after = turns[index + 1].shown if index + 1 < total else []
        result = [text for text in after if text not in seen_text and text != turn.said]
        failed = any(ERROR.search(text[:4_000]) for text in result)
        action = " ".join(arguments for _, arguments in turn.calls)
        said = turn.said
        values = set(_VALUE.findall(said + action))
        ledger = _ledger(said)
        following = _ledger(turns[index + 1].said) if index + 1 < total else None
        words = set(_WORD.findall((said + action).lower()))
        same_later = actions[index + 1 :].count(actions[index]) if actions[index] else 0
        place = turn.number / total
        row: Row = {
            "place": place,
            "place squared": place * place,
            "log step": math.log(turn.number),
            "log step squared": math.log(turn.number) ** 2,
            "names a speaker": said.strip() in names and not turn.calls,
            "calls a tool": bool(turn.calls),
            "code": "```" in said,
            "first of agent": turn.agent not in seen_agents,
            "first": turn.number == 1,
            "last": turn.number == total,
            "hedges": bool(_HEDGE.search(said)),
            "gives up": bool(_GIVE_UP.search(said)),
            "claims": bool(_CLAIM.search(said)),
            "answers": bool(_ANSWER.search(said)),
            "length": math.log1p(len(said) + len(action)) / 10,
            "new values": math.log1p(len(values - known)),
            "result failed": failed,
            "first failure": failed and not errors,
            "shown an error": any(ERROR.search(text[:4_000]) for text in new),
            "ledger": ledger is not None,
            "ledger stuck": bool(ledger and _flag(ledger, "is_in_loop")),
            "ledger no progress": bool(
                ledger and not _flag(ledger, "is_progress_being_made", True)
            ),
        }
        row |= {
            "turns left": math.log1p(total - turn.number),
            "repeated later": math.log1p(same_later),
            "repeats earlier": bool(actions[index]) and actions[index] in actions[:index],
            "shares the ending": len(words & ending) / (len(ending) or 1),
            "result length": math.log1p(sum(len(text) for text in result)) / 10,
            "failures so far": math.log1p(errors),
            "next agent differs": index + 1 < total and turns[index + 1].agent != turn.agent,
            "then no progress": bool(
                following and not _flag(following, "is_progress_being_made", True)
            ),
            "then stuck": bool(following and _flag(following, "is_in_loop")),
            "empty": not said.strip() and not turn.calls,
        }
        for name, arguments in turn.calls:
            row[f"tool {name}"] = True
            command = _COMMAND.search(arguments)
            if command:
                row[f"command {command[1]}"] = True
        for name, at in signals.items():
            if at is not None:
                row[f"{name} here"] = turn.number == at
                row[f"{name} next"] = turn.number == at - 1
                row[f"{name} before"] = turn.number == at + 1
                row[f"{name} past"] = turn.number > at
        rows.append(
            {name: float(value) for name, value in row.items() if value}
            | {f"{system}: {name}": float(value) for name, value in row.items() if value}
        )
        seen_agents.add(turn.agent)
        known |= values
        errors += failed
    return rows


def fit(runs: Sequence[tuple[Sequence[Row], int]], penalty: float, rounds: int = 150) -> Ranker:
    """Weights that make the marked turn the most likely of its run, kept small by ``penalty``."""

    weights: Row = {}
    memory: Row = {}
    for _ in range(rounds):
        slope: Row = {name: -penalty * value for name, value in weights.items()}
        for rows, marked in runs:
            scores = Ranker(weights).scores(rows)
            top = max(scores)
            shares = [math.exp(score - top) for score in scores]
            total = sum(shares)
            for index, (row, share) in enumerate(zip(rows, shares, strict=True), 1):
                gap = (index == marked) - share / total
                for name, value in row.items():
                    slope[name] = slope.get(name, 0.0) + gap * value
        for name, value in slope.items():
            memory[name] = memory.get(name, 0.0) + value * value
            step = 0.3 * value / math.sqrt(memory[name] + 1e-9)
            weights[name] = weights.get(name, 0.0) + step
    return Ranker(weights)


def _action(turn: Turn) -> str:
    text = " ".join(name + arguments for name, arguments in turn.calls) or turn.said
    return " ".join(text.split()).lower()


def _ledger(said: str) -> dict[str, object] | None:
    if '"is_request_satisfied"' not in said:
        return None
    try:
        found = json.loads(said[said.index("{") : said.rindex("}") + 1])
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def _flag(ledger: dict[str, object], name: str, default: bool = False) -> bool:
    item = ledger.get(name)
    return bool(item.get("answer", default)) if isinstance(item, dict) else default
