# Copyright (c) 2026 David Michael Indraputra

"""Write what another SDK reports about its agents into the records our own agent loop writes.

An adapter turns the hooks of one SDK into the calls below. Each agent becomes a run with the same
events, audit entries and journaled results as a run of our own, so every tool that reads those
records works on it. A fact the adapter worked out by itself is marked inferred.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from ...agent.runtime import AgentRuntimeServices
from ...foundations.contracts import (
    AgentFailure,
    FinalTurn,
    ToolBatchTurn,
    ToolCall,
    ToolCallTurn,
    ToolExecutionResult,
)
from ...foundations.errors import redact_hidden_reasoning
from ...foundations.hashing import sha256_hex
from ...foundations.jcs import digest_of_value
from ...observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
    TelemetrySeverity,
)
from ...observability.terminal_link import TERMINAL_AUDIT_EVENT, TERMINAL_TELEMETRY_EVENT
from ...tools.artifacts import ArtifactStore
from .coverage import DECLARED_EVENT, Basis, Coverage, Sight
from .files import (
    READ_CALL,
    WRITE_CALL,
    FileRead,
    FileRule,
    FileUse,
    FileWrite,
    inside,
    read_output,
)
from .gate import Gate, ProposedCall, verdict_of
from .plain import as_arguments, as_text, plain

ROLE = "adapted-agent"
MIN_MATCHED_CHARS = 12
REFUSED_CODE = "TOOL_REFUSED_BY_GATE"
FAILED_CODE = "ADAPTED_AGENT_FAILED"

type Ending = Literal["completed", "failed", "cancelled"]


@dataclass(frozen=True)
class Given:
    """An earlier run whose answer is part of what an agent received."""

    run_id: str
    label: str | None = None
    basis: Basis = Basis.INFERRED


@dataclass(frozen=True)
class SentBy:
    """The call that handed an agent its work, and the argument that held the message."""

    run_id: str
    call_id: str
    tool: str
    argument: str = "task"


@dataclass
class _Run:
    agent: str
    context: TelemetryContext
    turn: int = 0
    issued: dict[str, int] = field(default_factory=dict)
    named: dict[str, str] = field(default_factory=dict)
    asked: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    settled: set[str] = field(default_factory=set)
    handed: bool = False


class RunIntake:
    """The one door through which adapters write. Safe to use from several threads."""

    def __init__(
        self,
        services: AgentRuntimeServices,
        coverage: Coverage,
        *,
        workspace: Path | None = None,
        file_rule: FileRule | None = None,
        gate: Gate | None = None,
    ) -> None:
        if file_rule is not None and workspace is None:
            raise ValueError("file_rule follows files in a directory: pass workspace with it.")
        self._services = services
        self._gate = gate
        declared = coverage.controlled() if gate is not None else coverage
        if file_rule is not None and Sight.FILES not in declared.sees:
            declared = declared.model_copy(update={"sees": [*declared.sees, Sight.FILES]})
        self.coverage = declared
        self._workspace = workspace.resolve() if workspace is not None else None
        self._rule = file_rule
        self._store = ArtifactStore(services.run_root, files_root=self._workspace)
        self._runs: dict[str, _Run] = {}
        self._agents: dict[str, str] = {}
        self._answers: dict[str, str] = {}
        self._lock = threading.RLock()

    @property
    def gated(self) -> bool:
        return self._gate is not None

    @property
    def open_runs(self) -> list[str]:
        return list(self._runs)

    def new_run_id(self, agent: str) -> str:
        kept = "".join(char if char.isalnum() or char in "-_" else "-" for char in agent)
        return f"{kept.strip('-')[:40] or 'agent'}-{uuid4().hex[:12]}"

    def started(
        self,
        agent: str,
        *,
        run_id: str | None = None,
        task: str = "",
        sent_by: SentBy | None = None,
        given: Sequence[Given] = (),
        parent_run_id: str | None = None,
    ) -> str:
        with self._lock:
            named = run_id or self.new_run_id(agent)
            if named in self._runs or named in self._answers:
                raise ValueError(f'Run "{named}" was already started by this adapter.')
            context = TelemetryContext(run_id=named, task_id=named, agent_id=agent)
            run = _Run(agent, context)
            self._runs[named] = run
            self._agents[named] = agent
            self._emit(run, DECLARED_EVENT, "declared", self.coverage.payload(), audited=False)
            self._lifecycle(
                run,
                "run-started",
                framework=self.coverage.framework,
                framework_version=self.coverage.version,
                parent_run_id=parent_run_id,
            )
            self._services.audit_logs.append(
                named,
                "task-received",
                redact_hidden_reasoning({"identity": agent, "task_instructions": task}),
                task_id=named,
                iteration=0,
            )
            if sent_by is not None or given:
                self.handed(named, task, sent_by=sent_by, given=given)
            return named

    def handed(
        self,
        run_id: str,
        message: str,
        *,
        sent_by: SentBy | None = None,
        given: Sequence[Given] = (),
    ) -> None:
        """Record who gave a run its message. An adapter that learns it late may call this after
        ``started``, once."""

        with self._lock:
            run = self._known(run_id)
            if run.handed:
                raise ValueError(f'The handoff of run "{run_id}" was already recorded.')
            sources = []
            for item in given:
                answer = self._answers.get(item.run_id)
                if answer is None or item.run_id == run_id:
                    continue
                source = {
                    "label": item.label or self._agents[item.run_id],
                    "run_id": item.run_id,
                    "answer_sha256": sha256_hex(answer),
                }
                sources.append(
                    {**source, "inferred": True} if item.basis is Basis.INFERRED else source
                )
            if sent_by is None and not sources:
                return
            sender = (
                {}
                if sent_by is None
                else {
                    "sender_agent": self._agents.get(sent_by.run_id),
                    "sender_run_id": sent_by.run_id,
                    "sender_tool_call_id": sent_by.call_id,
                    "sender_tool": sent_by.tool,
                    "sender_argument": sent_by.argument,
                }
            )
            run.handed = True
            self._emit(
                run,
                "agent.handoff-received",
                "received",
                {
                    "receiver_agent": run.agent,
                    **sender,
                    "message_sha256": sha256_hex(message),
                    "message_chars": len(message),
                    "sources": sources,
                },
                audited=False,
            )

    def turn(
        self,
        run_id: str,
        *,
        calls: Sequence[tuple[str, str, Any]] = (),
        text: str | None = None,
    ) -> None:
        """One reply of the model: the calls it asked for as (id, tool, arguments), or its text."""

        with self._lock:
            run = self._known(run_id)
            asked = [
                ToolCall(id=call_id, name=tool, arguments=as_arguments(arguments))
                for call_id, tool, arguments in calls
            ]
            if not asked and text is None:
                return
            early = {run.issued[item.id] for item in asked if item.id in run.issued}
            if len(early) == 1:
                iteration = early.pop()
            else:
                run.turn += 1
                iteration = run.turn
            for item in asked:
                run.issued.setdefault(item.id, iteration)
                run.named[item.id] = item.name
            turn: ToolCallTurn | ToolBatchTurn | FinalTurn
            if len(asked) == 1:
                turn = ToolCallTurn(call=asked[0])
            elif asked:
                turn = ToolBatchTurn(calls=asked)
            else:
                turn = FinalTurn(output={"answer": text})
            self._services.audit_logs.append(
                run_id,
                "model-turn",
                redact_hidden_reasoning(
                    {"turn": turn.model_dump(mode="json"), "provider_usage_reported": False}
                ),
                task_id=run_id,
                iteration=iteration,
            )

    def ask(self, run_id: str, call_id: str, tool: str, arguments: Any) -> str | None:
        """The reason the gate refuses a call, or None when it may run. A refusal is recorded.

        Asking twice about the same call gives the first answer, unless its arguments changed.
        """

        if self._gate is None:
            return None
        with self._lock:
            run = self._known(run_id)
            proposed = self.proposed(run_id, call_id, tool, arguments)
            digest = digest_of_value([tool, proposed.arguments])
            known = run.asked.get(call_id)
            if known is not None and (known[0] == digest or known[1] is not None):
                return known[1]
        reason = verdict_of(self._gate, proposed)
        with self._lock:
            run.asked[call_id] = (digest, reason)
            if reason is not None and call_id not in run.settled:
                self._settle(
                    run,
                    ToolCall(id=call_id, name=tool, arguments=proposed.arguments),
                    ToolExecutionResult(
                        status="blocked",
                        error=reason,
                        failure=AgentFailure(
                            code=REFUSED_CODE,
                            message=reason,
                            details={"tool": tool, "tool_call_id": call_id},
                        ),
                    ),
                )
        return reason

    def proposed(self, run_id: str, call_id: str, tool: str, arguments: Any) -> ProposedCall:
        return ProposedCall(
            run_id, self._known(run_id).agent, tool, call_id, as_arguments(arguments)
        )

    def waiting(self, run_id: str) -> dict[str, str]:
        """The calls the model of a run asked for that have no result yet, id to tool."""

        with self._lock:
            run = self._known(run_id)
            return {key: name for key, name in run.named.items() if key not in run.settled}

    def result(
        self,
        run_id: str,
        call_id: str,
        tool: str,
        arguments: Any,
        *,
        output: Any = None,
        error: str | None = None,
    ) -> None:
        """What a call gave back. A call the gate refused is already recorded and is skipped."""

        with self._lock:
            run = self._known(run_id)
            if call_id in run.settled:
                return
            call = ToolCall(id=call_id, name=tool, arguments=as_arguments(arguments))
            if error is not None:
                self._settle(run, call, ToolExecutionResult(status="failed", error=error))
                return
            known = plain(output)
            use = self._file_use(tool, call.arguments, known)
            if use is not None:
                path, action = use
                call = call.model_copy(
                    update={
                        "name": READ_CALL if isinstance(action, FileRead) else WRITE_CALL,
                        "arguments": {**call.arguments, "path": path, "called_as": tool},
                    }
                )
                if isinstance(action, FileRead):
                    known = read_output(action)
                else:
                    self._record_write(run, call, path)
            self._settle(run, call, ToolExecutionResult(status="succeeded", output=known))

    def finished(
        self, run_id: str, answer: Any = None, *, status: Ending = "completed", error: str = ""
    ) -> None:
        """End a run. ``answer`` is what other agents or the caller receive from it."""

        with self._lock:
            run = self._known(run_id)
            text = as_text(answer) if answer is not None else ""
            audit = self._services.audit_logs
            if answer is not None:
                audit.append(
                    run_id, "agent-answer", {"answer": text}, task_id=run_id, iteration=run.turn
                )
            if run.handed:
                self._emit(
                    run,
                    "agent.handoff-returned",
                    status,
                    {
                        "receiver_agent": run.agent,
                        "answer_sha256": sha256_hex(text),
                        "answer_chars": len(text),
                    },
                    audited=False,
                )
            self._lifecycle(
                run,
                "terminated",
                severity=TelemetrySeverity.INFO
                if status == "completed"
                else TelemetrySeverity.ERROR,
                status=status,
                reason=error or None,
                failure_code=FAILED_CODE if status == "failed" else None,
                failure_details=None,
            )
            footprint = audit.footprint(run_id)
            event = self._emit(
                run,
                TERMINAL_TELEMETRY_EVENT,
                status,
                {"audit_head": {"entries": footprint.entries, "head_hash": footprint.head_hash}},
                audited=False,
            )
            audit.append(
                run_id,
                TERMINAL_AUDIT_EVENT,
                {
                    "telemetry_head": {
                        "sequence": event.sequence,
                        "integrity_hash": event.integrity_hash,
                    }
                },
                task_id=run_id,
                iteration=run.turn,
            )
            self._answers[run_id] = text
            del self._runs[run_id]
            self._services.checkpoint_run(run_id, final=True)

    def abandon(self, reason: str) -> list[str]:
        """End every run still open as cancelled, for a program that stopped without saying so."""

        with self._lock:
            left = list(self._runs)
            for run_id in left:
                self.finished(run_id, status="cancelled", error=reason)
            return left

    def answers_in(self, text: str, *, among: Sequence[str] | None = None) -> list[Given]:
        """Earlier runs whose whole answer appears in ``text``. Answers shorter than
        ``MIN_MATCHED_CHARS`` are left out, since they can appear by chance."""

        flat = " ".join(text.split())
        found = []
        with self._lock:
            for run_id in among if among is not None else self._answers:
                answer = " ".join(self._answers.get(run_id, "").split())
                if len(answer) >= MIN_MATCHED_CHARS and answer in flat:
                    found.append(Given(run_id))
        return found

    def _known(self, run_id: str) -> _Run:
        run = self._runs.get(run_id)
        if run is None:
            state = "has already ended" if run_id in self._answers else "was never started"
            raise ValueError(f'Run "{run_id}" {state}, so nothing can be recorded for it.')
        return run

    def _settle(self, run: _Run, call: ToolCall, result: ToolExecutionResult) -> None:
        run_id = run.context.run_id
        if call.id not in run.issued:
            run.turn += 1
            run.issued[call.id] = run.turn
        iteration = run.issued[call.id]
        run.settled.add(call.id)
        self._lifecycle(
            run,
            "tool-requested",
            iteration=iteration,
            tool=call.name,
            tool_call_id=call.id,
            arguments_sha256=digest_of_value(call.arguments),
        )
        handle = self._services.result_journal.record_for_run(run_id, call, result)
        self._services.audit_logs.append(
            run_id,
            "tool-result",
            redact_hidden_reasoning(
                {
                    "tool": call.name,
                    "tool_call_id": call.id,
                    "arguments": call.arguments,
                    "result": result.model_dump(mode="json"),
                    "result_handle_id": handle.handle_id,
                    "result_content_hash": handle.content_hash,
                }
            ),
            task_id=run_id,
            iteration=iteration,
        )
        self._lifecycle(
            run,
            "tool-completed",
            iteration=iteration,
            tool=call.name,
            tool_call_id=call.id,
            status=result.status,
        )
        if result.status != "succeeded":
            self._lifecycle(
                run,
                "tool-batch-completed",
                iteration=iteration,
                outcomes=[
                    {
                        "tool": call.name,
                        "tool_call_id": call.id,
                        "status": result.status,
                        "error": result.error,
                        "failure_code": result.failure.code if result.failure else None,
                    }
                ],
            )

    def _file_use(
        self, tool: str, arguments: Mapping[str, Any], output: Any
    ) -> tuple[str, FileUse] | None:
        if self._rule is None or self._workspace is None:
            return None
        use = self._rule(tool, arguments, output)
        if use is None:
            return None
        path = inside(self._workspace, use.path)
        if path is None:
            return None
        if isinstance(use, FileWrite) and not (self._workspace / path).is_file():
            return None
        return path, use

    def _record_write(self, run: _Run, call: ToolCall, path: str) -> None:
        if call.id not in run.issued:
            run.turn += 1
            run.issued[call.id] = run.turn
        self._store.register_existing(
            path,
            kind="adapted",
            manifest={
                "agent_identity": run.agent,
                "agent_run_id": run.context.run_id,
                "tool": call.name,
                "tool_call_id": call.id,
                "iteration": run.issued[call.id],
            },
        )

    def _lifecycle(
        self,
        run: _Run,
        kind: str,
        *,
        iteration: int | None = None,
        severity: TelemetrySeverity = TelemetrySeverity.INFO,
        **details: Any,
    ) -> None:
        self._emit(
            run,
            f"agent.{kind}",
            kind,
            {"iteration": run.turn if iteration is None else iteration, "details": details},
            severity=severity,
        )

    def _emit(
        self,
        run: _Run,
        event_type: str,
        status: str,
        payload: dict[str, Any],
        *,
        severity: TelemetrySeverity = TelemetrySeverity.INFO,
        audited: bool = True,
    ) -> Any:
        clean = redact_hidden_reasoning(payload)
        event = self._services.telemetry.emit(
            event_type,
            run.context,
            actor=TelemetryActor(kind="agent", identifier=run.agent, role=ROLE),
            authority=TelemetryAuthority.DETERMINISTIC,
            status=status,
            severity=severity,
            payload=clean,
        )
        if audited:
            self._services.audit_logs.append(
                run.context.run_id,
                event_type.removeprefix("agent."),
                {"details": clean.get("details", {}), "telemetry_event_id": event.event_id},
                task_id=run.context.run_id,
                iteration=clean.get("iteration"),
            )
        return event
