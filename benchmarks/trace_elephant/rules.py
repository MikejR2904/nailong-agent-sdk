"""What this SDK's records alone say about where a real failure began. No model is called.

Every rule reads the records written by ``records.py`` and never the label. A rule names a turn or
says nothing. ``ANSWER``: the first turn in which the model stated the final answer although
nothing shown to it held that text, found with the SDK's ``locate_text``. ``REPEAT``: the first
time an agent did something it later did again. ``FAILED``: the first turn whose call came back
with an error. ``EDIT``: the first change to a file of the project that is not a test or a script
made to reproduce the problem.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from benchmarks.trace_elephant.records import Turn
from nailong_agent_sdk.developer_tools import TextOriginVerdict, locate_text

ERROR = re.compile(
    r"Traceback \(most recent call last\)|exitcode: [1-9]|\bcaptcha\b|HTTP Error|\b40[34]\b"
    r"|Error:|not found|No such file|did not (?:appear|match)|failed to load",
    re.IGNORECASE,
)
_ANSWER = re.compile(r"##\s*ANSWER\s*\n+(.+?)(?:\n\s*\n|\n##|\Z)", re.DOTALL)
_EDIT = re.compile(r'"command":\s*"(?:str_replace|insert|create)"')
_FILE = re.compile(r'"path":\s*"([^"]+)"')
_ASIDE = re.compile(r"test|reproduc|debug|settings|/tmp|example", re.IGNORECASE)
_NAME_ONLY = 40


def acting(turns: list[Turn]) -> list[Turn]:
    """Without the turns that only name the next speaker."""

    names = {turn.agent for turn in turns}
    return [turn for turn in turns if turn.calls or turn.said.strip() not in names]


def final_answer(turns: list[Turn]) -> str | None:
    for turn in reversed(turns):
        found = _ANSWER.search(turn.said)
        if found:
            return " ".join(found[1].split())
    return None


def answer_origin(root: Path, run_id: str, turns: list[Turn]) -> int | None:
    answer = final_answer(turns)
    if answer is None:
        return None
    for needle in _needles(answer):
        origin = locate_text(root, run_id, needle)
        if origin.verdict is TextOriginVerdict.INTRODUCED_BY_MODEL and origin.first is not None:
            return origin.first.turn
    return None


def repeated(turns: list[Turn]) -> int | None:
    seen: dict[tuple[str, str], int] = {}
    for turn in acting(turns):
        key = (turn.agent, _action(turn))
        if key[1] and key in seen:
            return seen[key]
        seen.setdefault(key, turn.number)
    return None


def failed(turns: list[Turn]) -> int | None:
    for turn, after in zip(turns, turns[1:], strict=False):
        known = set(turn.shown)
        new = [text for text in after.shown if text not in known and text != turn.said]
        if (turn.calls or turn.said) and any(ERROR.search(text[:4_000]) for text in new):
            return turn.number
    return None


def edited(turns: list[Turn]) -> int | None:
    for turn in turns:
        for _name, arguments in turn.calls:
            path = _FILE.search(arguments)
            if (
                path
                and _EDIT.search(arguments)
                and not _ASIDE.search(path[1].replace("/testbed", ""))
            ):
                return turn.number
    return None


def signals(root: Path, run_id: str, turns: list[Turn]) -> dict[str, int | None]:
    return {
        "ANSWER": answer_origin(root, run_id, turns),
        "REPEAT": repeated(turns),
        "FAILED": failed(turns),
        "EDIT": edited(turns),
    }


def first_of(order: tuple[str, ...]) -> Callable[[dict[str, int | None]], int | None]:
    """The first rule in this order that names a turn."""

    return lambda found: next((found[name] for name in order if found[name] is not None), None)


def _action(turn: Turn) -> str:
    calls = " ".join(
        name + re.sub(r'"reasoning":\s*"(?:[^"\\]|\\.)*",?', "", arguments)
        for name, arguments in turn.calls
    )
    text = calls or turn.said
    return " ".join(text.split()).lower() if len(text) >= _NAME_ONLY or calls else ""


def _needles(answer: str) -> list[str]:
    """The answer itself, then its parts, longest first; short words say too little."""

    parts = [part.strip(" .*`\"'") for part in re.split(r"[,;\n]| and ", answer)]
    numbers = re.findall(r"\d[\d.,]*\d|\d{2,}", answer)
    wanted = [answer.strip(" .*`\"'"), *sorted(parts, key=len, reverse=True), *numbers]
    return [text for text in dict.fromkeys(wanted) if len(text) >= 2][:6]
