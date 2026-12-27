# Copyright (c) 2026 David Michael Indraputra

"""Lay out, turn by turn, what a model said on the way to one tool call.

Following values finds where a number or a name was settled. A choice made in words, such as
"asynchronous" for "synchronous", holds neither. This module puts every turn up to a call side by
side: the values it was shown or stated, the sentences where it assumed something, chose something
or changed its mind, the decisions it declared and what it did. It names the turns to read first
and leaves the judgement to a person, or to a judge whose quote is checked against the record.

What a model said is the provider's report. It is a place to look, not proof of a cause; only
running the task again from a turn tests that, which ``turn_effects`` summarises.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import Field, ValidationError

from ..agent.model_recording import ModelTurnStore
from ..agent.model_replay import recorded_envelopes, recorded_prunes
from ..foundations.contracts import StrictModel
from ..foundations.proportions import wilson_interval
from ..tools.decision_declaration import DECLARE_DECISION_TOOL, DecisionDeclaration
from .assumption_extractors import _CUE
from .assumption_match import tokens
from .decision_origin import DecisionOrigin, ValueBasis, _arguments, _response, decision_origin
from .reasoning_trace import _SENTENCE, ReasoningState, _turn_reasoning, excerpt_of

MAX_REMARKS = 12
MAX_REMARK_CHARS = 300
MAX_STEPS = 60
_REVERSAL = re.compile(
    r"^(?:actually|wait|hmm|no,|oops)\b|\bon second thought|\bscratch that|\bnever ?mind"
    r"|\b(?:let me|i(?:'ll| will| should| need to)?) (?:reconsider|rethink|change my mind)"
    r"|\bchang(?:e|ed|ing) my mind|\bi was wrong|\bthat(?:'s| is| was) (?:wrong|not right)"
    r"|\binstead of what",
    re.IGNORECASE,
)
_WORD = re.compile(r"[^\W\d_][\w-]*")
_CHOICE = re.compile(
    r"\b(?:i(?:'ll| will)|let's|let me|so i|we(?:'ll| will)) (?:use|choose|pick|take|keep|treat)\b"
    r"|\b(?:decid(?:e|ed|ing) (?:to|on)|opt(?:ed|ing)? for|settl(?:e|ed|ing) on|go(?:ing)? with)\b",
    re.IGNORECASE,
)


class RemarkKind(StrEnum):
    ASSUMPTION = "assumption"
    CHANGE_OF_MIND = "change-of-mind"
    CHOICE = "choice"


class Remark(StrictModel):
    """A sentence of recorded reasoning where the model assumed, chose or changed its mind.
    ``shared_words`` are the words it has in common with the call being explained."""

    kind: RemarkKind
    text: str
    shared_words: list[str] = Field(default_factory=list)


class LayoutStep(StrictModel):
    turn: int = Field(ge=1)
    reasoning: ReasoningState
    excerpt: str | None = None
    text: str | None = None
    shown: list[str] = Field(default_factory=list)
    stated: list[str] = Field(default_factory=list)
    remarks: list[Remark] = Field(default_factory=list)
    remarks_omitted: int = Field(default=0, ge=0)
    declared: list[str] = Field(default_factory=list)
    actions: list[str] = Field(default_factory=list)


class TurnToRead(StrictModel):
    turn: int = Field(ge=1)
    why: str


class ReasoningLayout(StrictModel):
    """Every turn up to one call. ``read_first`` orders the turns that hold a sign of the choice:
    a stated value, then words shared with the call, then any other assumption or change."""

    run_id: str
    tool_call_id: str
    call_turn: int = Field(ge=1)
    steps: list[LayoutStep]
    steps_omitted: int = Field(default=0, ge=0)
    read_first: list[TurnToRead] = Field(default_factory=list)
    turns_without_reasoning: list[int] = Field(default_factory=list)
    summary: str


def reasoning_layout(
    run_root: Path, run_id: str, tool_call_id: str, *, include_text: bool = False
) -> ReasoningLayout | None:
    """The turns up to a recorded call side by side, or None when no recorded turn issued it."""

    origin = decision_origin(run_root, run_id, tool_call_id)
    if origin is None:
        return None
    store = ModelTurnStore(run_root, read_only=True)
    prunes = recorded_prunes(run_root, run_id)
    envelopes = sorted(recorded_envelopes(run_root, run_id), key=lambda item: item.turn)
    envelopes = [item for item in envelopes if item.turn <= origin.call_turn]
    responses = {item.turn: _response(store, item) for item in envelopes}
    call_words = _words(_arguments(responses[origin.call_turn], tool_call_id))
    steps = []
    for envelope in envelopes:
        reasoning = _turn_reasoning(store, envelope, True, prunes)
        readable = reasoning.state is ReasoningState.REPORTED and bool(reasoning.text)
        text = reasoning.text if readable else None
        remarks = _remarks(text or "", call_words)
        stated = _values(origin, envelope.turn, given=False)
        excerpt = None
        if text:
            excerpt = excerpt_of(text, [*stated, *(item.text for item in remarks)])[0]
        steps.append(
            LayoutStep(
                turn=envelope.turn,
                reasoning=reasoning.state,
                excerpt=excerpt,
                text=text if include_text else None,
                shown=_values(origin, envelope.turn, given=True),
                stated=stated,
                remarks=remarks[:MAX_REMARKS],
                remarks_omitted=max(0, len(remarks) - MAX_REMARKS),
                declared=_declared(responses[envelope.turn]),
                actions=_actions(responses[envelope.turn]),
            )
        )
    first = _read_first(steps)
    kept = _kept(steps, first)
    return ReasoningLayout(
        run_id=run_id,
        tool_call_id=tool_call_id,
        call_turn=origin.call_turn,
        steps=kept,
        steps_omitted=len(steps) - len(kept),
        read_first=first,
        turns_without_reasoning=origin.turns_without_reasoning,
        summary=_summary(origin, first),
    )


class TurnSuggestion(StrictModel):
    """A turn a judge pointed at. ``verified`` is true only when its quote is in the recorded
    reasoning of that turn; an unverified suggestion names no turn that should be believed."""

    turn: int
    quote: str
    reason: str
    verified: bool
    problem: str | None = None


def suggest_turn(
    run_root: Path,
    run_id: str,
    tool_call_id: str,
    judge: Callable[[ReasoningLayout], Mapping[str, Any]],
) -> TurnSuggestion:
    """Ask ``judge`` which turn made the choice, and check its quote against the record.

    The judge is given the layout with the full text of each turn and returns ``turn``, ``quote``
    and ``reason``. It suggests a place to look; its answer changes no ranking.
    """

    layout = reasoning_layout(run_root, run_id, tool_call_id, include_text=True)
    if layout is None:
        raise ValueError(f'Run "{run_id}" has no recorded turn that issued "{tool_call_id}".')
    answer = judge(layout)
    missing = sorted({"turn", "quote", "reason"} - set(answer))
    if missing:
        raise ValueError(f"The judge's answer lacks {missing}; it gave {sorted(answer)}.")
    turn, quote = int(answer["turn"]), str(answer["quote"])
    texts = {step.turn: " ".join((step.text or "").split()) for step in layout.steps}
    wanted = " ".join(quote.split())
    problem = None
    if turn not in texts:
        problem = f"Turn {turn} is not among the turns laid out: {sorted(texts)}."
    elif not wanted:
        problem = "The judge gave no quote."
    elif wanted not in texts[turn]:
        elsewhere = [number for number, text in texts.items() if wanted in text]
        found = f"; it is in turn(s) {elsewhere}" if elsewhere else ""
        problem = f"The quote is not in the recorded reasoning of turn {turn}{found}."
    return TurnSuggestion(
        turn=turn,
        quote=quote,
        reason=str(answer["reason"]),
        verified=problem is None,
        problem=problem,
    )


class TurnEffect(StrictModel):
    """How often the fault came back when the run was repeated from this turn."""

    turn: int = Field(ge=1)
    returned: int = Field(ge=0)
    trials: int = Field(ge=1)
    low: float
    high: float


class TurnEffects(StrictModel):
    """``deciding_turn`` is the latest turn from which the fault usually does not come back."""

    turns: list[TurnEffect]
    deciding_turn: int | None = None
    summary: str


def turn_effects(trials: Mapping[int, tuple[int, int]], *, usually: float = 0.5) -> TurnEffects:
    """Read repeated runs: turn -> (times the fault came back, times tried from that turn).

    Each trial keeps the record before the turn and lets the model decide again from it on, for
    example with ``CutPointModel``. A turn counts when the upper end of its 95% interval is below
    ``usually``. No such turn does not clear the turns: the model may simply choose the same way
    again, which points at what it was shown.
    """

    if not trials:
        raise ValueError("trials is empty: give at least one turn with its counts.")
    if not 0 < usually <= 1:
        raise ValueError(f"usually must be above 0 and at most 1, not {usually}.")
    found = []
    for turn, (returned, tried) in sorted(trials.items()):
        if tried < 1:
            raise ValueError(f"Turn {turn} was tried {tried} times; it needs at least one trial.")
        low, high = wilson_interval(returned, tried)
        found.append(TurnEffect(turn=turn, returned=returned, trials=tried, low=low, high=high))
    changed = [item for item in found if item.high < usually]
    if changed:
        last = changed[-1]
        return TurnEffects(
            turns=found,
            deciding_turn=last.turn,
            summary=f"Deciding again at turn {last.turn} brought the fault back {last.returned} of "
            f"{last.trials} times (at most {last.high:.0%} at 95%), and no later turn tried "
            "removes it as often, so that turn is where the fault was settled.",
        )
    return TurnEffects(
        turns=found,
        summary="No turn tried removes the fault reliably. Either there were too few trials, or "
        "the model decides the same way each time, which points at what it was shown.",
    )


def _values(origin: DecisionOrigin, turn: int, *, given: bool) -> list[str]:
    return [
        item.value
        for item in origin.values
        if item.turn == turn and (item.basis is ValueBasis.GIVEN) is given
    ]


def _remarks(text: str, call_words: set[str]) -> list[Remark]:
    found = []
    for piece in _SENTENCE.split(text):
        sentence = " ".join(piece.split())
        kind = _kind(sentence)
        if kind is not None:
            shared = [
                word
                for word in dict.fromkeys(_WORD.findall(sentence))
                if set(tokens(word)) & call_words
            ]
            found.append(Remark(kind=kind, text=sentence[:MAX_REMARK_CHARS], shared_words=shared))
    return found


def _kind(sentence: str) -> RemarkKind | None:
    if _REVERSAL.search(sentence):
        return RemarkKind.CHANGE_OF_MIND
    if _CUE.search(sentence):
        return RemarkKind.ASSUMPTION
    return RemarkKind.CHOICE if _CHOICE.search(sentence) else None


def _words(value: Any) -> set[str]:
    if isinstance(value, str):
        return set(tokens(value))
    if isinstance(value, dict):
        return set().union(*(_words(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(_words(item) for item in value))
    return set()


def _calls(response: Any) -> list[dict[str, Any]]:
    if not isinstance(response, dict):
        return []
    single = response.get("call")
    calls = [single] if isinstance(single, dict) else response.get("calls") or []
    return [item for item in calls if isinstance(item, dict)]


def _actions(response: Any) -> list[str]:
    calls = [f"{item.get('name')} ({item.get('id')})" for item in _calls(response)]
    if calls or not isinstance(response, dict):
        return calls
    return [str(response.get("type"))]


def _declared(response: Any) -> list[str]:
    found = []
    for item in _calls(response):
        if item.get("name") != DECLARE_DECISION_TOOL:
            continue
        try:
            decision = DecisionDeclaration.model_validate(item.get("arguments") or {})
        except ValidationError:
            found.append("a declaration that was not valid")
            continue
        settled = decision.conclusion
        found.append(f"{decision.id}: {settled.subject} = {settled.value}")
        found.extend(
            f"{decision.id} assumes {chosen.text}"
            + (f" (not {', '.join(chosen.alternatives)})" if chosen.alternatives else "")
            for chosen in decision.assumes
        )
    return found


def _read_first(steps: list[LayoutStep]) -> list[TurnToRead]:
    ranked: list[tuple[int, int, str]] = []
    for step in steps:
        shared = [item for item in step.remarks if item.shared_words]
        if step.stated and step.excerpt and any(value in step.excerpt for value in step.stated):
            ranked.append((0, step.turn, f"states {', '.join(step.stated[:3])} for the first time"))
        elif shared:
            words = ", ".join(shared[0].shared_words[:3])
            ranked.append((1, step.turn, f"{shared[0].kind.value} about {words}"))
        elif step.declared:
            ranked.append((1, step.turn, "declares a decision"))
        elif any(item.kind is not RemarkKind.CHOICE for item in step.remarks):
            item = next(item for item in step.remarks if item.kind is not RemarkKind.CHOICE)
            ranked.append((2, step.turn, f"{item.kind.value}: {item.text[:120]}"))
    return [TurnToRead(turn=turn, why=why) for _, turn, why in sorted(ranked)]


def _kept(steps: list[LayoutStep], first: list[TurnToRead]) -> list[LayoutStep]:
    if len(steps) <= MAX_STEPS:
        return steps
    wanted = [steps[-1].turn, *(item.turn for item in first)]
    wanted += [step.turn for step in reversed(steps)]
    keep = set(list(dict.fromkeys(wanted))[:MAX_STEPS])
    return [step for step in steps if step.turn in keep]


def _summary(origin: DecisionOrigin, first: list[TurnToRead]) -> str:
    text = f'Call "{origin.tool_call_id}" was issued at turn {origin.call_turn}. '
    if first:
        named = "; ".join(f"turn {item.turn} ({item.why})" for item in first[:3])
        text += f"Read first: {named}."
    else:
        text += "No recorded turn up to it states a value, an assumption or a change of mind."
    if origin.turns_without_reasoning:
        text += f" Turn(s) {origin.turns_without_reasoning} have no readable reasoning."
    return text + " What a model said is where to look, not proof of the cause."


__all__ = [
    "LayoutStep",
    "ReasoningLayout",
    "Remark",
    "RemarkKind",
    "TurnEffect",
    "TurnEffects",
    "TurnSuggestion",
    "TurnToRead",
    "reasoning_layout",
    "suggest_turn",
    "turn_effects",
]
