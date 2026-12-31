# Copyright (c) 2026 David Michael Indraputra

"""One object that builds the definition, runtime and task, runs them and reports plainly."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from ..agent.base_agent.types import (
    AgentWatchdogPolicy,
    CancellationToken,
    MessageInbox,
    PauseGate,
)
from ..agent.cost_model import PriceTable, UsageListener
from ..agent.evidence_profile import EvidenceProfile
from ..agent.model import AgentModel, FailoverAgentModel, ModelStreamEvent, ModelStreamListener
from ..agent.periodic_checkpoints import PeriodicCheckpoints
from ..agent.run_recording import RunRecording
from ..agent.runtime import DEFAULT_RECORDING, AgentRuntimeServices
from ..agent.verification import VerificationGateRegistry
from ..foundations.contracts import (
    AgentDefinition,
    AgentResult,
    AgentRunStatus,
    ModelBinding,
    ScopedAgentTask,
    SkillContext,
    TaskScope,
    TerminationPolicy,
    VersionedInstructions,
)
from ..memory.context_projection import ContextProjectionPolicy
from ..memory.episode_store import InMemoryEpisodeStore
from ..observability.item_status import StatusBoard
from ..observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
    TelemetrySeverity,
)
from ..tools.approval_audit import TelemetryApprovalSink
from ..tools.authorization_policy import AuthorizationPolicy, EffectivePolicy
from ..tools.decision_signatures import ApproverKeys
from ..tools.tools import ToolInvocationContext
from .checks import CHECK_GATE_ID, OutputCheck, gate_callback
from .effects import EffectRecorder, EffectReport
from .handoffs import HandoffRecord
from .hooks import AfterTool, BeforeTool, after_tool_hooks, before_tool_hooks
from .images import with_images
from .models import ModelSetup
from .session_store import SessionStore, validate_session_id
from .sessions import DEFAULT_HISTORY_TURNS, DEFAULT_WHOLE_TURNS, Session, history_room
from .toolbox import Approver, Toolbox, ToolGroup
from .tools import FunctionTool, tool
from .work_record import WORK_KEY, work_record

DEFAULT_WORKSPACE = Path(".nailong-agent")
DEFAULT_CRITERION = "The request is answered completely and accurately."
REPLY_FORMAT = (
    "\n\nWhen you are finished, reply with exactly one JSON object of the form "
    '{"type":"final","output":{...}} where output matches the output schema; the "type" and '
    '"output" keys are required. Use {"type":"blocked","reason":"..."} if you cannot continue.'
)
ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"status": {"const": "complete"}, "answer": {"type": "string"}},
    "required": ["status", "answer"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Answer:
    status: str
    output: Any
    reason: str | None
    steps: int
    result: AgentResult
    session: str = ""
    cost: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return self.status == AgentRunStatus.COMPLETED.value

    @property
    def text(self) -> str:
        if isinstance(self.output, dict) and isinstance(self.output.get("answer"), str):
            return self.output["answer"]
        if isinstance(self.output, BaseModel):
            return self.output.model_dump_json()
        return "" if self.output is None else json.dumps(self.output, sort_keys=True)

    def __str__(self) -> str:
        return self.text if self.ok else f"[{self.status}] {self.reason or 'no reason recorded'}"


class Agent:
    def __init__(
        self,
        *,
        model: ModelSetup,
        instructions: str,
        tools: Sequence[FunctionTool | ToolGroup] = (),
        fallbacks: Sequence[ModelSetup] = (),
        output: dict[str, Any] | type[BaseModel] | None = None,
        approve: Approver | None = None,
        recoverable_refusals: bool = False,
        before_tool: Sequence[BeforeTool] = (),
        after_tool: Sequence[AfterTool] = (),
        check: OutputCheck | None = None,
        on_stream: ModelStreamListener | None = None,
        skills: Sequence[SkillContext] = (),
        max_steps: int = 12,
        deadline_seconds: float | None = None,
        model_turn_timeout_seconds: float | None = None,
        tool_timeout_seconds: float | None = None,
        invalid_output_retries: int = 2,
        context: ContextProjectionPolicy | None = None,
        memory: Callable[[], InMemoryEpisodeStore] | None = None,
        history_limit: int | None = None,
        prices: PriceTable | None = None,
        on_usage: UsageListener | None = None,
        workspace: Path = DEFAULT_WORKSPACE,
        evidence: EvidenceProfile | None = None,
        services: AgentRuntimeServices | None = None,
        name: str = "agent",
        authorization_policy: AuthorizationPolicy | None = None,
        effects: EffectRecorder | None = None,
        approver_keys: ApproverKeys | None = None,
        recording: RunRecording | None = DEFAULT_RECORDING,
        checkpoint_interval_seconds: float | None = None,
    ) -> None:
        if services is not None and evidence is not None:
            raise ValueError(
                "Pass either services or evidence, not both: an evidence profile is applied when "
                "the runtime services are opened, and services you pass are already open."
            )
        if checkpoint_interval_seconds is not None and checkpoint_interval_seconds <= 0:
            raise ValueError(
                "checkpoint_interval_seconds must be above 0, or None for a checkpoint only when "
                f"the run ends, got {checkpoint_interval_seconds!r}."
            )
        self._checkpoint_interval = checkpoint_interval_seconds
        self._name = name
        self._recoverable = recoverable_refusals
        self._recording = recording
        self._model_class = output if isinstance(output, type) else None
        self.services = services or AgentRuntimeServices.open(workspace, evidence=evidence)
        self._toolbox = Toolbox(
            tools,
            approve,
            guards=before_tool if recoverable_refusals else (),
            refusal_status="failed" if recoverable_refusals else "blocked",
            approvals=TelemetryApprovalSink(
                self.services.telemetry,
                signer=(
                    self.services.checkpointer.signer
                    if self.services.checkpointer is not None
                    else None
                ),
            ),
            authorization_policy=EffectivePolicy.of(authorization_policy),
            effects=effects,
            on_effects=self._record_effects,
            approver_keys=approver_keys,
        )
        self._model = _model_for(model, fallbacks)
        self._on_stream = on_stream
        self._skills = list(skills)
        self._pre_hooks = [] if recoverable_refusals else before_tool_hooks(before_tool)
        self._post_hooks = after_tool_hooks(after_tool)
        self._gates = _gates_for(check)
        self._watchdog = _watchdog_for(
            deadline_seconds,
            model_turn_timeout_seconds,
            tool_timeout_seconds,
            invalid_output_retries,
        )
        self._context = context
        self._memory = memory
        self._history_limit = history_limit
        self._prices = prices
        self._on_usage = on_usage
        self._sessions = SessionStore(self.services.run_root)
        self._instructions = instructions
        self.inbox = MessageInbox()
        self.pause = PauseGate()
        self._binding = ModelBinding(
            provider=model.provider,
            model=model.name,
            parameters=dict(model.parameters),
            fallbacks=[setup.binding for setup in fallbacks],
        )
        self._output_schema = _output_schema(output)
        self._max_steps = max_steps
        self._gate_id = CHECK_GATE_ID if check is not None else None

    @property
    def name(self) -> str:
        return self._name

    @property
    def model_names(self) -> tuple[str, ...]:
        """The models that may answer for this agent: its own, then its fallbacks."""

        return (self._binding.model, *(item.model for item in self._binding.fallbacks))

    def _record_effects(self, report: EffectReport, context: ToolInvocationContext) -> None:
        self.services.telemetry.emit(
            "tool.effects",
            TelemetryContext(run_id=context.task.id, task_id=context.task.id),
            actor=TelemetryActor(kind="toolbox", identifier=self._name, role="runtime"),
            authority=TelemetryAuthority.SYSTEM,
            status="complete" if report.complete else "incomplete",
            severity=TelemetrySeverity.INFO if report.complete else TelemetrySeverity.WARNING,
            payload={
                "tool": report.tool,
                "tool_call_id": context.call.id,
                "recorded": list(report.recorded),
                "deleted": list(report.deleted),
                "already_recorded": report.already_recorded,
                "complete": report.complete,
                "errors": list(report.errors),
            },
        )

    @property
    def definition(self) -> AgentDefinition:
        return AgentDefinition(
            identity=self._name,
            instructions=VersionedInstructions(version="1", text=self._instructions + REPLY_FORMAT),
            input_schema={"type": "object"},
            tools=self._toolbox.definitions,
            model_binding=self._binding,
            output_schema=self._output_schema,
            termination_policy=TerminationPolicy(
                max_iterations=self._max_steps, status_field="status"
            ),
            verification_gate_id=self._gate_id,
        )

    def session(
        self,
        name: str | None = None,
        *,
        history_turns: int = DEFAULT_HISTORY_TURNS,
        history_chars: int | None = None,
        whole_turns: int = DEFAULT_WHOLE_TURNS,
    ) -> Session:
        session_id = validate_session_id(name) if name else f"session-{uuid.uuid4().hex[:8]}"
        self._sessions.create(session_id, self._name)
        room = history_room(self._context) if history_chars is None else history_chars
        return Session(self, self._sessions, session_id, history_turns, room, whole_turns)

    def resume(
        self,
        name: str,
        *,
        history_turns: int = DEFAULT_HISTORY_TURNS,
        history_chars: int | None = None,
        whole_turns: int = DEFAULT_WHOLE_TURNS,
    ) -> Session:
        self._sessions.verify(name)
        room = history_room(self._context) if history_chars is None else history_chars
        return Session(self, self._sessions, name, history_turns, room, whole_turns)

    def sessions(self) -> list[str]:
        return self._sessions.ids()

    def latest_session(self) -> str | None:
        return self._sessions.latest()

    def delete_session(self, session_id: str) -> None:
        self._sessions.delete(session_id)

    @property
    def has_check(self) -> bool:
        """Whether an output check must accept an answer before a run completes."""
        return self._gate_id is not None

    async def run(
        self,
        prompt: str,
        *,
        input: dict[str, Any] | None = None,
        criteria: Sequence[str] = (),
        skills: Sequence[SkillContext] = (),
        session: str | None = None,
        resume_from: Answer | None = None,
        images: Sequence[Path | dict[str, str]] = (),
        cancellation: CancellationToken | None = None,
        run_id: str | None = None,
    ) -> Answer:
        """Do ``prompt``. ``run_id`` names the run, which is otherwise given a new name; a replay
        needs the name of the run it follows, and its own workspace."""

        return await self._execute(
            prompt,
            input,
            criteria,
            skills,
            session,
            resume_from,
            images,
            cancellation,
            self._on_stream,
            run_id,
        )

    async def stream(
        self,
        prompt: str,
        *,
        input: dict[str, Any] | None = None,
        criteria: Sequence[str] = (),
        skills: Sequence[SkillContext] = (),
        session: str | None = None,
        resume_from: Answer | None = None,
        images: Sequence[Path | dict[str, str]] = (),
        cancellation: CancellationToken | None = None,
    ) -> AsyncIterator[ModelStreamEvent | Answer]:
        queue: asyncio.Queue[Any] = asyncio.Queue()
        finished = object()

        async def listener(event: ModelStreamEvent) -> None:
            if self._on_stream is not None:
                outcome = self._on_stream(event)
                if inspect.isawaitable(outcome):
                    await outcome
            await queue.put(event)

        async def drive() -> Answer:
            try:
                return await self._execute(
                    prompt,
                    input,
                    criteria,
                    skills,
                    session,
                    resume_from,
                    images,
                    cancellation,
                    listener,
                )
            finally:
                await queue.put(finished)

        runner = asyncio.create_task(drive())
        try:
            while (item := await queue.get()) is not finished:
                yield item
            yield runner.result()
        finally:
            if not runner.done():
                runner.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await runner

    def run_sync(
        self,
        prompt: str,
        *,
        input: dict[str, Any] | None = None,
        criteria: Sequence[str] = (),
        skills: Sequence[SkillContext] = (),
        session: str | None = None,
        resume_from: Answer | None = None,
        images: Sequence[Path | dict[str, str]] = (),
    ) -> Answer:
        if any(getattr(group, "loop_bound", False) for group in self._toolbox.groups):
            raise RuntimeError(
                "Agent.run_sync cannot be used with MCP tools: their connections belong to one "
                "event loop, so connect, run and close inside the same `async with` block and "
                "use `await agent.run(...)`."
            )
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(
                self.run(
                    prompt,
                    input=input,
                    criteria=criteria,
                    skills=skills,
                    session=session,
                    resume_from=resume_from,
                    images=images,
                )
            )
        raise RuntimeError(
            "Agent.run_sync was called inside a running event loop; use `await agent.run(...)`."
        )

    def as_tool(
        self,
        *,
        name: str,
        description: str,
        needs_approval: bool = False,
        read_only: bool = False,
        report_work: bool = False,
        on_answer: Callable[[Answer], None] | None = None,
    ) -> FunctionTool:
        """This agent as a tool of another. With ``report_work`` the caller gets, beside the
        answer, the files the agent changed and how its commands ended. ``on_answer`` is told of
        every answer, a failed one too, such as to add up what the agents cost."""

        async def delegate(task: str) -> Any:
            answer = await self.run(task)
            if on_answer is not None:
                on_answer(answer)
            work = work_record(self.services, answer.result.task_id)
            if not answer.ok:
                done = "".join(f" {line}." for line in work.lines())
                left = (
                    f" Before it stopped it did this, which is still there:{done}" if done else ""
                )
                raise RuntimeError(f'Agent "{self._name}" did not complete: {answer.reason}{left}')
            if not report_work:
                return answer.text
            unsaid = [str(item) for item in work.unsaid(answer.text)]
            return {
                "answer": answer.text,
                **({WORK_KEY: work.payload()} if work else {}),
                **({"failed_and_not_said_in_the_answer": unsaid} if unsaid else {}),
            }

        return tool(
            delegate,
            name=name,
            description=description,
            needs_approval=needs_approval,
            read_only=read_only,
        )

    def say(self, message: str) -> None:
        self.inbox.put(message)

    def _followed_memory(self) -> InMemoryEpisodeStore:
        """The agent's memory, told by the signed record when what it holds was withdrawn."""

        store = InMemoryEpisodeStore() if self._memory is None else self._memory()
        if isinstance(store, InMemoryEpisodeStore) and not store.follows_status:
            store.follow_status(StatusBoard(self.services.telemetry).withdrawn)
        return store

    def close(self) -> None:
        self.services.audit_logs.close()
        self.services.telemetry.close()
        if self.services.recorder_mirror is not None:
            self.services.recorder_mirror.close()

    def __enter__(self) -> Agent:
        return self

    def __exit__(self, *exception: object) -> None:
        self.close()

    async def _execute(
        self,
        prompt: str,
        input: dict[str, Any] | None,
        criteria: Sequence[str],
        skills: Sequence[SkillContext],
        session: str | None,
        resume_from: Answer | None,
        images: Sequence[Path | dict[str, str]],
        cancellation: CancellationToken | None,
        listener: ModelStreamListener | None,
        run_id: str | None = None,
    ) -> Answer:
        task_id = run_id or f"{self._name}-{uuid.uuid4().hex[:12]}"
        session = session or (resume_from.session if resume_from is not None else None)
        task_input = dict(input or {})
        with_images(task_input, images)
        if resume_from is not None:
            task_input["previous_answer"] = _json_safe(resume_from.output)
        task = ScopedAgentTask(
            id=task_id,
            input=task_input,
            scope=TaskScope(
                label=self._name, boundaries={"project_id": session} if session else {}
            ),
            locked_interface={},
            instructions=prompt,
            acceptance_criteria=list(criteria) or [DEFAULT_CRITERION],
            skills=[*self._skills, *skills],
        )
        agent = self.services.create_agent(
            self.definition,
            self._model,
            tool_executor=self._toolbox if self._toolbox.definitions else None,
            recover_from_unknown_tools=self._recoverable,
            verification_gates=self._gates,
            pre_tool_hooks=self._pre_hooks,
            post_tool_hooks=self._post_hooks,
            watchdog_policy=self._watchdog,
            context_projection_policy=self._context,
            episode_store_factory=self._followed_memory,
            on_model_stream=listener,
            episode_history_limit=self._history_limit,
            price_table=self._prices,
            on_usage=self._on_usage,
            inbox=self.inbox,
            pause=self.pause,
            recording=self._recording,
        )
        handoff = HandoffRecord.begin(self.services.telemetry, task_id, self._name, prompt)
        periodic = (
            PeriodicCheckpoints(self.services, task_id, self._checkpoint_interval).start()
            if self._checkpoint_interval is not None and self.services.checkpointer is not None
            else None
        )
        try:
            result = await agent.run(task, cancellation)
        finally:
            if periodic is not None:
                periodic.stop()
        cost = agent.cost_ledger.to_json() if agent.cost_ledger.calls else None
        answer = self._answer(result, session or task_id, cost)
        if handoff.linked:
            handoff.finish(answer.status, answer.text)
        await self.services.checkpoint_after_run(task_id)
        return answer

    def _answer(self, result: AgentResult, session: str, cost: dict[str, Any] | None) -> Answer:
        status, output, reason = result.status.value, result.output, result.reason
        if self._model_class is not None and result.status is AgentRunStatus.COMPLETED:
            try:
                output = self._model_class.model_validate(output)
            except ValidationError as error:
                status = AgentRunStatus.FAILED.value
                reason = f"The output did not validate as {self._model_class.__name__}: {error}"
        return Answer(status, output, reason, result.iterations, result, session, cost)


