# Copyright (c) 2026 David Michael Indraputra

"""Compare the model calls a run recorded with the calls a gateway wrote down itself.

A call the gateway passed on that the run does not record was left out. A call the run says was
answered that the gateway never saw was invented. A call both saw is altered when the reply's
digest differs, or when the turn the run stored does not follow from the reply the gateway kept.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import Field

from ..foundations.contracts import StrictModel
from ..foundations.errors import AgentSdkError
from ..foundations.hashing import canonical_hash
from ..observability.model_gateway import GatewayEntry, is_generation
from .anthropic_messages.messages import turn_from_reply as turn_from_messages_reply
from .model_recording import ModelCallFailure, ModelTurnEnvelope, ModelTurnStore, response_body
from .openai_compatible.chat import turns_from_reply as turns_from_chat_reply

MAX_NAMED = 5
type Body = Callable[[str], Any | None]


class ModelCallComparison(StrictModel):
    """How a run's model calls and a gateway's agree, call by call."""

    run_id: str
    received: int = Field(ge=0)
    matched: int = Field(ge=0)
    left_out: list[str] = Field(default_factory=list)
    invented: list[str] = Field(default_factory=list)
    altered: list[str] = Field(default_factory=list)
    never_arrived: int = Field(default=0, ge=0)
    answered_but_recorded_failed: int = Field(default=0, ge=0)
    content_unchecked: int = Field(default=0, ge=0)

    @property
    def ok(self) -> bool:
        return not (self.left_out or self.invented or self.altered)

    @property
    def complete(self) -> bool:
        return self.ok and not (self.answered_but_recorded_failed or self.content_unchecked)

    @property
    def detail(self) -> str:
        parts = [f"{self.matched} of {self.received} call(s) the gateway passed on are recorded"]
        for label, found in (
            ("left out of the record", self.left_out),
            ("recorded but never seen by the gateway", self.invented),
            ("recorded with another reply than the gateway saw", self.altered),
        ):
            if found:
                named = "; ".join(found[:MAX_NAMED])
                more = f"; and {len(found) - MAX_NAMED} more" if len(found) > MAX_NAMED else ""
                parts.append(f"{len(found)} {label}: {named}{more}")
        for count, label in (
            (self.never_arrived, "failed call(s) never reached the gateway"),
            (
                self.answered_but_recorded_failed,
                "call(s) recorded as failed were answered in full",
            ),
            (self.content_unchecked, "reply text(s) could not be compared, only their digests"),
        ):
            if count:
                parts.append(f"{count} {label}")
        return ". ".join(parts)


@dataclass
class _Claim:
    turn: int
    request: str
    response: str | None
    envelope: ModelTurnEnvelope | None = None

    @property
    def label(self) -> str:
        return f"turn {self.turn} (request {self.request[:12]})"


@dataclass
class _Seen:
    call: int
    path: str
    request: str | None
    at_utc: str
    reply: GatewayEntry | None = None

    @property
    def label(self) -> str:
        ended = "no reply recorded"
        if self.reply is not None:
            status = "" if self.reply.status is None else f" {self.reply.status}"
            ended = f"{self.reply.outcome}{status}"
        return f"call {self.call} at {self.at_utc} ({ended}, request {(self.request or '')[:12]})"

    @property
    def answered(self) -> bool:
        return self.reply is not None and self.reply.outcome == "answered"


def compare_model_calls(
    run_id: str,
    envelopes: Sequence[ModelTurnEnvelope],
    failures: Sequence[ModelCallFailure],
    entries: Sequence[GatewayEntry],
    *,
    run_root: Path,
    body: Body,
    check_answers: bool = True,
) -> ModelCallComparison:
    waiting = _seen(entries)
    received = len(waiting)
    claims, invented = _claims(envelopes, failures)
    pairs: list[tuple[_Claim, _Seen]] = []
    altered: list[str] = []
    answered = [claim for claim in claims if claim.response is not None]
    left: list[_Claim] = []
    for claim in answered:
        found = _take(waiting, claim, exact=True)
        if found is None:
            left.append(claim)
        else:
            pairs.append((claim, found))
    for claim in left:
        if _take(waiting, claim, exact=False) is None:
            invented.append(claim.label)
        else:
            altered.append(claim.label)
    never_arrived = lost = unanswered = 0
    for claim in claims:
        if claim.response is not None:
            continue
        found = _take(waiting, claim, exact=False)
        if found is None:
            never_arrived += 1
        else:
            unanswered += 1
            lost += found.answered
    unchecked = 0
    store = ModelTurnStore(run_root, read_only=True)
    for claim, found in pairs:
        if claim.envelope is None:
            continue
        verdict = _content(claim.envelope, found, store, body) if check_answers else None
        if verdict is None:
            unchecked += 1
        elif not verdict:
            altered.append(f"{claim.label}: the stored turn does not follow from the reply")
    return ModelCallComparison(
        run_id=run_id,
        received=received,
        matched=len(pairs) + unanswered,
        left_out=[item.label for item in waiting],
        invented=invented,
        altered=altered,
        never_arrived=never_arrived,
        answered_but_recorded_failed=lost,
        content_unchecked=unchecked,
    )


def _claims(
    envelopes: Sequence[ModelTurnEnvelope], failures: Sequence[ModelCallFailure]
) -> tuple[list[_Claim], list[str]]:
    claims: list[_Claim] = []
    nameless: list[str] = []
    for envelope in envelopes:
        exchanges = envelope.wire_exchanges or []
        if not exchanges or exchanges[-1].response_sha256 is None:
            nameless.append(f"turn {envelope.turn} (names no answered request)")
        for position, item in enumerate(exchanges, start=1):
            last = position == len(exchanges)
            claims.append(
                _Claim(
                    envelope.turn,
                    item.request_sha256,
                    item.response_sha256,
                    envelope if last and item.response_sha256 is not None else None,
                )
            )
    for failure in failures:
        claims.extend(
            _Claim(failure.turn, item.request_sha256, item.response_sha256)
            for item in failure.wire_exchanges or []
        )
    return claims, nameless


def _seen(entries: Sequence[GatewayEntry]) -> list[_Seen]:
    calls: dict[int, _Seen] = {}
    for entry in entries:
        if entry.kind == "request":
            calls[entry.call] = _Seen(entry.call, entry.path, entry.body_sha256, entry.at_utc)
        elif entry.call in calls:
            calls[entry.call].reply = entry
    return [item for item in calls.values() if is_generation(item.path)]


def _take(waiting: list[_Seen], claim: _Claim, *, exact: bool) -> _Seen | None:
    same = [item for item in waiting if item.request == claim.request]
    if exact:
        same = [item for item in same if item.reply and item.reply.body_sha256 == claim.response]
    elif claim.response is None:
        same.sort(key=lambda item: item.answered)
    if not same:
        return None
    waiting.remove(same[0])
    return same[0]


def _content(
    envelope: ModelTurnEnvelope, seen: _Seen, store: ModelTurnStore, body: Body
) -> bool | None:
    """Whether the stored turn is one the gateway's reply gives; None when it cannot be told."""

    assert seen.reply is not None and seen.reply.body_sha256 is not None
    if envelope.redaction_sha256 is not None or not store.has(envelope.response_sha256):
        return None
    reply = body(seen.reply.body_sha256)
    if reply is None:
        return None
    try:
        recorded = canonical_hash(store.get(envelope.response_sha256)["turn"])
    except (ValueError, KeyError):
        return False
    path = seen.path.partition("?")[0].rstrip("/")
    try:
        turns = (
            [turn_from_messages_reply(reply)]
            if path.endswith("/messages")
            else turns_from_chat_reply(reply)
        )
    except (AgentSdkError, ValueError):
        return False
    return any(canonical_hash(response_body(turn)["turn"]) == recorded for turn in turns)
