# Copyright (c) 2026 David Michael Indraputra

"""Record which run handed work to an agent run, whose answers it was given and what it returned.

The receiving run writes the record into its own event stream, with digests of the message and the
answer. The sending run records its call and the result on its own, so the two sides can be
compared afterwards by ``developer_tools.agent_handoffs``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from ..foundations.hashing import sha256_hex
from ..observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from ..observability.telemetry_store import TelemetryStore
from .tools import CURRENT_CALL

HANDOFF_RECEIVED_EVENT = "agent.handoff-received"
HANDOFF_RETURNED_EVENT = "agent.handoff-returned"


@dataclass(frozen=True)
class AnswerSource:
    """An earlier run whose answer was put into the message another agent receives."""

    label: str
    run_id: str | None
    answer: str

    def payload(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "run_id": self.run_id,
            "answer_sha256": sha256_hex(self.answer),
        }


_SOURCES: ContextVar[tuple[AnswerSource, ...]] = ContextVar("nailong_answer_sources", default=())


_STARTED: ContextVar[Callable[[str], None] | None] = ContextVar("nailong_run_started", default=None)


@contextmanager
def answers_given(
    sources: Sequence[AnswerSource], *, started: Callable[[str], None] | None = None
) -> Iterator[None]:
    """Name the earlier answers the next agent run started inside this block is given, and tell
    ``started`` the id of that run as it begins."""

    token = _SOURCES.set(tuple(sources))
    listener = _STARTED.set(started)
    try:
        yield
    finally:
        _STARTED.reset(listener)
        _SOURCES.reset(token)


_WATCHERS: ContextVar[tuple[Callable[[str], None], ...]] = ContextVar(
    "nailong_run_watchers", default=()
)


@contextmanager
def when_run_starts(watcher: Callable[[str], None]) -> Iterator[None]:
    """Tell ``watcher`` the id of the next agent run started inside this block, as it begins. Runs
    that run starts in turn are not reported."""

    token = _WATCHERS.set((*_WATCHERS.get(), watcher))
    try:
        yield
    finally:
        _WATCHERS.reset(token)


@dataclass(frozen=True)
class HandoffRecord:
    """The handoff that started one run, or nothing when no agent handed it the work."""

    telemetry: TelemetryStore
    run_id: str
    agent: str
    sender: dict[str, Any] | None
    sources: tuple[AnswerSource, ...]

    @classmethod
    def begin(
        cls, telemetry: TelemetryStore, run_id: str, agent: str, message: str
    ) -> HandoffRecord:
        call = CURRENT_CALL.get()
        sender = (
            {
                "sender_agent": call.agent_identity,
                "sender_run_id": call.task.id,
                "sender_tool_call_id": call.call.id,
                "sender_tool": call.call.name,
            }
            if call is not None
            else None
        )
        record = cls(telemetry, run_id, agent, sender, _SOURCES.get())
        _SOURCES.set(())
        started = _STARTED.get()
        _STARTED.set(None)
        watchers = _WATCHERS.get()
        _WATCHERS.set(())
        for watcher in (*([started] if started is not None else []), *watchers):
            watcher(run_id)
        if record.linked:
            record._emit(
                HANDOFF_RECEIVED_EVENT,
                "received",
                {
                    "message_sha256": sha256_hex(message),
                    "message_chars": len(message),
                    "sources": [item.payload() for item in record.sources],
                },
            )
        return record

    @property
    def linked(self) -> bool:
        return self.sender is not None or bool(self.sources)

    def finish(self, status: str, answer: str) -> None:
        self._emit(
            HANDOFF_RETURNED_EVENT,
            status,
            {"answer_sha256": sha256_hex(answer), "answer_chars": len(answer)},
        )

    def _emit(self, event_type: str, status: str, payload: dict[str, Any]) -> None:
        self.telemetry.emit(
            event_type,
            TelemetryContext(run_id=self.run_id, task_id=self.run_id, agent_id=self.agent),
            actor=TelemetryActor(kind="agent", identifier=self.agent, role="receiver"),
            authority=TelemetryAuthority.SYSTEM,
            status=status,
            payload={"receiver_agent": self.agent, **(self.sender or {}), **payload},
        )
