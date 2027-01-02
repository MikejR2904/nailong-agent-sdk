"""Compare what a tool result says with what was written down before.

An inquiry and an assumption are both settled by a figure or words that stand in the result of a
tool the agent ran. The comparison is arithmetic, or a search for whole words, and no judgement.
"""

from __future__ import annotations

import inspect
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from typing import Any, cast

from nailong_agent_sdk.starter import ToolEvent
from pydantic import BaseModel, Field

RESULTS_KEPT = 60
RESULT_CHARS = 100_000
NOT_A_RESULT = (
    "agent_",
    "assumption_",
    "discovery_",
    "inquiry_",
    "lesson_",
    "memory_",
    "notes_",
    "project_",
    "recall_",
)
NOT_RESULTS = frozenset({"todo_write", "use_skill", "wiki_read", "wiki_search", "wiki_write"})
_NO = re.compile(r"\b(?:no|not|never|without|0|zero)\s+$", re.IGNORECASE)
_WORD = re.compile(r"[a-z]{3,}")
_NUMBER = re.compile(r"[-+−]?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?")
_BEFORE = 12
_STEM = 4


class Bounds(BaseModel):
    """What a result must be: a figure between two others, or words that stand in it or not."""

    at_least: float | None = None
    at_most: float | None = None
    text: str = Field(default="", description="Exact words the result holds if this is it.")
    not_text: str = Field(default="", description="Exact words it holds if this is not it.")

    def bounds(self) -> dict[str, Any]:
        words = {"text": self.text.strip() or None, "not_text": self.not_text.strip() or None}
        found = {"at_least": self.at_least, "at_most": self.at_most, **words}
        return {name: value for name, value in found.items() if value is not None}


class Expected(Bounds):
    cause: str = Field(description="The id of an open cause, such as c1.")
    likely: float | None = Field(
        default=None, ge=0, le=1, description="How likely the result is to hold this, 0 to 1."
    )


class Results:
    """The tool results one agent has seen, to tell what it knew when it predicted."""

    def __init__(self) -> None:
        self.count = 0
        self._kept: deque[tuple[int, str, str]] = deque(maxlen=RESULTS_KEPT)
        self._began: dict[str | None, float] = {}
        self._took: dict[int, float] = {}

    def before_tool(self, event: ToolEvent) -> None:
        self._began[event.call_id] = time.monotonic()

    def timed(self, approve: Callable[[Any], Any] | None) -> Callable[[Any], Any] | None:
        """The same approver; the time a person takes to answer does not count as the check's."""

        if approve is None:
            return None

        async def ask(request: Any) -> Any:
            verdict = approve(request)
            if inspect.isawaitable(verdict):
                verdict = await cast(Awaitable[Any], verdict)
            self._began[request.call_id] = time.monotonic()
            return verdict

        return ask

    def after_tool(self, event: ToolEvent) -> None:
        began = self._began.pop(event.call_id, None)
        if event.tool.startswith(NOT_A_RESULT) or event.tool in NOT_RESULTS:
            return
        if event.result is None:
            return
        self.count += 1
        if began is not None:
            self._took[self.count] = time.monotonic() - began
        text = " ".join(" ".join(_strings(event.result.output)).split())
        self._kept.append((self.count, event.tool, text[:RESULT_CHARS]))

    def text(self, number: int) -> str:
        return next((text for kept, _, text in self._kept if kept == number), "")

    def seconds(self, after: int, until: int) -> float:
        """How long the tools ran that gave the results after one and up to another."""

        return sum(self._took.get(number, 0.0) for number in range(after + 1, until + 1))

    def holding(self, quote: str) -> list[tuple[int, str]]:
        return [(number, name) for number, name, text in self._kept if quote in text]


@dataclass(frozen=True)
class Reading:
    """A value and the words of a tool result it stands in."""

    words: str
    number: float | None
    whole: str
    tool: str
    known_before: bool
    seconds: float


