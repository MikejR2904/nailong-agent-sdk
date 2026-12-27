# Copyright (c) 2026 David Michael Indraputra

"""Find the tool results a worker saw and its answer does not mention, for the check to look at.

Failed runs often held evidence against the mistake before it was made. A result counts as
mentioned when the answer repeats something particular to it, such as a number, a path or a name.
That is a comparison of words: it points the check at what to read and decides nothing.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Literal

from ..memory.context_projection import FileToolResultJournal

MAX_RESULTS = 8
MAX_EXCERPT_CHARS = 600
MIN_PLAIN_CHARS = 40
_TOKEN = re.compile(r"[A-Za-z0-9_][\w./\\:-]*\w|\d")
_ALARM = re.compile(
    r"\b(?:errors?|fail(?:s|ed|ures?)?|mismatch\w*|warnings?|violat\w+|exception|traceback|denied|"
    r"time(?:d )?out|not found|incorrect|invalid|unexpected|undefined|assert\w*)\b",
    re.IGNORECASE,
)
_NONE_WRONG = re.compile(
    r"\b(?:0|no|zero|without)\s+(?:errors?|failures?|fail(?:ed)?|warnings?|violations?)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class UnmentionedResult:
    """One result: ``why`` says the call failed, its text has a warning, or it was left out."""

    tool: str
    call_id: str
    arguments: str
    status: str
    why: Literal["failed", "warning", "left out"]
    excerpt: str

    def payload(self) -> dict[str, str]:
        return {
            "tool": self.tool,
            "arguments": self.arguments,
            "status": self.status,
            "why": self.why,
            "excerpt": self.excerpt,
        }


@dataclass(frozen=True)
class Unmentioned:
    """The results to show, and why any could not be read or did not fit."""

    results: tuple[UnmentionedResult, ...] = ()
    omitted: int = 0
    problem: str | None = None


def unmentioned_results(
    journal: FileToolResultJournal,
    run_id: str,
    answer: str,
    *,
    limit: int = MAX_RESULTS,
    max_chars: int = MAX_EXCERPT_CHARS,
) -> Unmentioned:
    """The results of one run its answer leaves out: failed calls first, then results with a
    warning in them, then the rest, each newest first. Only the last of several equal calls
    counts, so a test that failed and later passed is not listed."""

    if limit < 1:
        raise ValueError(f"limit must be at least 1, got {limit}.")
    last: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    for handle in journal.handles_of(run_id):
        record = journal.read(handle)
        call, result = record.get("call"), record.get("result")
        if isinstance(call, dict) and isinstance(result, dict):
            key = f"{call.get('name')} {_text(call.get('arguments'))}"
            last.pop(key, None)
            last[key] = (call, result)
    said = _tokens(answer)
    groups: dict[str, list[UnmentionedResult]] = {"failed": [], "warning": [], "left out": []}
    for call, result in reversed(last.values()):
        found = _examine(call, result, said, max_chars)
        if found is not None:
            groups[found.why].append(found)
    ordered = [item for group in groups.values() for item in group]
    return Unmentioned(tuple(ordered[:limit]), max(0, len(ordered) - limit))


def tools_used(journal: FileToolResultJournal, run_id: str) -> tuple[str, ...]:
    """The tools a run got a result from, each once."""

    names: dict[str, None] = {}
    for handle in journal.handles_of(run_id):
        record = journal.read(handle)
        call, result = record.get("call"), record.get("result")
        if isinstance(call, dict) and isinstance(result, dict):
            if result.get("status") == "succeeded":
                names[str(call.get("name"))] = None
    return tuple(names)


def _examine(
    call: dict[str, Any], result: dict[str, Any], said: set[str], max_chars: int
) -> UnmentionedResult | None:
    arguments = _text(call.get("arguments"))
    status = str(result.get("status"))
    text = _text(result.get("output")) if status == "succeeded" else _text(result.get("error"))
    why: Literal["failed", "warning", "left out"]
    lines = [line for line in text.splitlines() if _ALARM.search(_NONE_WRONG.sub("", line))]
    if status != "succeeded":
        why, telling = "failed", text
    elif lines:
        why, telling = "warning", "\n".join(lines)
    elif len(text) < MIN_PLAIN_CHARS:
        return None
    else:
        why, telling = "left out", text
    if (_tokens(telling) - _tokens(arguments)) & said:
        return None
    return UnmentionedResult(
        str(call.get("name")),
        str(call.get("id")),
        _cut(arguments, max_chars // 3),
        status,
        why,
        _cut(telling, max_chars),
    )


def _tokens(text: str) -> set[str]:
    """The particular words of a text: those with a digit, an underscore, a slash, a dot or a
    capital inside. Ordinary words say too little about which result is meant."""

    return {
        word.casefold()
        for word in _TOKEN.findall(text)
        if re.search(r"[\d_./\\]", word) or re.search(r"[a-z][A-Z]", word)
    }


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        parts = [f"{key}: {_text(item)}" for key, item in value.items() if item not in (None, "")]
        return "\n".join(parts)
    return "" if value is None else json.dumps(value, sort_keys=True, default=str)


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[:limit]}... ({len(text) - limit} more)"
