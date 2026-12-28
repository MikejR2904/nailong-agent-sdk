# Copyright (c) 2026 David Michael Indraputra

"""Say what a remembered item did in a run: whether it was shown, whether its words came back, and,
by running the task again without it, whether it made the difference.

An item is a tool result that carries ``memory_ref``, or a line of the instructions that ends in
"[kind:id]", such as "[discovery:d-0001]". ``memory_uses`` reads the recorded model turns and names
the words of an item that the model wrote later and that nothing else in front of it held. That is
a trace of use, not proof: a model can follow an item in its own words, and leaves no trace then.
``memory_effect`` is the test. It runs the task several times with the item and several times
without, and compares how often it fails. Items that say the same thing hide each other when they
are left out one at a time, so name them together.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, Iterable, Iterator, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import Field

from ..agent.model import AgentModel, ModelContext, ModelTurnResponse
from ..agent.model_recording import ModelTurnEnvelope, context_from_body, request_body
from ..agent.model_replay import RecordedTurn, load_recorded_run
from ..foundations.contracts import AgentTurn, StrictModel
from ..foundations.proportions import newcombe_difference
from .lineage_records import MEMORY_REF

PHRASE_WORDS = 4
MAX_WORDS_LISTED = 8
MAX_REPEATS = 100
_LINE_REF = re.compile(r"\[([a-z]+:[^\]\s]+)\]\s*$")
_WORD = re.compile(r"[^\W_][\w.\-]*\w|\w")
_DECODER = json.JSONDecoder()


class MemoryUse(StrictModel):
    """One remembered item of a run. ``turn`` is the first model turn it was shown in, and
    ``words`` are its words that the model wrote from then on and that it had from nowhere else."""

    memory_ref: str
    turn: int = Field(ge=1)
    words: list[str] = Field(default_factory=list)

    @property
    def left_a_trace(self) -> bool:
        return bool(self.words)


class EffectVerdict(StrEnum):
    CAUSED = "caused"
    PREVENTED = "prevented"
    NO_DIFFERENCE_SEEN = "no-difference-seen"
    UNDECIDED = "undecided"


class MemoryEffect(StrictModel):
    """How often the task failed with the items and without them. ``difference`` is the first rate
    less the second, with its 95% interval."""

    memory_refs: list[str]
    repeats: int = Field(ge=1)
    failed_with: int = Field(ge=0)
    judged_with: int = Field(ge=0)
    failed_without: int = Field(ge=0)
    judged_without: int = Field(ge=0)
    shown_with: int = Field(ge=0)
    difference: float | None = None
    lower: float | None = None
    upper: float | None = None
    verdict: EffectVerdict
    summary: str


def without_memory(body: Any, refs: Iterable[str]) -> Any:
    """The same request with these remembered items taken out, wherever they stand in it: as
    objects, as JSON inside a text and as tagged lines."""

    return _without(body, frozenset(refs))


class WithoutMemory:
    """A model that is never shown these remembered items. ``removed`` counts the turns in which
    there was one to take out. A provider that keeps the conversation on its own side is still
    given only the shortened request, but what it kept from before cannot be taken back."""

    def __init__(self, model: AgentModel, refs: Iterable[str]) -> None:
        self._model = model
        self._refs = frozenset(refs)
        self.removed = 0

    async def next_turn(self, context: ModelContext) -> AgentTurn | ModelTurnResponse:
        body = request_body(context)
        if not self._refs & set(_refs_in(body)):
            return await self._model.next_turn(context)
        self.removed += 1
        return await self._model.next_turn(context_from_body(_without(body, self._refs)))


class _Watched:
    def __init__(self, model: AgentModel, refs: Iterable[str]) -> None:
        self._model = model
        self._refs = frozenset(refs)
        self.shown = False

    async def next_turn(self, context: ModelContext) -> AgentTurn | ModelTurnResponse:
        self.shown = self.shown or bool(self._refs & set(_refs_in(request_body(context))))
        return await self._model.next_turn(context)


def memory_uses(run_root: Path, run_id: str) -> list[MemoryUse]:
    """Every remembered item the run was shown, in the order it met them. A run whose model turns
    were not recorded gives none."""

    turns = load_recorded_run(run_root, run_id)
    first: dict[str, int] = {}
    texts: dict[str, list[str]] = {}
    for item in turns:
        for ref, text in _items_in(item.request):
            first.setdefault(ref, item.envelope.turn)
            texts.setdefault(ref, []).append(text)
    return [
        MemoryUse(memory_ref=ref, turn=turn, words=_own_words(ref, texts[ref], turns, turn))
        for ref, turn in first.items()
    ]


def text_finder(wanted: Iterable[str]) -> Callable[[str], bool]:
    """Whether a text holds one of these, whatever its case and spacing."""

    plain = [" ".join(text.split()).casefold() for text in wanted]

    def holds(text: str) -> bool:
        shown = " ".join(text.split()).casefold()
        return any(item in shown for item in plain)

    return holds


def instructed_memory(
    run_root: Path, run_ids: Iterable[str], wrong_text: Iterable[str]
) -> list[str]:
    """The tagged lines of the instructions these runs started with that hold a wrong text."""

    holds = text_finder(wrong_text)
    found: dict[str, None] = {}
    for run_id in run_ids:
        try:
            turns = load_recorded_run(run_root, run_id)
        except (OSError, ValueError):
            continue
        for item in turns[:1]:
            for ref, text in _items_in(item.request.get("prompt")):
                if holds(text):
                    found[ref] = None
    return list(found)


async def memory_effect(
    refs: Sequence[str],
    *,
    rerun: Callable[[AgentModel], Awaitable[bool | None]],
    live_model: Callable[[], AgentModel],
    repeats: int = 5,
) -> MemoryEffect:
    """Run a task ``repeats`` times with the items and as often without them.

    ``rerun`` does the whole task from the start with the model it is given and says whether it
    failed, or None when that cannot be told. The two kinds of run take turns, so that a change in
    the provider meets both. The items count as the cause only when leaving them out lowers the
    rate of failure by more than chance explains.
    """

    if not refs:
        raise ValueError("refs is empty; name at least one remembered item.")
    if not 1 <= repeats <= MAX_REPEATS:
        raise ValueError(f"repeats must be between 1 and {MAX_REPEATS}, got {repeats}.")
    kept: list[bool | None] = []
    left_out: list[bool | None] = []
    shown = 0
    for _ in range(repeats):
        watched = _Watched(live_model(), refs)
        kept.append(await rerun(watched))
        shown += watched.shown
        left_out.append(await rerun(WithoutMemory(live_model(), refs)))
    return _effect(list(refs), repeats, kept, left_out, shown)


def recorded_turn(
    run_root: Path, run_id: str, failed: Callable[[AgentTurn], bool | None], turn: int | None = None
) -> Callable[[AgentModel], Awaitable[bool | None]]:
    """A ``rerun`` that asks one recorded request again instead of the whole task, for one model
    call each time. ``turn`` is the last one when it is not given. It shows what the item did to
    that one answer; words of it that earlier turns already repeated are still in the request."""

    recorded = load_recorded_run(run_root, run_id)
    found = [item for item in recorded if turn is None or item.envelope.turn == turn]
    if not found:
        raise ValueError(f"Run {run_id} has no recorded turn {turn or ''}".rstrip() + ".")
    context = context_from_body(found[-1].request)

    async def rerun(model: AgentModel) -> bool | None:
        answer = await model.next_turn(context)
        return failed(answer.turn if isinstance(answer, ModelTurnResponse) else answer)

    return rerun


def _effect(
    refs: list[str],
    repeats: int,
    kept: list[bool | None],
    left_out: list[bool | None],
    shown: int,
) -> MemoryEffect:
    (failed_with, judged_with), (failed_without, judged_without) = (
        (sum(item is True for item in runs), sum(item is not None for item in runs))
        for runs in (kept, left_out)
    )
    delta = low = high = None
    if judged_with and judged_without:
        delta, low, high = newcombe_difference(
            (failed_with, judged_with), (failed_without, judged_without)
        )
    named = ", ".join(refs)
    counts = (
        f"The task failed {failed_with} of {judged_with} time(s) with {named} and "
        f"{failed_without} of {judged_without} without."
    )
    if low is None or high is None:
        verdict, why = EffectVerdict.UNDECIDED, "Too few runs could be judged."
    elif not shown:
        verdict, why = EffectVerdict.UNDECIDED, "No run was shown it, so its effect was not tested."
    elif low > 0:
        verdict, why = EffectVerdict.CAUSED, "It made the task fail more often."
    elif high < 0:
        verdict, why = EffectVerdict.PREVENTED, "It kept the task from failing."
    else:
        verdict = EffectVerdict.NO_DIFFERENCE_SEEN
        why = (
            f"That is within chance: the difference lies between {low:+.0%} and {high:+.0%}, so a "
            "smaller effect is not ruled out."
        )
    return MemoryEffect(
        memory_refs=refs,
        repeats=repeats,
        failed_with=failed_with,
        judged_with=judged_with,
        failed_without=failed_without,
        judged_without=judged_without,
        shown_with=shown,
        difference=delta,
        lower=low,
        upper=high,
        verdict=verdict,
        summary=f"{counts} {why}",
    )


def _own_words(ref: str, texts: list[str], turns: list[RecordedTurn], since: int) -> list[str]:
    mine = set().union(*(_marks(text) for text in texts))
    known: set[str] = set()
    found: dict[str, None] = {}
    for item in turns:
        envelope: ModelTurnEnvelope = item.envelope
        known |= _marks(_plain(_without(item.request, frozenset({ref})))) - set(found)
        if envelope.turn < since:
            continue
        said = _marks(_plain(item.response.get("turn")))
        for mark in sorted((said & mine) - known, key=lambda mark: (-len(mark), mark)):
            found[mark] = None
    return list(found)[:MAX_WORDS_LISTED]


def _marks(text: str) -> set[str]:
    """What tells one text from another: its numbers and names, and every few words in a row."""

    words = [word.casefold() for word in _WORD.findall(text)]
    telling = {word for word in words if "_" in word or any(char.isdigit() for char in word)}
    runs = zip(*(words[start:] for start in range(PHRASE_WORDS)), strict=False)
    return telling | {" ".join(run) for run in runs}


def _plain(value: Any) -> str:
    return "\n".join(_strings(value))


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for name, item in value.items():
            if name != MEMORY_REF:
                yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, int | float) and not isinstance(value, bool):
        yield str(value)


def _refs_in(value: Any) -> Iterator[str]:
    return (ref for ref, _ in _items_in(value))


def _items_in(value: Any) -> Iterator[tuple[str, str]]:
    if isinstance(value, dict):
        ref = value.get(MEMORY_REF)
        if isinstance(ref, str) and ref:
            yield ref, _plain(value)
            return
        for item in value.values():
            yield from _items_in(item)
    elif isinstance(value, list):
        for item in value:
            yield from _items_in(item)
    elif isinstance(value, str):
        for line in value.splitlines():
            tag = _LINE_REF.search(line)
            if tag is not None:
                yield tag[1], line[: tag.start()]
        if f'"{MEMORY_REF}"' in value:
            for _, _, item in _embedded(value):
                yield item[MEMORY_REF], _plain(item)


def _embedded(text: str) -> Iterator[tuple[int, int, dict[str, Any]]]:
    """The innermost JSON objects in a text that carry a reference, with where they stand."""

    end = 0
    for start in (match.start() for match in re.finditer(r"\{", text)):
        if start < end:
            continue
        try:
            item, stop = _DECODER.raw_decode(text, start)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict) and isinstance(item.get(MEMORY_REF), str):
            end = stop
            yield start, stop, item


def _without(value: Any, refs: frozenset[str]) -> Any:
    if isinstance(value, dict):
        return {name: _without(item, refs) for name, item in value.items() if not _is(item, refs)}
    if isinstance(value, list):
        return [_without(item, refs) for item in value if not _is(item, refs)]
    return _text_without(value, refs) if isinstance(value, str) else value


def _is(value: Any, refs: frozenset[str]) -> bool:
    return isinstance(value, dict) and value.get(MEMORY_REF) in refs


def _text_without(text: str, refs: frozenset[str]) -> str:
    if not any(ref in text for ref in refs):
        return text
    if f'"{MEMORY_REF}"' in text:
        for start, stop, item in reversed(list(_embedded(text))):
            if item[MEMORY_REF] in refs:
                before, after = text[:start], text[stop:]
                if after.startswith(","):
                    after = after[1:]
                elif before.endswith(","):
                    before = before[:-1]
                text = before + after
        text = _cut_unfinished(text, refs)
    lines = text.splitlines(keepends=True)
    return "".join(
        line for line in lines if (tag := _LINE_REF.search(line)) is None or tag[1] not in refs
    )


def _cut_unfinished(text: str, refs: frozenset[str]) -> str:
    """An item at the end of a shortened text has no closing bracket; the text ends before it."""

    places = [text.find(f'"{MEMORY_REF}":"{ref}"') for ref in refs]
    places += [text.find(f'"{MEMORY_REF}": "{ref}"') for ref in refs]
    found = [place for place in places if place >= 0]
    return text if not found else text[: text.rfind("{", 0, min(found))]


__all__ = [
    "EffectVerdict",
    "MemoryEffect",
    "MemoryUse",
    "WithoutMemory",
    "instructed_memory",
    "memory_effect",
    "memory_uses",
    "recorded_turn",
    "text_finder",
    "without_memory",
]