def quoted(value: str, quote: str, results: Results, seen: int) -> Reading:
    """The value in a result that came after the first ``seen`` ones, or why it does not count."""

    words = " ".join(quote.split())
    found = results.holding(words) if words else []
    after = [name for number, name in found if number > seen]
    if not after:
        raise ValueError(
            "The quote must be copied from the result of a tool you ran after the prediction. "
            + (
                "This one is only in an earlier result."
                if found
                else "No result holds these words. Run the check yourself; the answer of "
                "another agent and your own notes do not count."
            )
        )
    number = _number(value)
    if value.strip() not in words and (
        number is None or number not in {_number(item) for item in _NUMBER.findall(words)}
    ):
        raise ValueError(f'The value "{value}" does not stand in the quote.')
    last = found[-1][0]
    return Reading(
        words,
        number,
        results.text(last),
        after[-1],
        len(after) < len(found),
        results.seconds(seen, last),
    )


def say_bounds(bounds: dict[str, Any]) -> str:
    return ", ".join(f"{name.replace('_', ' ')} {value}" for name, value in bounds.items())


def checked_bounds(name: str, item: Bounds) -> dict[str, Any]:
    bounds = item.bounds()
    if not bounds:
        raise ValueError(f"Give at_least, at_most or text for {name}.")
    if {"text", "not_text"} & set(bounds) and {"at_least", "at_most"} & set(bounds):
        raise ValueError(f"Give {name} either text or bounds, not both.")
    if {"at_least", "at_most"} <= set(bounds) and bounds["at_least"] > bounds["at_most"]:
        raise ValueError(f"For {name}, at_least is above at_most.")
    return bounds


def fits_bounds(bounds: dict[str, Any], number: float | None, result: str) -> bool | None:
    """Whether the result is what the cause would lead to; None when that cannot be told."""

    if {"text", "not_text"} & set(bounds):
        good, against = _holds(result, bounds.get("text")), _holds(result, bounds.get("not_text"))
        return None if good == against else good
    if number is None:
        raise ValueError("The prediction is a figure, so value must be a number.")
    return bounds.get("at_least", number) <= number <= bounds.get("at_most", number)


def _holds(result: str, words: str | None) -> bool:
    """Whether whole words stand in a result and are not taken back by a no before them."""

    if not words:
        return False
    text = r"\s+".join(re.escape(word) for word in words.split())
    found = re.finditer(rf"(?<!\w){text}(?!\w)", result, re.IGNORECASE)
    return any(
        not _NO.search(result[max(0, item.start() - _BEFORE) : item.start()]) for item in found
    )


def only_one_reading(
    expected: dict[str, dict[str, Any]],
    fits: dict[str, bool | None],
    read: Reading,
) -> None:
    """Refuse a quote with several figures when another one of them would decide otherwise."""

    if (number := read.number) is None:
        return
    for other in {_number(item) for item in _NUMBER.findall(read.words)} - {None, number}:
        if {
            cause: fits_bounds(bounds, other, read.whole) for cause, bounds in expected.items()
        } != fits:
            raise ValueError(
                f"The quote also holds {other:g}, which would decide otherwise than {number:g}. "
                "Quote only the words that say what your figure is, and the figure."
            )


def names_measure(measure: str, quote: str) -> bool:
    """Whether a quote with words in it has one of the measure's."""

    said = {word[:_STEM] for word in _WORD.findall(quote.lower())}
    return not said or bool(said & {word[:_STEM] for word in _WORD.findall(measure.lower())})


def _number(text: str) -> float | None:
    found = _NUMBER.search(text)
    return None if found is None else float(found[0].replace(",", "").replace("−", "-"))


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for name, item in value.items():
            yield str(name)
            yield from _strings(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _strings(item)
    elif value is not None:
        yield str(value)


__all__ = [
    "Bounds",
    "Expected",
    "Reading",
    "Results",
    "checked_bounds",
    "fits_bounds",
    "names_measure",
    "only_one_reading",
    "quoted",
    "say_bounds",
]
