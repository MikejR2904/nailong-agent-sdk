# Copyright (c) 2026 David Michael Indraputra

"""List the work agents handed to each other and check both sides of each handoff.

The receiving run records what it was asked and what it answered, as digests. The sending run
records its own call and the result it got. A check passes when the two agree, fails when they
differ and stays unknown when one side holds nothing to compare.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from pydantic import Field

from ..agent.verification import VerificationStatus
from ..foundations.contracts import StrictModel
from ..foundations.hashing import sha256_hex
from ..memory.context_projection import FileToolResultJournal
from ..observability.audit_log import AuditTranscriptStore
from ..observability.telemetry_store import TelemetryStore

RECEIVED_EVENT = "agent.handoff-received"
RETURNED_EVENT = "agent.handoff-returned"


class AnswerSourceRef(StrictModel):
    """An earlier run whose answer the receiving agent was given with its task."""

    label: str
    run_id: str | None = None
    answer_sha256: str
    inferred: bool = False
    answer_check: VerificationStatus = VerificationStatus.UNKNOWN


class AgentHandoff(StrictModel):
    """One piece of work given to an agent run, by which call, and what came back."""

    receiver_agent: str
    receiver_run_id: str
    sender_agent: str | None = None
    sender_run_id: str | None = None
    sender_tool: str | None = None
    sender_tool_call_id: str | None = None
    sender_argument: str = "task"
    message_sha256: str
    message_chars: int = Field(ge=0)
    answer_sha256: str | None = None
    answer_status: str | None = None
    sources: list[AnswerSourceRef] = Field(default_factory=list)
    message_check: VerificationStatus = VerificationStatus.UNKNOWN
    answer_check: VerificationStatus = VerificationStatus.UNKNOWN


class RunText:
    """The task text a run received and the final answer it gave, read from its audit ledger."""

    def __init__(self, run_root: Path) -> None:
        self._root = run_root
        self._known: dict[str, tuple[str | None, str | None]] = {}

    def task(self, run_id: str) -> str | None:
        return self._read(run_id)[0]

    def answer(self, run_id: str) -> str | None:
        return self._read(run_id)[1]

    def _read(self, run_id: str) -> tuple[str | None, str | None]:
        if run_id not in self._known:
            self._known[run_id] = self._scan(run_id)
        return self._known[run_id]

    def _scan(self, run_id: str) -> tuple[str | None, str | None]:
        if not (self._root / ".agent-audit-logs").is_dir():
            return None, None
        task: str | None = None
        answer: str | None = None
        audit = AuditTranscriptStore(self._root, read_only=True)
        try:
            for entry in audit.iter_entries(run_id):
                if entry.event_type == "task-received":
                    given = entry.payload.get("task_instructions")
                    task = given if isinstance(given, str) else None
                elif entry.event_type == "model-turn":
                    turn = entry.payload.get("turn")
                    if isinstance(turn, dict) and turn.get("type") == "final":
                        answer = _answer_text(turn.get("output"))
                elif entry.event_type == "agent-answer":
                    answer = _answer_text(entry.payload)
        except (OSError, ValueError):
            return task, answer
        finally:
            audit.close()
        return task, answer


def agent_handoffs(run_root: Path, run_ids: Sequence[str] | None = None) -> list[AgentHandoff]:
    """Every recorded handoff whose sender or receiver is one of ``run_ids``, or all of them.

    Both sides of each one are compared, which reads the sender's calls and the ledgers of the
    runs whose answers were passed on.
    """

    root = run_root.resolve()
    texts = RunText(root)
    return [_checked(root, texts, item) for item in recorded_handoffs(root, run_ids)]


def recorded_handoffs(run_root: Path, run_ids: Sequence[str] | None = None) -> list[AgentHandoff]:
    """The same handoffs as the receiving runs recorded them, with every check left unknown."""

    root = run_root.resolve()
    if not (root / ".agent-telemetry" / "telemetry.sqlite3").is_file():
        return []
    wanted = set(run_ids) if run_ids is not None else None
    found: list[AgentHandoff] = []
    telemetry = TelemetryStore(root, read_only=True)
    try:
        for run_id in telemetry.run_ids_for_event(RECEIVED_EVENT):
            events = telemetry.iter_events(run_id, event_types={RECEIVED_EVENT, RETURNED_EVENT})
            handoff = _handoff(run_id, events)
            if handoff is not None and (
                wanted is None or {handoff.sender_run_id, handoff.receiver_run_id} & wanted
            ):
                found.append(handoff)
    finally:
        telemetry.close()
    return found


def _handoff(run_id: str, events: Iterable[Any]) -> AgentHandoff | None:
    received: dict[str, Any] | None = None
    returned: tuple[str, dict[str, Any]] | None = None
    for event in events:
        if event.event_type == RECEIVED_EVENT:
            received = event.payload
        else:
            returned = event.status, event.payload
    if received is None:
        return None
    return AgentHandoff(
        receiver_agent=received["receiver_agent"],
        receiver_run_id=run_id,
        sender_agent=received.get("sender_agent"),
        sender_run_id=received.get("sender_run_id"),
        sender_tool=received.get("sender_tool"),
        sender_tool_call_id=received.get("sender_tool_call_id"),
        sender_argument=received.get("sender_argument", "task"),
        message_sha256=received["message_sha256"],
        message_chars=received["message_chars"],
        answer_sha256=returned[1]["answer_sha256"] if returned is not None else None,
        answer_status=returned[0] if returned is not None else None,
        sources=[AnswerSourceRef(**item) for item in received.get("sources", [])],
    )


def _checked(root: Path, texts: RunText, item: AgentHandoff) -> AgentHandoff:
    message, answer = VerificationStatus.UNKNOWN, VerificationStatus.UNKNOWN
    record = _sender_record(root, item)
    if record is not None:
        call, result = record
        arguments = call.get("arguments")
        task = arguments.get(item.sender_argument) if isinstance(arguments, dict) else None
        if isinstance(task, str):
            message = _compare(task, item.message_sha256)
        output = result.get("output")
        if isinstance(output, dict) and isinstance(output.get("answer"), str):
            output = output["answer"]
        if isinstance(output, str) and item.answer_sha256 is not None:
            answer = _compare(output, item.answer_sha256)
    sources = []
    for source in item.sources:
        given = texts.answer(source.run_id) if source.run_id is not None else None
        check = _compare(given, source.answer_sha256) if given is not None else source.answer_check
        sources.append(source.model_copy(update={"answer_check": check}))
    return item.model_copy(
        update={"message_check": message, "answer_check": answer, "sources": sources}
    )


def _sender_record(root: Path, item: AgentHandoff) -> tuple[dict[str, Any], dict[str, Any]] | None:
    if item.sender_run_id is None or not (root / ".agent-tool-results").is_dir():
        return None
    journal = FileToolResultJournal(root, read_only=True)
    for handle in journal.handles_of(item.sender_run_id):
        record = journal.read(handle)
        call, result = record.get("call"), record.get("result")
        if (
            isinstance(call, dict)
            and isinstance(result, dict)
            and call.get("id") == item.sender_tool_call_id
        ):
            return call, result
    return None


def _compare(text: str, digest: str) -> VerificationStatus:
    return VerificationStatus.PASS if sha256_hex(text) == digest else VerificationStatus.FAIL


def _answer_text(output: Any) -> str | None:
    if isinstance(output, dict) and isinstance(output.get("answer"), str):
        return output["answer"]
    return None
