# Copyright (c) 2026 David Michael Indraputra

"""Ask a rule before a call of another SDK runs. A rule that fails refuses the call."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ProposedCall:
    """A call another SDK is about to run. ``arguments`` are what the tool will receive."""

    run_id: str
    agent: str
    tool: str
    call_id: str
    arguments: dict[str, Any] = field(default_factory=dict)


type Gate = Callable[[ProposedCall], str | None]


class CallRefused(Exception):
    """Raised into the other SDK where raising is its only way to stop a call."""

    def __init__(self, call: ProposedCall, reason: str) -> None:
        super().__init__(f'Tool "{call.tool}" (call "{call.call_id}") was refused: {reason}')
        self.call = call
        self.reason = reason


def refusal_in(error: BaseException) -> CallRefused | None:
    """The refusal behind an error another SDK raised, which may have wrapped it."""

    current: BaseException | None = error
    while current is not None:
        if isinstance(current, CallRefused):
            return current
        current = current.__cause__
    return None


def every(*gates: Gate) -> Gate:
    """Refuse a call when any of the gates does, with the reason of the first that did."""

    def gate(call: ProposedCall) -> str | None:
        for item in gates:
            reason = item(call)
            if reason is not None:
                return reason
        return None

    return gate


def verdict_of(gate: Gate, call: ProposedCall) -> str | None:
    try:
        reason = gate(call)
    except Exception as error:
        return f"The rule could not decide: {type(error).__name__}: {error}"
    if reason is None:
        return None
    if not isinstance(reason, str):
        return f"The rule returned {type(reason).__name__} instead of a reason or None."
    return reason or "The rule gave no reason."
