# Copyright (c) 2026 David Michael Indraputra

"""Say where the values of one tool call were first stated: shown, reasoned or only in the call.

The turn that issued a bad call is often later than the turn that settled its values. This module
takes the values in a call's arguments and finds the first recorded turn that holds each one. It
judges nothing: a value stated early is a place to look, and recorded reasoning is the provider's
report, not proof of what made the model act.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import Field

from ..agent.model_recording import ModelTurnEnvelope, ModelTurnStore
from ..agent.model_replay import recorded_envelopes, recorded_prunes
from ..foundations.contracts import StrictModel
from .reasoning_trace import (
    ReasoningRef,
    ReasoningState,
    TextVenue,
    _turn_reasoning,
    excerpt_of,
)

MAX_VALUES = 50
_TOKEN = re.compile(r"[^\W_][\w.\-]*\w|\d")


class ValueBasis(StrEnum):
    GIVEN = "given"
    STATED_EARLIER = "stated-earlier"
    STATED_AT_CALL = "stated-at-call"
    NOT_IN_REASONING = "not-in-reasoning"
    UNKNOWN = "unknown"


class ValueOrigin(StrictModel):
    """One value of a call and the first recorded turn that holds it."""

    value: str
    basis: ValueBasis
    turn: int = Field(ge=1)
    venue: TextVenue


class DecisionOrigin(StrictModel):
    """Where the values of a call began.

    ``turn`` is the earliest turn in which the model stated a value it had not been shown, and
    ``reasoning`` is what it said there. ``settled`` is false when a turn up to the call has no
    readable reasoning, since a value may have been stated in it.
    """

    run_id: str
    tool_call_id: str
    call_turn: int = Field(ge=1)
    turn: int | None = None
    settled: bool
    values: list[ValueOrigin] = Field(default_factory=list)
    values_omitted: int = Field(default=0, ge=0)
    turns_without_reasoning: list[int] = Field(default_factory=list)
    reasoning: ReasoningRef | None = None
    summary: str


def decision_origin(run_root: Path, run_id: str, tool_call_id: str) -> DecisionOrigin | None:
    """Where the values in a call's arguments were first stated, or None when its turn was not
    recorded. Values are the tokens that hold a digit or an underscore, such as numbers, file
    names and signal names; a call that is wrong in its words or by omission has none to follow.
    """

    if not (run_root / ".agent-audit-logs").is_dir():
        return None
    try:
        envelopes = sorted(recorded_envelopes(run_root, run_id), key=lambda item: item.turn)
        prunes = recorded_prunes(run_root, run_id)
    except (OSError, ValueError):
        return None
    store = ModelTurnStore(run_root, read_only=True)
    first: dict[str, tuple[int, TextVenue]] = {}
    unreasoned: list[int] = []
    texts: dict[int, tuple[str, str | None]] = {}
    for envelope in envelopes:
        _note(first, _tokens(_request(store, envelope)), envelope.turn, TextVenue.SHOWN)
        reasoning = _turn_reasoning(store, envelope, True, prunes)
        if reasoning.state is ReasoningState.REPORTED and reasoning.text:
            texts[envelope.turn] = (reasoning.text, reasoning.sha256)
            _note(first, _tokens(reasoning.text), envelope.turn, TextVenue.REASONED)
        else:
            unreasoned.append(envelope.turn)
        response = _response(store, envelope)
        _note(first, _tokens(response), envelope.turn, TextVenue.ANSWERED)
        arguments = _arguments(response, tool_call_id)
        if arguments is not None:
            return _origin(
                run_id, tool_call_id, envelope.turn, _tokens(arguments), first, unreasoned, texts
            )
    return None


def _origin(
    run_id: str,
    call_id: str,
    call_turn: int,
    wanted: set[str],
    first: dict[str, tuple[int, TextVenue]],
    unreasoned: list[int],
    texts: dict[int, tuple[str, str | None]],
) -> DecisionOrigin:
    values = [
        ValueOrigin(
            value=value,
            basis=_basis(*first[value], call_turn, bool(unreasoned)),
            turn=first[value][0],
            venue=first[value][1],
        )
        for value in wanted
    ]
    values.sort(key=lambda item: (item.basis is ValueBasis.GIVEN, item.turn, item.value))
    own = [item for item in values if item.basis is not ValueBasis.GIVEN]
    turn = own[0].turn if own else None
    reasoning = None
    if turn is not None and turn in texts:
        text, digest = texts[turn]
        excerpt, basis, truncated = excerpt_of(
            text, [item.value for item in own if item.turn == turn]
        )
        reasoning = ReasoningRef(
            turn=turn,
            state=ReasoningState.REPORTED,
            sha256=digest,
            chars=len(text),
            excerpt=excerpt,
            excerpt_basis=basis,
            truncated=truncated,
        )
    return DecisionOrigin(
        run_id=run_id,
        tool_call_id=call_id,
        call_turn=call_turn,
        turn=turn,
        settled=bool(values) and not unreasoned,
        values=values[:MAX_VALUES],
        values_omitted=max(0, len(values) - MAX_VALUES),
        turns_without_reasoning=list(unreasoned),
        reasoning=reasoning,
        summary=_summary(call_id, call_turn, values, own, unreasoned),
    )


def _basis(turn: int, venue: TextVenue, call_turn: int, gaps: bool) -> ValueBasis:
    if venue is TextVenue.SHOWN:
        return ValueBasis.GIVEN
    if turn < call_turn:
        return ValueBasis.STATED_EARLIER
    if venue is TextVenue.REASONED:
        return ValueBasis.STATED_AT_CALL
    return ValueBasis.UNKNOWN if gaps else ValueBasis.NOT_IN_REASONING


def _summary(
    call_id: str,
    call_turn: int,
    values: list[ValueOrigin],
    own: list[ValueOrigin],
    unreasoned: list[int],
) -> str:
    text = f'Call "{call_id}" was issued at turn {call_turn}. '
    if not values:
        return text + "Its arguments hold no number or name to follow back."
    gap = (
        f" Turn(s) {unreasoned} have no readable reasoning, so a value may have been stated there."
        if unreasoned
        else ""
    )
    if not own:
        return (
            f"{text}Every value in it was shown to the model first, so the choice between them, "
            f"and not a new value, is what to examine.{gap}"
        )
    named = ", ".join(f'"{item.value}"' for item in own[:3])
    text += f"The model introduced {len(own)} of its {len(values)} value(s) ({named})"
    earliest = own[0]
    if earliest.basis is ValueBasis.NOT_IN_REASONING:
        return f"{text}, and no recorded reasoning up to the call mentions them."
    if earliest.basis is ValueBasis.UNKNOWN:
        return f"{text}, seen first in the call itself.{gap}"
    silent = [item for item in own if item.basis is ValueBasis.NOT_IN_REASONING]
    also = f" {len(silent)} of them are in no recorded reasoning." if silent else ""
    return f"{text}, first at turn {earliest.turn} ({earliest.venue.value}).{also}{gap}"


def _note(
    first: dict[str, tuple[int, TextVenue]], found: Iterable[str], turn: int, venue: TextVenue
) -> None:
    for value in found:
        first.setdefault(value, (turn, venue))


def _tokens(value: Any) -> set[str]:
    if isinstance(value, str):
        return {
            token
            for token in _TOKEN.findall(value)
            if "_" in token or any(char.isdigit() for char in token)
        }
    if isinstance(value, bool) or value is None:
        return set()
    if isinstance(value, int | float):
        return {str(value)}
    if isinstance(value, dict):
        return set().union(*(_tokens(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(_tokens(item) for item in value))
    return set()


def _request(store: ModelTurnStore, envelope: ModelTurnEnvelope) -> Any:
    try:
        return store.get_request(envelope.request_manifest_sha256)
    except ValueError:
        return None


def _response(store: ModelTurnStore, envelope: ModelTurnEnvelope) -> Any:
    try:
        body = store.get(envelope.response_sha256)
    except ValueError:
        return None
    return body.get("turn") if isinstance(body, dict) else None


def _arguments(turn: Any, call_id: str) -> Any:
    if not isinstance(turn, dict):
        return None
    calls = [turn["call"]] if isinstance(turn.get("call"), dict) else turn.get("calls") or []
    for item in calls:
        if isinstance(item, dict) and item.get("id") == call_id:
            return item.get("arguments") or {}
    return None