def _model_for(model: ModelSetup, fallbacks: Sequence[ModelSetup]) -> AgentModel:
    if not fallbacks:
        return model.model
    setups = [model, *fallbacks]
    return FailoverAgentModel(
        [setup.model for setup in setups], bindings=[setup.binding for setup in setups]
    )


def _output_schema(output: dict[str, Any] | type[BaseModel] | None) -> dict[str, Any]:
    if output is None:
        return ANSWER_SCHEMA
    if isinstance(output, type):
        return output.model_json_schema()
    return output


def _gates_for(check: OutputCheck | None) -> VerificationGateRegistry | None:
    if check is None:
        return None
    registry = VerificationGateRegistry()
    registry.register_callable(CHECK_GATE_ID, gate_callback(check))
    return registry


def _watchdog_for(
    deadline: float | None,
    model_turn: float | None,
    tool_call: float | None,
    invalid_output_retries: int = 2,
) -> AgentWatchdogPolicy | None:
    if (
        deadline is None
        and model_turn is None
        and tool_call is None
        and invalid_output_retries == 2
    ):
        return None
    return AgentWatchdogPolicy(
        invalid_output_retries=invalid_output_retries,
        run_deadline_seconds=deadline,
        model_turn_timeout_seconds=model_turn,
        tool_call_timeout_seconds=tool_call,
    )


def _json_safe(value: Any) -> Any:
    return value.model_dump(mode="json") if isinstance(value, BaseModel) else value
