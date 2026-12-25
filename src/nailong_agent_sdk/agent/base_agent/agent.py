# Copyright (c) 2026 David Michael Indraputra

"""One-task Python BaseAgent execution runtime with bounded projected context."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter, ValidationError

from ...foundations.contracts import (
    AgentDefinition,
    AgentEscalation,
    AgentFailure,
    AgentLifecycleEvent,
    AgentResult,
    AgentRunStatus,
    AgentTurn,
    ContextProjectionMetadata,
    EpisodeKind,
    MemoryScope,
    ModelObservation,
    ScopedAgentTask,
    ToolBatchTurn,
    ToolCall,
    ToolConcurrency,
    ToolDefinition,
    ToolExecutionResult,
    validate_candidate_output,
    validate_task_input,
    validate_tool_arguments,
)
from ...foundations.detached import abandoned_calls, run_detached
from ...foundations.errors import (
    AgentSdkError,
    InvalidModelOutputError,
    TransientProviderError,
    redact_hidden_reasoning,
)
from ...foundations.hashing import canonical_hash, canonical_json, estimate_tokens
from ...foundations.jcs import digest_of_value
from ...memory.context import assemble_initial_context
from ...memory.context_projection import (
    ContextProjectionPolicy,
    ContextProjector,
    InMemoryToolResultJournal,
    ToolResultJournal,
    journal_for_run,
)
from ...memory.episode_models import CompactionStatus, CompactionStrategy, EpisodeState
from ...memory.episode_store import InMemoryEpisodeStore
from ...memory.episodes import InMemoryEpisodeGraph
from ...observability.audit_log import AuditTranscriptStore
from ...observability.metrics import (
    record_metric_unavailable,
    record_metric_value,
    record_terminal_agent_metrics,
    register_standard_metric_definitions,
)
from ...observability.profiler import (
    AgentRunProfiler,
    ProfileSpanHandle,
    ProfileSpanKind,
    ProfileSpanStatus,
)
from ...observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
    TelemetrySeverity,
)
from ...observability.telemetry_store import TelemetryStore
from ...observability.trace_context import format_traceparent, resource_attributes
from ...state.project_state_engine import ProjectStateProjector, ProjectStateReducer
from ...state.project_state_models import (
    ProjectState,
    ProjectStateProjectionPolicy,
    ProjectStateRepository,
    StageStateSchema,
)
from ...state.project_state_store import InMemoryProjectStateStore
from ...tools.tools import (
    ToolAuthorization,
    ToolAuthorizer,
    ToolExecutor,
    ToolInvocationContext,
)
from ..cost_model import PriceTable, RunCostLedger, price_usage
from ..definition_digest import definition_digests
from ..model import (
    UNREPORTED_CANCELLATION,
    AgentModel,
    CancellationReportingModel,
    ModelCancellationOutcome,
    ModelContext,
    ModelStreamListener,
    ModelTurnResponse,
    ProviderContinuation,
    ProviderToolResult,
    ProviderToolResultConsumer,
    ProviderUsage,
    RequestDiagnosticsSource,
    StreamingAgentModel,
)
from ..run_recording import ActiveRecording, RunRecording
from ..verification import VerificationDecision, VerificationGateRegistry, VerificationStatus
from .types import (
    AgentWatchdogPolicy,
    CancellationToken,
    MessageInbox,
    PauseGate,
    PostToolHook,
    PreToolHook,
    RunCancelled,
    ToolBatchExecution,
    ToolCallOutcome,
    WatchdogExpired,
)

# AgentTurn is a fixed discriminated union, so one module-level adapter safely
# reuses identical validation state for every untrusted model response.
_AGENT_TURN_ADAPTER: TypeAdapter[AgentTurn] = TypeAdapter(AgentTurn)
_STATE_SUMMARY_HEADROOM_CHARS = 512
_CANCELLATION_POLL_SECONDS = 0.05
_PROFILE_EVENT_SPAN_LIMIT = 512
_SPAN_ATTRIBUTE_TEXT_CHARS = 256
_OUTCOME_ERROR_CHARS = 300
_COST_METRICS = (
    ("model.cost", "currency"),
    ("model.cache_savings", "currency"),
    ("model.cache_hit_ratio", "ratio"),
)
_DECLARED_TOOLS_LISTED = 20


class BaseAgent:
    """Run exactly one scoped task through a bounded, observable tool loop.

    The runtime treats model output as untrusted. It executes only declared tools,
    projects full results through opaque journal handles, and performs deterministic
    episode compaction before each model call.
    """

    def __init__(
        self,
        definition: AgentDefinition,
        model: AgentModel,
        tool_executor: ToolExecutor | None = None,
        verification_gates: VerificationGateRegistry | None = None,
        pre_tool_hooks: Sequence[PreToolHook] = (),
        post_tool_hooks: Sequence[PostToolHook] = (),
        now: Callable[[], datetime] | None = None,
        watchdog_policy: AgentWatchdogPolicy | None = None,
        context_projection_policy: ContextProjectionPolicy | None = None,
        project_state_projection_policy: ProjectStateProjectionPolicy | None = None,
        result_journal: ToolResultJournal | None = None,
        project_state_store: ProjectStateRepository | None = None,
        episode_store_factory: Callable[[], InMemoryEpisodeStore] | None = None,
        telemetry: TelemetryStore | None = None,
        telemetry_context: TelemetryContext | None = None,
        audit_logs: AuditTranscriptStore | None = None,
        profiler: AgentRunProfiler | None = None,
        on_model_stream: ModelStreamListener | None = None,
        episode_history_limit: int | None = None,
        price_table: PriceTable | None = None,
        tool_authorizer: ToolAuthorizer | None = None,
        require_tool_authorization: bool | None = None,
        recover_from_unknown_tools: bool = False,
        inbox: MessageInbox | None = None,
        pause: PauseGate | None = None,
        recording: RunRecording | None = None,
        recording_root: Path | None = None,
    ) -> None:
        if recording is not None and recording_root is None:
            raise ValueError("recording needs recording_root, the run root the bodies go under.")
        if episode_history_limit is not None and episode_history_limit < 1:
            raise ValueError(
                f"episode_history_limit must be at least 1 when set, got {episode_history_limit}."
            )
        if definition.memory_scope is MemoryScope.CROSS_SESSION:
            raise AgentSdkError(
                "CROSS_SESSION_STORE_REQUIRED",
                "Cross-session memory is not supported by BaseAgent yet: it keeps one episode "
                "graph and store per run and has no path for attaching a persistent episode "
                "store, so injecting an episode_store_factory does not lift this restriction; "
                "declare the definition's memory_scope as task-scoped.",
            )
        self.recording = recording
        self.recording_root = recording_root
        self._active_recording: ActiveRecording | None = None
        self.definition = definition
        self.model = model
        self.tool_executor = tool_executor
        self.tool_authorizer = tool_authorizer
        self.inbox = inbox
        self.pause = pause
        self.require_tool_authorization = (
            True if require_tool_authorization is None else require_tool_authorization
        )
        self.recover_from_unknown_tools = recover_from_unknown_tools
        self.verification_gates = verification_gates or VerificationGateRegistry()
        self.pre_tool_hooks = tuple(pre_tool_hooks)
        self.post_tool_hooks = tuple(post_tool_hooks)
        self._now = now or (lambda: datetime.now(UTC))
        self.watchdog_policy = watchdog_policy or AgentWatchdogPolicy()
        self.context_projector = ContextProjector(
            context_projection_policy or ContextProjectionPolicy()
        )
        self.project_state_projector = ProjectStateProjector(project_state_projection_policy)
        self.result_journal = result_journal or InMemoryToolResultJournal()
        self.project_state_store = project_state_store or InMemoryProjectStateStore()
        self._episode_store_factory = episode_store_factory or InMemoryEpisodeStore
        self._episode_history_limit = episode_history_limit
        self.price_table = price_table
        self._rehydrated_tokens = 0
        self.cost_ledger = RunCostLedger()
        self._active_memory: InMemoryEpisodeStore | None = None
        self._active_project_id: str | None = None
        self._active_project_state: ProjectState | None = None
        self.telemetry = telemetry
        self.telemetry_context = telemetry_context
        self.audit_logs = audit_logs
        self.profiler = profiler or AgentRunProfiler()
        self._on_model_stream = on_model_stream
        self._profile_root_span: ProfileSpanHandle | None = None
        self._provider_usage_reported = False
        self._active_audit_run_id: str | None = None
        self._active_journal: ToolResultJournal | None = None
        self._active_cancellation: CancellationToken | None = None
        self._active_telemetry_context: TelemetryContext | None = None
        self._owns_profiler = profiler is None
        self._telemetry_start_sequence = 0

    async def run(
        self,
        task: ScopedAgentTask,
        cancellation: CancellationToken | None = None,
    ) -> AgentResult:
        """Run one task; raise only for malformed caller input and programming errors."""

        if self._active_project_id is not None:
            raise RuntimeError("A BaseAgent instance may execute only one task at a time.")
        model, tool_executor = self.model, self.tool_executor
        try:
            return await self._run(task, cancellation)
        except BaseException:
            self._clear_active_run()
            raise
        finally:
            self.model, self.tool_executor = model, tool_executor
            recording, self._active_recording = self._active_recording, None
            if recording is not None:
                recording.stop()

    def _clear_active_run(self) -> None:
        memory, self._active_memory = self._active_memory, None
        close = getattr(memory, "close_background", None)
        if callable(close):
            close()
        self._active_project_id = None
        self._active_project_state = None
        self._profile_root_span = None
        self._active_audit_run_id = None
        self._active_journal = None
        self._active_cancellation = None
        self._active_telemetry_context = None

    def _trace_parent_for(self, span_id: str) -> str | None:
        trace_id = self.profiler.trace_id
        return None if trace_id is None else format_traceparent(trace_id, span_id)

    async def _run(
        self,
        task: ScopedAgentTask,
        cancellation: CancellationToken | None,
    ) -> AgentResult:
        validate_task_input(self.definition, task)
        prompt = assemble_initial_context(self.definition, task)
        episodes = InMemoryEpisodeGraph(self._now, retained_limit=self._episode_history_limit)
        memory = self._episode_store_factory()
        self._active_memory = memory
        events: list[AgentLifecycleEvent] = []
        observations: list[ModelObservation] = []
        projection_history: list[ContextProjectionMetadata] = []
        continuation: ProviderContinuation | None = None
        self._provider_usage_reported = False
        self._rehydrated_tokens = 0
        self.cost_ledger = RunCostLedger()
        protected_episode_ids: frozenset[str] = frozenset()
        caller_context = self.telemetry_context or TelemetryContext(
            run_id=task.id,
            task_id=task.id,
            agent_id=self.definition.identity,
        )
        caller_span_id = caller_context.span_id or caller_context.parent_span_id
        if self._owns_profiler:
            self.profiler = AgentRunProfiler()
        try:
            root_span = self.profiler.begin_run(
                caller_context.run_id,
                task.id,
                self.definition.identity,
                trace_id=caller_context.trace_id,
                parent_span_id=caller_span_id,
            )
        except RuntimeError as error:
            raise RuntimeError(
                f"This BaseAgent was given an AgentRunProfiler that already profiled a run "
                f"({error}); pass a new profiler or create a new BaseAgent for each task."
            ) from error
        telemetry_context = caller_context.model_copy(
            update={
                "trace_id": self.profiler.trace_id,
                "span_id": root_span.span_id,
                "parent_span_id": caller_span_id,
            }
        )
        self._active_telemetry_context = telemetry_context
        if (
            self.recording is not None
            and self.recording_root is not None
            and self.telemetry is not None
        ):
            self._active_recording = ActiveRecording(
                self.recording, self.recording_root, self.telemetry, telemetry_context, task.id
            )
            self.model, self.tool_executor = self._active_recording.wrap(
                self.model, self.tool_executor
            )
            self._active_recording.start()
        project_id = self._project_id_for(task)
        project_state = self.project_state_store.ensure(project_id, self._stage_schema_for(task))
        self._active_project_id = project_id
        self._active_project_state = project_state
        self._profile_root_span = root_span
        deadline = (
            asyncio.get_running_loop().time() + self.watchdog_policy.run_deadline_seconds
            if self.watchdog_policy.run_deadline_seconds is not None
            else None
        )
        self._active_audit_run_id = telemetry_context.run_id
        self._active_journal = journal_for_run(self.result_journal, telemetry_context.run_id)
        self._active_cancellation = cancellation
        if self.telemetry is not None:
            register_standard_metric_definitions(self.telemetry)
            self._telemetry_start_sequence = self.telemetry.run_snapshot_sequence(
                telemetry_context.run_id
            )

        def emit(
            event_type: str,
            iteration: int,
            *,
            authority: TelemetryAuthority = TelemetryAuthority.DETERMINISTIC,
            **details: Any,
        ) -> None:
            event = AgentLifecycleEvent(
                type=event_type,
                task_id=task.id,
                iteration=iteration,
                at=self._now().isoformat(),
                details=details,
            )
            events.append(event)
            telemetry_event = None
            if self.telemetry is not None:
                telemetry_event = self.telemetry.emit(
                    f"agent.{event_type}",
                    telemetry_context,
                    actor=TelemetryActor(
                        kind="agent", identifier=self.definition.identity, role="base-agent"
                    ),
                    authority=authority,
                    status=event_type,
                    severity=TelemetrySeverity.ERROR
                    if event_type in {"terminated", "escalated"}
                    and details.get("status") != "completed"
                    else TelemetrySeverity.INFO,
                    payload={"iteration": iteration, "details": redact_hidden_reasoning(details)},
                )
            if self.audit_logs is not None:
                self.audit_logs.append(
                    telemetry_context.run_id,
                    event_type,
                    {
                        "details": redact_hidden_reasoning(details),
                        "telemetry_event_id": telemetry_event.event_id if telemetry_event else None,
                    },
                    task_id=task.id,
                    iteration=iteration,
                )

        configuration = definition_digests(self.definition)
        emit(
            "run-started",
            0,
            model_binding=self.definition.model_binding.model_dump(mode="json"),
            configuration=configuration,
        )
        if self.audit_logs is not None:
            self.audit_logs.append(
                telemetry_context.run_id,
                "task-received",
                redact_hidden_reasoning(
                    {
                        "identity": self.definition.identity,
                        "task_instructions": task.instructions,
                        "acceptance_criteria": task.acceptance_criteria,
                        "scope": task.scope.model_dump(mode="json"),
                    }
                ),
                task_id=task.id,
                iteration=0,
            )
        emit("context-assembled", 0, section_count=len(prompt.sections))
        emit(
            "state-loaded",
            0,
            project_id=project_state.project_id,
            revision=project_state.revision,
            state_hash=project_state.state_hash,
        )

        transient_failures = 0
        invalid_outputs = 0
        for iteration in range(1, self.definition.termination_policy.max_iterations + 1):
            if self.pause is not None and self.pause.paused:
                emit("run-paused", iteration)
                waited = await self.pause.wait_until_resumed(cancellation)
                if deadline is not None:
                    deadline += waited
                emit("run-resumed", iteration, paused_seconds=round(waited, 3))
            if deadline is not None and asyncio.get_running_loop().time() >= deadline:
                run_deadline_seconds = self.watchdog_policy.run_deadline_seconds
                failure = AgentFailure(
                    code="WATCHDOG_RUN_DEADLINE",
                    message=f"Agent run exceeded its {run_deadline_seconds}s overall run "
                    f"deadline after {iteration - 1} completed iteration(s); the task may need "
                    "a longer deadline, a smaller scope, or fewer iterations per unit of work.",
                    details={
                        "run_deadline_seconds": run_deadline_seconds,
                        "completed_iterations": iteration - 1,
                    },
                )
                return self._terminate(
                    AgentRunStatus.FAILED,
                    task,
                    iteration - 1,
                    failure.message,
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                    failure=failure,
                )
            if cancellation and cancellation.is_cancelled():
                return self._terminate(
                    AgentRunStatus.CANCELLED,
                    task,
                    iteration - 1,
                    "Execution was cancelled.",
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                )
            if self.inbox is not None:
                for message in self.inbox.drain():
                    observations.append(
                        ModelObservation(kind="user-message", iteration=iteration, message=message)
                    )
                    emit("user-message-received", iteration, characters=len(message))

            projection_span = self.profiler.start_span(
                ProfileSpanKind.CONTEXT_PROJECTION,
                "context-projection",
                parent_span_id=self._profile_root_span.span_id,
                attributes={"iteration": iteration},
            )
            try:
                projection = await self._project_context(
                    prompt, observations, episodes, memory, protected_episode_ids, task, deadline
                )
            except RunCancelled:
                self.profiler.finish_span(projection_span, ProfileSpanStatus.CANCELLED)
                return self._terminate(
                    AgentRunStatus.CANCELLED,
                    task,
                    iteration - 1,
                    "Execution was cancelled while the episode memory was being summarized.",
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                )
            except WatchdogExpired:
                self.profiler.finish_span(projection_span, ProfileSpanStatus.TIMED_OUT)
                run_deadline_seconds = self.watchdog_policy.run_deadline_seconds
                failure = AgentFailure(
                    code="WATCHDOG_RUN_DEADLINE",
                    message=f"Agent run exceeded its {run_deadline_seconds}s overall run "
                    f"deadline while the episode memory was being summarized, after "
                    f"{iteration - 1} completed iteration(s); a summarizer that needs "
                    "longer than the remaining deadline should be faster or the deadline longer.",
                    details={
                        "run_deadline_seconds": run_deadline_seconds,
                        "completed_iterations": iteration - 1,
                    },
                )
                return self._terminate(
                    AgentRunStatus.FAILED,
                    task,
                    iteration - 1,
                    failure.message,
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                    failure=failure,
                )
            except Exception:
                self.profiler.finish_span(projection_span, ProfileSpanStatus.FAILED)
                raise
            else:
                self.profiler.finish_span(
                    projection_span,
                    ProfileSpanStatus.COMPLETED,
                    attributes={
                        "estimated_tokens": projection.metadata.estimated_tokens,
                        "compacted_episode_count": len(projection.compaction.compacted_episode_ids),
                    },
                )
            projection_history.append(projection.metadata)
            emit(
                "context-projected",
                iteration,
                estimated_tokens=projection.metadata.estimated_tokens,
                context_token_budget=projection.metadata.context_token_budget,
                omitted_observation_count=projection.metadata.omitted_observation_count,
                compacted_stub_count=len(projection.compacted_episodes),
                omitted_compacted_count=projection.metadata.omitted_compacted_count,
                **(
                    {
                        "semantic_summary_count": len(projection.summaries),
                        "omitted_summary_count": projection.metadata.omitted_summary_count,
                    }
                    if projection.summaries or projection.metadata.omitted_summary_count
                    else {}
                ),
            )
            semantic = projection.compaction.dossier.get("semantic_compaction")
            if isinstance(semantic, dict) and semantic.get("outcomes"):
                emit(
                    "semantic-compaction",
                    iteration,
                    policy_hash=semantic.get("policy_hash"),
                    summarizer_id=semantic.get("summarizer_id"),
                    committed_summary_ids=semantic.get("committed_summary_ids", []),
                    consolidated_summary_ids=semantic.get("consolidated_summary_ids", []),
                    released_without_summary=semantic.get("released_without_summary", []),
                    evicted_episode_ids=semantic.get("evicted_episode_ids", []),
                    pending_episode_count=len(semantic.get("pending_episode_ids", [])),
                    groups=[
                        {
                            "group_id": outcome.get("group_id"),
                            "level": outcome.get("level"),
                            "status": outcome.get("status"),
                            "input_hash": outcome.get("input_hash"),
                            "reason": outcome.get("reason"),
                        }
                        for outcome in semantic["outcomes"]
                    ],
                )
            if self.telemetry is not None:
                metric_details = {"iteration": iteration, "kind": "sdk-estimate"}
                record_metric_value(
                    self.telemetry,
                    telemetry_context,
                    "context.estimated_input_tokens",
                    float(projection.metadata.estimated_tokens),
                    "tokens",
                    details=metric_details,
                )
                record_metric_value(
                    self.telemetry,
                    telemetry_context,
                    "context.working_budget_tokens",
                    float(projection.metadata.context_token_budget),
                    "tokens",
                    details={"iteration": iteration},
                )
                record_metric_value(
                    self.telemetry,
                    telemetry_context,
                    "context.remaining_working_budget_tokens",
                    float(
                        max(
                            projection.metadata.context_token_budget
                            - projection.metadata.estimated_tokens,
                            0,
                        )
                    ),
                    "tokens",
                    details=metric_details,
                )
            if projection.compaction.compacted_episode_ids:
                emit(
                    "context-compacted",
                    iteration,
                    compacted_episode_ids=projection.compaction.compacted_episode_ids,
                    before_tokens=projection.compaction.before_tokens,
                    after_tokens=projection.compaction.after_tokens,
                    strategy=projection.compaction.strategy.value,
                )
            if (
                self.telemetry is not None
                and projection.compaction.strategy is CompactionStrategy.PASK
            ):
                dossier = projection.compaction.dossier
                retained_ids = dossier.get("retained_episode_ids", [])
                mandatory_ids = dossier.get("mandatory_episode_ids", [])
                metric_details = {
                    "iteration": iteration,
                    "strategy": projection.compaction.strategy.value,
                }
                record_metric_value(
                    self.telemetry,
                    telemetry_context,
                    "context.pask_compaction_count",
                    1.0,
                    "count",
                    details=metric_details,
                )
                record_metric_value(
                    self.telemetry,
                    telemetry_context,
                    "context.pask_retained_episode_count",
                    float(len(retained_ids)),
                    "count",
                    details=metric_details,
                )
                record_metric_value(
                    self.telemetry,
                    telemetry_context,
                    "context.pask_compacted_episode_count",
                    float(len(projection.compaction.compacted_episode_ids)),
                    "count",
                    details=metric_details,
                )
                if mandatory_ids:
                    retained_mandatory = len(set(mandatory_ids) & set(retained_ids))
                    record_metric_value(
                        self.telemetry,
                        telemetry_context,
                        "context.pask_mandatory_retention_rate",
                        retained_mandatory / len(mandatory_ids),
                        "ratio",
                        details=metric_details,
                    )
                else:
                    record_metric_unavailable(
                        self.telemetry,
                        telemetry_context,
                        "context.pask_mandatory_retention_rate",
                        "ratio",
                        "No mandatory episode IDs were present in this PASK decision.",
                        details=metric_details,
                    )
            if (
                self.telemetry is not None
                and projection.compaction.strategy
                in (CompactionStrategy.EXACT_PCKP, CompactionStrategy.LEARNED_PCKP)
                and isinstance(projection.compaction.dossier.get("solver"), dict)
            ):
                dossier = projection.compaction.dossier
                solver = dossier.get("solver", {})
                retained_ids = dossier.get("retained_episode_ids", [])
                metric_details = {
                    "iteration": iteration,
                    "strategy": projection.compaction.strategy.value,
                    "problem_hash": solver.get("problem_hash")
                    if isinstance(solver, dict)
                    else None,
                    "solver_status": solver.get("status") if isinstance(solver, dict) else None,
                }
                record_metric_value(
                    self.telemetry,
                    telemetry_context,
                    "context.exact_pckp_compaction_count",
                    1.0,
                    "count",
                    details=metric_details,
                )
                record_metric_value(
                    self.telemetry,
                    telemetry_context,
                    "context.exact_pckp_retained_episode_count",
                    float(len(retained_ids)),
                    "count",
                    details=metric_details,
                )
                if isinstance(solver, dict):
                    branch_nodes = solver.get("branch_nodes")
                    if isinstance(branch_nodes, int):
                        record_metric_value(
                            self.telemetry,
                            telemetry_context,
                            "context.exact_pckp_branch_node_count",
                            float(branch_nodes),
                            "count",
                            details=metric_details,
                        )
                    gap = solver.get("optimality_gap")
                    try:
                        numeric_gap = float(Fraction(str(gap)))
                    except (ValueError, ZeroDivisionError):
                        numeric_gap = None
                    if numeric_gap is not None:
                        record_metric_value(
                            self.telemetry,
                            telemetry_context,
                            "context.exact_pckp_optimality_gap",
                            numeric_gap,
                            "utility",
                            details=metric_details,
                        )
                    else:
                        record_metric_unavailable(
                            self.telemetry,
                            telemetry_context,
                            "context.exact_pckp_optimality_gap",
                            "utility",
                            "Exact compaction solver did not provide a numeric gap certificate.",
                            details=metric_details,
                        )
            if projection.compaction.status is CompactionStatus.CONTEXT_DEADLOCK:
                failure = AgentFailure(
                    code="CONTEXT_DEADLOCK",
                    message="CONTEXT_DEADLOCK: no closed, dependency-free episode can be "
                    "compacted within the configured episode budget.",
                    details={
                        "episode_token_budget": projection.metadata.episode_token_budget,
                        "estimated_tokens": projection.metadata.estimated_tokens,
                    },
                )
                return self._terminate(
                    AgentRunStatus.BLOCKED,
                    task,
                    iteration - 1,
                    failure.message,
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                    failure=failure,
                )
            emit("turn-started", iteration)
            try:
                project_state = self._active_project_state or project_state
                project_state_view = self.project_state_projector.project(project_state)
                if project_state_view.over_budget:
                    failure = AgentFailure(
                        code="PROJECT_STATE_BUDGET_EXCEEDED",
                        message="PROJECT_STATE_BUDGET_EXCEEDED: mandatory current-state fields "
                        "exceed the configured state token budget.",
                        details={
                            "estimated_tokens": project_state_view.estimated_tokens,
                            "token_budget": project_state_view.token_budget,
                        },
                    )
                    return self._terminate(
                        AgentRunStatus.BLOCKED,
                        task,
                        iteration - 1,
                        failure.message,
                        prompt,
                        episodes,
                        events,
                        emit,
                        projection_history,
                        failure=failure,
                    )
                model_context_tokens = self._estimate_model_context_tokens(
                    prompt, project_state_view
                )
                if model_context_tokens > projection.metadata.context_token_budget:
                    failure = AgentFailure(
                        code="CONTEXT_BUDGET_EXCEEDED",
                        message="CONTEXT_BUDGET_EXCEEDED: immutable prompt plus bounded project "
                        "state exceed the configured context token budget.",
                        details={
                            "estimated_tokens": model_context_tokens,
                            "context_token_budget": projection.metadata.context_token_budget,
                        },
                    )
                    return self._terminate(
                        AgentRunStatus.BLOCKED,
                        task,
                        iteration - 1,
                        failure.message,
                        prompt,
                        episodes,
                        events,
                        emit,
                        projection_history,
                        failure=failure,
                    )
                model_span = self.profiler.start_span(
                    ProfileSpanKind.MODEL_TURN,
                    "model-turn",
                    parent_span_id=self._profile_root_span.span_id,
                    attributes={
                        "iteration": iteration,
                        "gen_ai.operation.name": "chat",
                        "gen_ai.provider.name": self.definition.model_binding.provider,
                        "gen_ai.request.model": self.definition.model_binding.model,
                    },
                )
                model_context = ModelContext(
                    task=task,
                    prompt=prompt,
                    iteration=iteration,
                    project_state=project_state_view,
                    observations=projection.observations,
                    episodes=projection.episodes,
                    continuation=continuation,
                    projection=projection.metadata,
                    model_binding=self.definition.model_binding,
                    output_schema=self.definition.output_schema,
                    compacted_episodes=projection.compacted_episodes,
                    trace_parent=self._trace_parent_for(model_span.span_id),
                    semantic_summaries=projection.summaries,
                )
                stream_listener = self._guarded_stream_listener(emit, iteration)
                if stream_listener is not None and isinstance(self.model, StreamingAgentModel):
                    model_call = self.model.stream_turn(model_context, stream_listener)
                else:
                    model_call = self.model.next_turn(model_context)
                try:
                    response = await self._await_with_watchdog(
                        model_call,
                        self.watchdog_policy.model_turn_timeout_seconds,
                        deadline,
                    )
                except WatchdogExpired:
                    self.profiler.finish_span(model_span, ProfileSpanStatus.TIMED_OUT)
                    raise
                except RunCancelled:
                    outcome = self._model_cancellation_outcome(task.id)
                    self.profiler.finish_span(
                        model_span,
                        ProfileSpanStatus.CANCELLED,
                        attributes={
                            "nailong.cancellation.transport": outcome.transport,
                            "nailong.cancellation.provider": outcome.provider,
                        },
                    )
                    emit("model-turn-cancelled", iteration, **outcome.details())
                    raise
                except Exception:
                    self.profiler.finish_span(model_span, ProfileSpanStatus.FAILED)
                    raise
                else:
                    self.profiler.finish_span(
                        model_span,
                        ProfileSpanStatus.COMPLETED,
                        attributes=_model_turn_attributes(response),
                    )
                transient_failures = 0
                invalid_outputs = 0
            except RunCancelled:
                return self._terminate(
                    AgentRunStatus.CANCELLED,
                    task,
                    iteration,
                    "Execution was cancelled while the model turn was running.",
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                )
            except WatchdogExpired as expired:
                reason = (
                    "WATCHDOG_MODEL_TIMEOUT: model turn exceeded "
                    f"{_watchdog_detail(expired, 'per-turn watchdog timeout')}; "
                    "the provider may be overloaded, the request may be too large for its "
                    "current response time, or the network path may be degraded."
                )
                failure = AgentFailure(
                    code="WATCHDOG_MODEL_TIMEOUT",
                    message=reason,
                    details={
                        "limit": expired.source,
                        "watchdog_seconds": expired.seconds,
                        "completed_iterations": iteration - 1,
                    },
                )
                return self._terminate(
                    AgentRunStatus.FAILED,
                    task,
                    iteration,
                    reason,
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                    failure=failure,
                )
            except TransientProviderError as error:
                transient_failures += 1
                delay = self._transient_retry_delay(error, transient_failures)
                observations.append(
                    ModelObservation(
                        kind="agent-error",
                        iteration=iteration,
                        message=(
                            f"Model turn failed, retrying in {delay:g}s "
                            f"({error.code}): {error.message}"
                        ),
                    )
                )
                emit(
                    "model-turn-retrying",
                    iteration,
                    code=error.code,
                    attempt=transient_failures,
                    delay_seconds=delay,
                )
                await self._sleep_before_retry(delay, deadline, cancellation)
                continue
            except InvalidModelOutputError as error:
                invalid_outputs += 1
                limit = self.watchdog_policy.invalid_output_retries
                if invalid_outputs > limit:
                    return self._terminate(
                        AgentRunStatus.FAILED,
                        task,
                        iteration,
                        f"{error.message} The model gave an unusable reply {invalid_outputs} "
                        f"times in a row (invalid_output_retries is {limit}).",
                        prompt,
                        episodes,
                        events,
                        emit,
                        projection_history,
                        failure=AgentFailure.from_sdk_error(error),
                    )
                observations.append(
                    ModelObservation(
                        kind="agent-error",
                        iteration=iteration,
                        message=(
                            f"Your previous reply was rejected ({error.code}): {error.message} "
                            "Reply again with a valid response."
                        ),
                    )
                )
                emit(
                    "model-output-rejected",
                    iteration,
                    code=error.code,
                    attempt=invalid_outputs,
                )
                continue
            except AgentSdkError as error:
                return self._terminate(
                    AgentRunStatus.FAILED,
                    task,
                    iteration,
                    error.message,
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                    failure=AgentFailure.from_sdk_error(error),
                )
            except Exception as error:
                failure = AgentFailure(
                    code="MODEL_TURN_UNEXPECTED_ERROR",
                    message=str(error) or type(error).__name__,
                    details={"error_type": type(error).__name__},
                )
                return self._terminate(
                    AgentRunStatus.FAILED,
                    task,
                    iteration,
                    failure.message,
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                    failure=failure,
                )

            try:
                turn, continuation, usage = self._normalize_model_response(response, continuation)
                if usage is not None:
                    self._provider_usage_reported = True
                    self._record_provider_usage(telemetry_context, usage, iteration)
                    self._record_cost(telemetry_context, usage, iteration)
                self._record_request_diagnostics(task.id, telemetry_context, iteration)
                if self.audit_logs is not None:
                    self.audit_logs.append(
                        telemetry_context.run_id,
                        "model-turn",
                        redact_hidden_reasoning(
                            {
                                "turn": turn.model_dump(mode="json"),
                                "provider_usage_reported": usage is not None,
                            }
                        ),
                        task_id=task.id,
                        iteration=iteration,
                    )
            except AgentSdkError as error:
                return self._terminate(
                    AgentRunStatus.FAILED,
                    task,
                    iteration,
                    error.message,
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                    failure=AgentFailure.from_sdk_error(error),
                )
            protected_episode_ids = frozenset()
            if turn.type == "blocked":
                return self._terminate(
                    AgentRunStatus.BLOCKED,
                    task,
                    iteration,
                    turn.reason,
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                    failure=AgentFailure(code="MODEL_REPORTED_BLOCKED", message=turn.reason),
                )
            if turn.type == "final":
                accepted = await self._accept_final_turn(
                    turn.output,
                    task,
                    iteration,
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                    deadline,
                )
                if isinstance(accepted, AgentResult):
                    return accepted
                observations.append(accepted)
                continue

            calls = [turn.call] if turn.type == "tool-call" else turn.calls
            outcome = await self._execute_tool_batch(
                task,
                iteration,
                ToolBatchTurn(calls=calls),
                prompt,
                episodes,
                memory,
                events,
                emit,
                deadline,
            )
            if isinstance(outcome, AgentResult):
                return self._with_projection_history(outcome, projection_history)
            observations.extend(outcome.observations)
            protected_episode_ids = frozenset(
                observation.episode_id
                for observation in outcome.observations
                if observation.episode_id is not None
            )
            if isinstance(self.model, ProviderToolResultConsumer) and continuation is not None:
                try:
                    continuation = await self._await_with_watchdog(
                        self.model.accept_tool_results(continuation, outcome.provider_results),
                        self.watchdog_policy.model_turn_timeout_seconds,
                        deadline,
                    )
                except RunCancelled:
                    return self._terminate(
                        AgentRunStatus.CANCELLED,
                        task,
                        iteration,
                        "Execution was cancelled while forwarding tool results to the provider.",
                        prompt,
                        episodes,
                        events,
                        emit,
                        projection_history,
                    )
                except WatchdogExpired as expired:
                    timeout_detail = _watchdog_detail(expired, "per-turn watchdog timeout")
                    failure = AgentFailure(
                        code="WATCHDOG_MODEL_TIMEOUT",
                        message=f"Provider tool-result continuation exceeded {timeout_detail}.",
                        details={"limit": expired.source, "watchdog_seconds": expired.seconds},
                    )
                    return self._terminate(
                        AgentRunStatus.FAILED,
                        task,
                        iteration,
                        f"WATCHDOG_MODEL_TIMEOUT: provider tool-result continuation exceeded "
                        f"{timeout_detail}; the provider may be overloaded or the forwarded tool "
                        "results may be too large for its current response time.",
                        prompt,
                        episodes,
                        events,
                        emit,
                        projection_history,
                        failure=failure,
                    )
                except AgentSdkError as error:
                    return self._terminate(
                        AgentRunStatus.FAILED,
                        task,
                        iteration,
                        f"MODEL_TOOL_CONTINUATION_FAILED: {error.message}",
                        prompt,
                        episodes,
                        events,
                        emit,
                        projection_history,
                        failure=AgentFailure.from_sdk_error(error),
                    )
                except Exception as error:
                    failure = AgentFailure(
                        code="MODEL_TOOL_CONTINUATION_FAILED",
                        message=str(error) or type(error).__name__,
                        details={"error_type": type(error).__name__},
                    )
                    return self._terminate(
                        AgentRunStatus.FAILED,
                        task,
                        iteration,
                        f"MODEL_TOOL_CONTINUATION_FAILED: {failure.message}",
                        prompt,
                        episodes,
                        events,
                        emit,
                        projection_history,
                        failure=failure,
                    )
                emit(
                    "provider-tool-results-forwarded",
                    iteration,
                    outcomes=[
                        {
                            "tool_call_id": result.call_id,
                            "tool": result.name,
                            "status": result.status,
                            "truncated": result.truncated,
                        }
                        for result in outcome.provider_results
                    ],
                )

        failure = AgentFailure(
            code="MAX_ITERATIONS_REACHED",
            message="Maximum iteration limit "
            f"({self.definition.termination_policy.max_iterations}) "
            "reached without accepted output.",
            details={"max_iterations": self.definition.termination_policy.max_iterations},
        )
        return self._terminate(
            AgentRunStatus.FAILED,
            task,
            self.definition.termination_policy.max_iterations,
            failure.message,
            prompt,
            episodes,
            events,
            emit,
            projection_history,
            failure=failure,
        )

    def _normalize_model_response(
        self,
        response: Any,
        continuation: ProviderContinuation | None,
    ) -> tuple[Any, ProviderContinuation | None, ProviderUsage | None]:
        if isinstance(response, ModelTurnResponse):
            raw_turn = response.turn
            next_continuation = response.continuation
            usage = response.usage
        else:
            raw_turn = response
            next_continuation = continuation
            usage = None
        try:
            return _AGENT_TURN_ADAPTER.validate_python(raw_turn), next_continuation, usage
        except ValidationError as error:
            field_errors = [
                f"{'.'.join(str(part) for part in issue['loc']) or '(root)'}: {issue['msg']}"
                for issue in error.errors()
            ]
            raise AgentSdkError(
                "MODEL_TURN_INVALID",
                "Model response does not match the declared agent-turn contract: "
                + "; ".join(field_errors[:5])
                + ".",
                {"field_errors": field_errors, "validation_error": str(error)},
            ) from error

    async def _accept_final_turn(
        self,
        output: Any,
        task: ScopedAgentTask,
        iteration: int,
        prompt: Any,
        episodes: InMemoryEpisodeGraph,
        events: list[AgentLifecycleEvent],
        emit: Callable[..., None],
        projection_history: Sequence[ContextProjectionMetadata],
        deadline: float | None,
    ) -> AgentResult | ModelObservation:
        try:
            validate_candidate_output(self.definition, output)
        except AgentSdkError as error:
            emit("output-rejected", iteration, reason=error.message, failure_code=error.code)
            return ModelObservation(kind="agent-error", iteration=iteration, message=error.message)
        if self.definition.verification_gate_id:
            gate_id = self.definition.verification_gate_id
            output_digest = canonical_hash(output)
            verification_span = self.profiler.start_span(
                ProfileSpanKind.VERIFICATION,
                self.definition.verification_gate_id,
                parent_span_id=self._profile_root_span.span_id if self._profile_root_span else None,
                attributes={"iteration": iteration},
            )
            try:
                decision = await self._await_with_watchdog(
                    self.verification_gates.evaluate(
                        self.definition.verification_gate_id,
                        output,
                        self.definition,
                        task,
                    ),
                    self.watchdog_policy.verification_timeout_seconds,
                    deadline,
                )
            except RunCancelled:
                self.profiler.finish_span(verification_span, ProfileSpanStatus.CANCELLED)
                return self._terminate(
                    AgentRunStatus.CANCELLED,
                    task,
                    iteration,
                    f"Execution was cancelled while verification gate "
                    f"{self.definition.verification_gate_id!r} was running.",
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                )
            except WatchdogExpired as expired:
                self.profiler.finish_span(verification_span, ProfileSpanStatus.TIMED_OUT)
                verification_timeout = expired.seconds
                timeout_detail = _watchdog_detail(expired, "verification watchdog timeout")
                reason = (
                    f"WATCHDOG_VERIFICATION_TIMEOUT: verification gate "
                    f"{self.definition.verification_gate_id!r} exceeded {timeout_detail}; the "
                    "gate implementation may be overloaded or the candidate output may be too "
                    "large for its current response time."
                )
                failure = AgentFailure(
                    code="WATCHDOG_VERIFICATION_TIMEOUT",
                    message=reason,
                    details={
                        "verification_gate_id": self.definition.verification_gate_id,
                        "limit": expired.source,
                        "watchdog_seconds": verification_timeout,
                    },
                )
                emit(
                    "verification-completed",
                    iteration,
                    passed=False,
                    reason=reason,
                    failure_code=failure.code,
                    gate_id=gate_id,
                    output_digest=output_digest,
                )
                return self._terminate(
                    AgentRunStatus.FAILED,
                    task,
                    iteration,
                    reason,
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                    failure=failure,
                )
            except AgentSdkError as error:
                self.profiler.finish_span(verification_span, ProfileSpanStatus.FAILED)
                emit(
                    "verification-completed",
                    iteration,
                    passed=False,
                    reason=error.message,
                    failure_code=error.code,
                    gate_id=gate_id,
                    output_digest=output_digest,
                )
                return self._terminate(
                    AgentRunStatus.FAILED,
                    task,
                    iteration,
                    error.message,
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                    failure=AgentFailure.from_sdk_error(error),
                )
            except Exception as error:
                self.profiler.finish_span(verification_span, ProfileSpanStatus.FAILED)
                failure = AgentFailure(
                    code="VERIFICATION_GATE_UNEXPECTED_ERROR",
                    message=f"Verification gate {self.definition.verification_gate_id!r} raised "
                    f"{type(error).__name__}: {error}",
                    details={"error_type": type(error).__name__},
                )
                emit(
                    "verification-completed",
                    iteration,
                    passed=False,
                    reason=failure.message,
                    failure_code=failure.code,
                    gate_id=gate_id,
                    output_digest=output_digest,
                )
                return self._terminate(
                    AgentRunStatus.FAILED,
                    task,
                    iteration,
                    failure.message,
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                    failure=failure,
                )
            if decision is None:
                self.profiler.finish_span(verification_span, ProfileSpanStatus.FAILED)
                failure = AgentFailure(
                    code="VERIFICATION_GATE_NO_DECISION",
                    message=f"Verification gate registry returned no decision for gate "
                    f"{self.definition.verification_gate_id!r}; the gate ID may not be "
                    "registered with this agent's verification_gates registry.",
                    details={"verification_gate_id": self.definition.verification_gate_id},
                )
                return self._terminate(
                    AgentRunStatus.FAILED,
                    task,
                    iteration,
                    failure.message,
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                    failure=failure,
                )
            self.profiler.finish_span(
                verification_span,
                ProfileSpanStatus.COMPLETED if decision.passed else ProfileSpanStatus.FAILED,
                attributes={"passed": decision.passed, "verdict": decision.status.value},
            )
            rejection = None
            if not decision.passed:
                rejection = _verification_rejection(decision, gate_id, output_digest)
            emit(
                "verification-completed",
                iteration,
                authority=decision.authority or TelemetryAuthority.DETERMINISTIC,
                passed=decision.passed,
                verdict=decision.status.value,
                reason=decision.reason,
                gate_id=gate_id,
                output_digest=output_digest,
                **_verifier_details(decision, rejection),
            )
            if rejection is not None:
                return self._terminate(
                    AgentRunStatus.FAILED,
                    task,
                    iteration,
                    rejection.message,
                    prompt,
                    episodes,
                    events,
                    emit,
                    projection_history,
                    failure=rejection,
                )
        return self._terminate(
            AgentRunStatus.COMPLETED,
            task,
            iteration,
            None,
            prompt,
            episodes,
            events,
            emit,
            projection_history,
            output=output,
        )

    async def _execute_tool_batch(
        self,
        task: ScopedAgentTask,
        iteration: int,
        batch: ToolBatchTurn,
        prompt: Any,
        episodes: InMemoryEpisodeGraph,
        memory: InMemoryEpisodeStore,
        events: list[AgentLifecycleEvent],
        emit: Callable[..., None],
        deadline: float | None,
    ) -> ToolBatchExecution | AgentResult:
        emit("tool-batch-requested", iteration, call_ids=[call.id for call in batch.calls])
        pending = {call.id: call for call in batch.calls}
        outcomes: dict[str, ToolCallOutcome] = {}
        ordered_ids = [call.id for call in batch.calls]
        blocked_reason: str | None = None
        blocked_failure: AgentFailure | None = None

        while pending:
            ready = [
                call
                for call in batch.calls
                if call.id in pending
                and all(dependency in outcomes for dependency in call.depends_on_call_ids)
            ]
            if not ready:
                failure = AgentFailure(
                    code="TOOL_BATCH_DEPENDENCIES_UNRESOLVED",
                    message="Tool batch scheduler reached an unresolved dependency state.",
                    details={"pending_call_ids": sorted(pending)},
                )
                return self._terminate(
                    AgentRunStatus.FAILED,
                    task,
                    iteration,
                    failure.message,
                    prompt,
                    episodes,
                    events,
                    emit,
                    failure=failure,
                )

            dependency_blocked = [
                call
                for call in ready
                if any(
                    outcomes[dependency].result.status != "succeeded"
                    for dependency in call.depends_on_call_ids
                )
            ]
            for call in dependency_blocked:
                upstream = next(
                    outcomes[dependency]
                    for dependency in call.depends_on_call_ids
                    if outcomes[dependency].result.status != "succeeded"
                )
                skipped_reason = (
                    f'Tool call "{call.id}" ("{call.name}") was not run because its dependency '
                    f'"{upstream.call.id}" ("{upstream.call.name}") {upstream.result.status}: '
                    f"{upstream.result.error or 'no reason supplied'}."
                )
                outcomes[call.id] = self._record_unexecuted_result(
                    call,
                    ToolExecutionResult(
                        status="blocked" if upstream.result.status == "blocked" else "failed",
                        error=skipped_reason,
                    ),
                    iteration,
                )
                pending.pop(call.id)
                if outcomes[call.id].result.status == "blocked":
                    blocked_reason = blocked_reason or skipped_reason
                terminal = self._record_tool_outcome(
                    outcomes[call.id], task, iteration, prompt, episodes, events, emit
                )
                if terminal is not None:
                    return terminal

            executable = [call for call in ready if call not in dependency_blocked]
            if not executable:
                continue
            serial = next(
                (
                    call
                    for call in executable
                    if self._tool_definition(call) is None
                    or self._tool_definition(call).concurrency is ToolConcurrency.SERIAL
                ),
                None,
            )
            selected = (
                [serial]
                if serial is not None
                else executable[: self.watchdog_policy.max_parallel_tool_calls]
            )
            selected_outcomes = await asyncio.gather(
                *(
                    self._execute_profiled_tool_call(
                        task,
                        iteration,
                        call,
                        outcomes,
                        episodes,
                        memory,
                        emit,
                        deadline,
                    )
                    for call in selected
                )
            )
            for item in selected_outcomes:
                outcomes[item.call.id] = item
                pending.pop(item.call.id)
                terminal = self._record_tool_outcome(
                    item, task, iteration, prompt, episodes, events, emit
                )
                if terminal is not None:
                    return terminal
                if item.result.status == "blocked" and not blocked_reason:
                    blocked_reason = item.result.error
                    blocked_failure = _naming_call(item.result.failure, item.call)
                if item.terminal_status is not None:
                    return self._terminate(
                        item.terminal_status,
                        task,
                        iteration,
                        item.terminal_reason or "Tool contract execution failed.",
                        prompt,
                        episodes,
                        events,
                        emit,
                        failure=_naming_call(item.result.failure, item.call),
                    )

            if blocked_reason is not None:
                for call in [candidate for candidate in batch.calls if candidate.id in pending]:
                    outcomes[call.id] = self._record_unexecuted_result(
                        call,
                        ToolExecutionResult(
                            status="blocked",
                            error="Tool batch stopped after a blocked tool call.",
                        ),
                        iteration,
                    )
                    pending.pop(call.id)
                    terminal = self._record_tool_outcome(
                        outcomes[call.id], task, iteration, prompt, episodes, events, emit
                    )
                    if terminal is not None:
                        return terminal
                break

        ordered_outcomes = [outcomes[call_id] for call_id in ordered_ids]
        emit(
            "tool-batch-completed",
            iteration,
            outcomes=[_batch_outcome(item) for item in ordered_outcomes],
        )
        if blocked_reason is not None:
            return self._terminate(
                AgentRunStatus.BLOCKED,
                task,
                iteration,
                blocked_reason,
                prompt,
                episodes,
                events,
                emit,
                failure=blocked_failure,
            )
        return ToolBatchExecution(
            observations=tuple(item.observation for item in ordered_outcomes),
            provider_results=tuple(self._provider_tool_result(item) for item in ordered_outcomes),
        )

    async def _execute_profiled_tool_call(
        self,
        task: ScopedAgentTask,
        iteration: int,
        call: ToolCall,
        prior_outcomes: dict[str, ToolCallOutcome],
        episodes: InMemoryEpisodeGraph,
        memory: InMemoryEpisodeStore,
        emit: Callable[..., None],
        deadline: float | None,
    ) -> ToolCallOutcome:
        span = self.profiler.start_span(
            ProfileSpanKind.TOOL,
            call.name,
            parent_span_id=self._profile_root_span.span_id if self._profile_root_span else None,
            attributes={
                "iteration": iteration,
                "tool_call_id": _span_attribute_text(call.id),
                "gen_ai.operation.name": "execute_tool",
                "gen_ai.tool.type": "function",
                "gen_ai.tool.name": _span_attribute_text(call.name),
                "gen_ai.tool.call.id": _span_attribute_text(call.id),
            },
        )
        try:
            outcome = await self._execute_tool_call(
                task,
                iteration,
                call,
                prior_outcomes,
                episodes,
                memory,
                emit,
                deadline,
                self._trace_parent_for(span.span_id),
            )
        except Exception:
            self.profiler.finish_span(span, ProfileSpanStatus.FAILED)
            raise
        status = {
            "succeeded": ProfileSpanStatus.COMPLETED,
            "failed": ProfileSpanStatus.FAILED,
            "blocked": ProfileSpanStatus.BLOCKED,
        }[outcome.result.status]
        self.profiler.finish_span(span, status, attributes={"result_status": outcome.result.status})
        return outcome

    async def _authorize_tool_call(
        self, tool: ToolDefinition, context: ToolInvocationContext, deadline: float | None
    ) -> ToolAuthorization | None:
        if self.tool_authorizer is None:
            return None
        try:
            decision = self.tool_authorizer.authorize(tool, context)
            if inspect.isawaitable(decision):
                decision = await self._await_with_watchdog(
                    decision, self.watchdog_policy.tool_call_timeout_seconds, deadline
                )
            return decision
        except (RunCancelled, WatchdogExpired):
            raise
        except Exception as error:
            message = (
                f'Tool "{tool.name}" was refused because its authorizer failed: '
                f"{type(error).__name__}: {error}"
            )
            return ToolAuthorization(
                allowed=False,
                tool=tool.name,
                call_id=context.call.id,
                result=ToolExecutionResult(
                    status="blocked",
                    error=message,
                    failure=AgentFailure(
                        code="TOOL_AUTHORIZATION_FAILED",
                        message=message,
                        details={"tool": tool.name, "tool_call_id": context.call.id},
                    ),
                ),
            )

    async def _execute_tool_call(
        self,
        task: ScopedAgentTask,
        iteration: int,
        call: ToolCall,
        prior_outcomes: dict[str, ToolCallOutcome],
        episodes: InMemoryEpisodeGraph,
        memory: InMemoryEpisodeStore,
        emit: Callable[..., None],
        deadline: float | None,
        trace_parent: str | None = None,
    ) -> ToolCallOutcome:
        tool = self._tool_definition(call)
        if tool is None:
            offered = sorted(item.name for item in self.definition.tools)
            failure = AgentFailure(
                code="TOOL_NOT_DECLARED",
                message=(
                    f'Tool "{call.name}" is not declared for this agent.'
                    if not self.recover_from_unknown_tools
                    else f'Tool "{call.name}" is not available in this session. '
                    f"The tools you can call are: {', '.join(offered)}."
                ),
                details={
                    "tool": call.name,
                    "tool_call_id": call.id,
                    "declared_tools": offered[:_DECLARED_TOOLS_LISTED],
                },
            )
            return self._record_unexecuted_result(
                call,
                ToolExecutionResult(status="failed", error=failure.message, failure=failure),
                iteration,
                terminal_status=(
                    None if self.recover_from_unknown_tools else AgentRunStatus.FAILED
                ),
            )
        if self.tool_executor is None:
            failure = AgentFailure(
                code="TOOL_EXECUTOR_MISSING",
                message=f'No tool executor is configured for declared tool "{call.name}".',
                details={"tool": call.name, "tool_call_id": call.id},
            )
            return self._record_unexecuted_result(
                call,
                ToolExecutionResult(status="failed", error=failure.message, failure=failure),
                iteration,
                terminal_status=AgentRunStatus.FAILED,
            )
        if (
            self.require_tool_authorization
            and self.tool_authorizer is None
            and not getattr(self.tool_executor, "enforces_authorization", False)
        ):
            failure = AgentFailure(
                code="TOOL_AUTHORIZER_MISSING",
                message=(
                    f'Tool "{call.name}" was not run: this agent requires every tool call to be '
                    "authorized and has neither a tool_authorizer nor an executor that enforces "
                    "authorization; pass require_tool_authorization=False to run it ungoverned."
                ),
                details={"tool": call.name, "tool_call_id": call.id},
            )
            return self._record_unexecuted_result(
                call,
                ToolExecutionResult(status="failed", error=failure.message, failure=failure),
                iteration,
                terminal_status=AgentRunStatus.FAILED,
            )
        try:
            validate_tool_arguments(tool, call.arguments)
        except AgentSdkError as error:
            return self._record_unexecuted_result(
                call,
                ToolExecutionResult(
                    status="failed",
                    error=error.message,
                    failure=AgentFailure.from_sdk_error(error),
                ),
                iteration,
            )

        effective_call = self._effective_call(call, prior_outcomes)
        if tool.episode_kind is EpisodeKind.ACTION:
            restored = self._rehydrate_consumed(effective_call, memory)
            if restored:
                emit(
                    "episodes-rehydrated",
                    iteration,
                    episode_ids=restored,
                    tool=call.name,
                    tool_call_id=call.id,
                    run_rehydrated_tokens=self._rehydrated_tokens,
                )
            unavailable = self._unavailable_consumed_episodes(effective_call, episodes, memory)
            if unavailable:
                return self._record_unexecuted_result(
                    call,
                    ToolExecutionResult(
                        status="failed",
                        error=f'Tool "{call.name}" was not run: its consumed_episode_ids refer to '
                        f"unavailable episodes ({'; '.join(unavailable)}). Consume only "
                        "exploratory episodes that are still part of the working context.",
                    ),
                    iteration,
                )
        context = ToolInvocationContext(
            agent_identity=self.definition.identity,
            task=task,
            iteration=iteration,
            call=effective_call,
            trace_parent=trace_parent,
        )
        emit(
            "tool-requested",
            iteration,
            tool=call.name,
            tool_call_id=call.id,
            arguments_sha256=digest_of_value(effective_call.arguments),
        )
        try:
            for hook in self.pre_tool_hooks:
                decision = await self._await_with_watchdog(
                    hook(context), self.watchdog_policy.tool_call_timeout_seconds, deadline
                )
                if decision and not decision.allowed:
                    denial = decision.reason or f'Tool "{call.name}" was denied by policy.'
                    result = ToolExecutionResult(
                        status="blocked",
                        error=denial,
                        failure=AgentFailure(
                            code="TOOL_DENIED_BY_HOOK",
                            message=denial,
                            details={"tool": call.name, "tool_call_id": call.id},
                        ),
                    )
                    return self._record_unexecuted_result(
                        call,
                        result,
                        iteration,
                        terminal_status=AgentRunStatus.BLOCKED,
                    )
            authorization = await self._authorize_tool_call(tool, context, deadline)
            if authorization is not None and authorization.allowed:
                context = replace(context, authorization=authorization)
            if authorization is not None and not authorization.allowed:
                result = authorization.result or ToolExecutionResult(
                    status="blocked",
                    error=f'Tool "{call.name}" was refused by its authorizer.',
                )
            else:
                result = await self._await_with_watchdog(
                    self.tool_executor.execute(tool, context),
                    self.watchdog_policy.tool_call_timeout_seconds,
                    deadline,
                )
            for hook in self.post_tool_hooks:
                await self._await_with_watchdog(
                    hook(context, result), self.watchdog_policy.tool_call_timeout_seconds, deadline
                )
        except RunCancelled:
            result = ToolExecutionResult(
                status="failed",
                error=f'Tool "{call.name}" was interrupted because the run was cancelled.',
            )
            return self._record_unexecuted_result(
                call,
                result,
                iteration,
                terminal_status=AgentRunStatus.CANCELLED,
            )
        except WatchdogExpired as expired:
            timeout_detail = _watchdog_detail(expired, "tool-call watchdog timeout")
            failure = AgentFailure(
                code="WATCHDOG_TOOL_TIMEOUT",
                message=f'Tool "{call.name}" (pre-tool hook, execution, or post-tool hook) '
                f"exceeded {timeout_detail}." + _still_running_note(expired),
                details={
                    "tool": call.name,
                    "limit": expired.source,
                    "watchdog_seconds": expired.seconds,
                },
            )
            result = ToolExecutionResult(status="failed", error=failure.message, failure=failure)
            return self._record_unexecuted_result(
                call,
                result,
                iteration,
                terminal_status=AgentRunStatus.FAILED,
            )
        except AgentSdkError as error:
            result = ToolExecutionResult(
                status="failed",
                error=f'Tool "{call.name}" lifecycle failed: {error.message}',
                failure=AgentFailure.from_sdk_error(error),
            )
            return self._record_unexecuted_result(
                call,
                result,
                iteration,
                terminal_status=AgentRunStatus.FAILED,
            )
        except Exception as error:
            failure = AgentFailure(
                code="TOOL_LIFECYCLE_UNEXPECTED_ERROR",
                message=f'Tool "{call.name}" lifecycle raised {type(error).__name__}: {error}',
                details={"tool": call.name, "error_type": type(error).__name__},
            )
            result = ToolExecutionResult(status="failed", error=failure.message, failure=failure)
            return self._record_unexecuted_result(
                call,
                result,
                iteration,
                terminal_status=AgentRunStatus.FAILED,
            )

        try:
            outcome = self._record_executed_result(
                tool, effective_call, result, iteration, episodes, memory
            )
        except Exception as error:
            failure = AgentFailure(
                code="EPISODE_RECORDING_FAILED",
                message=f'Tool "{call.name}" (call "{call.id}") ran with status '
                f"{result.status}, but recording its episode raised {type(error).__name__}: "
                f"{error}; the tool's side effects were applied.",
                details={
                    "tool": call.name,
                    "tool_call_id": call.id,
                    "executed_status": result.status,
                    "error_type": type(error).__name__,
                },
            )
            return self._record_unexecuted_result(
                call,
                ToolExecutionResult(status="failed", error=failure.message, failure=failure),
                iteration,
                terminal_status=AgentRunStatus.FAILED,
            )
        if self.audit_logs is not None and self._active_audit_run_id is not None:
            self.audit_logs.append(
                self._active_audit_run_id,
                "tool-result",
                redact_hidden_reasoning(
                    {
                        "tool": call.name,
                        "tool_call_id": call.id,
                        "arguments": effective_call.arguments,
                        "result": result.model_dump(mode="json"),
                        "result_handle_id": outcome.observation.result.handle.handle_id
                        if outcome.observation.result is not None
                        else None,
                        "result_content_hash": outcome.observation.result.handle.content_hash
                        if outcome.observation.result is not None
                        else None,
                    }
                ),
                task_id=task.id,
                iteration=iteration,
            )
        emit(
            "tool-completed", iteration, tool=call.name, tool_call_id=call.id, status=result.status
        )
        return outcome

    async def _project_context(
        self,
        prompt: Any,
        observations: Sequence[ModelObservation],
        episodes: InMemoryEpisodeGraph,
        memory: InMemoryEpisodeStore,
        protected_episode_ids: frozenset[str],
        task: ScopedAgentTask,
        deadline: float | None,
    ) -> Any:
        arguments = (prompt, observations, episodes.list(), memory, protected_episode_ids)
        query = self._pask_relevance_query(task)
        if not getattr(memory, "semantic_compaction_enabled", False):
            return self.context_projector.project(*arguments, relevance_query=query)
        guard = memory.guard_compaction()
        try:
            return await self._await_with_watchdog(
                run_detached(self.context_projector.project, *arguments, relevance_query=query),
                None,
                deadline,
            )
        except BaseException:
            guard.abandon()
            raise

    def _rehydrate_consumed(self, call: ToolCall, memory: InMemoryEpisodeStore) -> list[str]:
        budget = self.context_projector.policy.rehydration_token_budget
        if budget <= 0 or not callable(getattr(memory, "rehydrate", None)):
            return []
        wanted = [
            episode_id
            for episode_id in call.consumed_episode_ids
            if (record := memory.get(episode_id)) is not None
            and record.state is EpisodeState.COMPACTED
        ]
        if not wanted:
            return []
        run_budget = self.context_projector.policy.rehydration_run_budget
        remaining = None if run_budget is None else run_budget - self._rehydrated_tokens
        if remaining is not None and remaining <= 0:
            return []
        result = self.context_projector.rehydrate(memory, wanted, remaining)
        self._rehydrated_tokens += result.restored_tokens
        return list(result.restored_episode_ids)

    @staticmethod
    def _unavailable_consumed_episodes(
        call: ToolCall,
        episodes: InMemoryEpisodeGraph,
        memory: InMemoryEpisodeStore,
    ) -> list[str]:
        problems: list[str] = []
        for episode_id in call.consumed_episode_ids:
            kind = episodes.kind_of(episode_id)
            if kind is None:
                problems.append(f'"{episode_id}" is not an episode of this run')
            elif kind is not EpisodeKind.EXPLORATORY:
                problems.append(
                    f'"{episode_id}" is an {kind.value} episode and actions may consume '
                    "only exploratory episodes"
                )
            else:
                record = memory.get(episode_id)
                if record is not None and record.state is EpisodeState.COMPACTED:
                    problems.append(f'"{episode_id}" was compacted out of the working context')
        return problems

    def _record_executed_result(
        self,
        tool: ToolDefinition,
        call: ToolCall,
        result: ToolExecutionResult,
        iteration: int,
        episodes: InMemoryEpisodeGraph,
        memory: InMemoryEpisodeStore,
    ) -> ToolCallOutcome:
        summary = self._episode_summary_text(call, result)
        payload = {"call": call.model_dump(mode="json"), "result": result.model_dump(mode="json")}
        episode_id: str | None = None
        memory_episode_id: str | None = None
        if tool.episode_kind.value == "exploratory":
            episode = episodes.add_exploratory(summary, payload)
            memory_episode = memory.open_exploratory(self.definition.identity, content=payload)
            memory.close(memory_episode.id, description=summary)
            episode_id = episode.id
            memory_episode_id = memory_episode.id
        else:
            episode = episodes.add_action(summary, call.consumed_episode_ids, payload)
            memory.mark_accessed(call.consumed_episode_ids)
            memory_episode = memory.open_action(
                self.definition.identity, call.consumed_episode_ids, content=payload
            )
            memory.close(memory_episode.id)
            episode_id = episode.id
            memory_episode_id = memory_episode.id
        projected = self.context_projector.project_tool_result(
            call, result, self._active_journal or self.result_journal
        )
        attach = getattr(memory, "attach_source_handle", None)
        if callable(attach) and memory_episode_id is not None:
            attach(memory_episode_id, projected.handle.handle_id)
        return ToolCallOutcome(
            call=call,
            result=result,
            observation=ModelObservation(
                kind="tool-result",
                iteration=iteration,
                message=self._tool_message(call, result, projected.handle.handle_id),
                tool_call_id=call.id,
                tool_name=call.name,
                episode_id=episode_id,
                result=projected,
            ),
            episode_id=episode_id,
            episode_kind=tool.episode_kind.value,
        )

    @staticmethod
    def _pask_relevance_query(task: ScopedAgentTask) -> str:
        """Return the bounded task signal used by deterministic PASK scoring.

        Raw observations and provider reasoning are deliberately excluded. The
        selector receives only declared task instructions, acceptance criteria,
        and the scope label; it stores a digest rather than this raw text in its
        compaction dossier.
        """

        return "\n".join([task.scope.label, task.instructions, *task.acceptance_criteria])[:16_384]

    def _record_unexecuted_result(
        self,
        call: ToolCall,
        result: ToolExecutionResult,
        iteration: int,
        terminal_status: AgentRunStatus | None = None,
    ) -> ToolCallOutcome:
        projected = self.context_projector.project_tool_result(
            call, result, self._active_journal or self.result_journal
        )
        return ToolCallOutcome(
            call=call,
            result=result,
            observation=ModelObservation(
                kind="tool-result",
                iteration=iteration,
                message=self._tool_message(call, result, projected.handle.handle_id),
                tool_call_id=call.id,
                tool_name=call.name,
                result=projected,
            ),
            terminal_status=terminal_status,
            terminal_reason=result.error,
        )

    @staticmethod
    def _tool_message(call: ToolCall, result: ToolExecutionResult, handle_id: str) -> str:
        if result.status == "succeeded":
            return f'Tool "{call.name}" completed; full result is available via {handle_id}.'
        return (
            f'Tool "{call.name}" {result.status}: '
            f"{result.error or 'no reason supplied'}; full result is available via {handle_id}."
        )

    def _provider_tool_result(self, outcome: ToolCallOutcome) -> ProviderToolResult:
        """Create the only bounded raw-result path used by provider continuations.

        The normal next ``ModelContext`` remains state-first. A provider that issued a
        function call can consume this one-time projection to resolve that call in its
        native protocol; it is never appended to the SDK's ordinary observations.
        """

        content = canonical_json(outcome.result.model_dump(mode="json"))
        limit = self.context_projector.policy.tool_result_preview_chars
        truncated = len(content) > limit
        if truncated:
            content = f"{content[:limit]}…[truncated]"
        return ProviderToolResult(
            call_id=outcome.call.id,
            name=outcome.call.name,
            status=outcome.result.status,
            content=content,
            truncated=truncated,
        )

    def _effective_call(
        self,
        call: ToolCall,
        prior_outcomes: dict[str, ToolCallOutcome],
    ) -> ToolCall:
        dependency_episode_ids = [
            outcome.episode_id
            for dependency_id in call.depends_on_call_ids
            if (outcome := prior_outcomes[dependency_id]).episode_kind == "exploratory"
            and outcome.episode_id is not None
        ]
        consumed = [*call.consumed_episode_ids, *dependency_episode_ids]
        return call.model_copy(update={"consumed_episode_ids": list(dict.fromkeys(consumed))})

    def _tool_definition(self, call: ToolCall) -> ToolDefinition | None:
        return next(
            (candidate for candidate in self.definition.tools if candidate.name == call.name), None
        )

    async def _await_with_watchdog(
        self,
        operation: Awaitable[Any],
        operation_timeout_seconds: float | None,
        deadline: float | None,
    ) -> Any:
        timeout = operation_timeout_seconds
        source = "operation"
        if deadline is not None:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                if inspect.iscoroutine(operation):
                    operation.close()
                raise WatchdogExpired("run-deadline", None)
            if timeout is None or remaining < timeout:
                timeout = remaining
                source = "run-deadline"
        cancellation = self._active_cancellation
        awaited = operation if cancellation is None else _interruptible(operation, cancellation)
        if timeout is None:
            return await awaited
        scope = asyncio.timeout(timeout)
        try:
            async with scope:
                result = await awaited
        except TimeoutError as error:
            if scope.expired():
                raise WatchdogExpired(
                    source, operation_timeout_seconds, abandoned_calls()
                ) from error
            raise
        if scope.expired():
            raise WatchdogExpired(source, operation_timeout_seconds, abandoned_calls())
        return result

    def _model_cancellation_outcome(self, task_id: str) -> ModelCancellationOutcome:
        model = self.model
        if isinstance(model, CancellationReportingModel):
            outcome = model.cancellation_outcome(task_id)
            if outcome is not None:
                return outcome
        return UNREPORTED_CANCELLATION

    def _transient_retry_delay(self, error: TransientProviderError, attempt: int) -> float:
        policy = self.watchdog_policy
        if error.retry_after_seconds is not None:
            requested = max(error.retry_after_seconds, 0.0)
        else:
            requested = policy.transient_retry_base_seconds * 2 ** (attempt - 1)
        return min(requested, policy.transient_retry_max_seconds)

    @staticmethod
    async def _sleep_before_retry(
        delay: float,
        deadline: float | None,
        cancellation: CancellationToken | None,
    ) -> None:
        loop = asyncio.get_running_loop()
        end = loop.time() + delay
        if deadline is not None:
            end = min(end, deadline)
        while (remaining := end - loop.time()) > 0:
            if cancellation is not None and cancellation.is_cancelled():
                return
            await asyncio.sleep(min(remaining, 0.25))

    def _guarded_stream_listener(
        self, emit: Callable[..., None], iteration: int
    ) -> ModelStreamListener | None:
        listener = self._on_model_stream
        if listener is None:
            return None
        failed = False

        def report(error: Exception) -> None:
            nonlocal failed
            failed = True
            emit(
                "stream-listener-failed",
                iteration,
                error_type=type(error).__name__,
                message=str(error)[:512],
            )

        async def finish(pending: Awaitable[Any]) -> None:
            try:
                await pending
            except Exception as error:
                report(error)

        def guarded(event: Any) -> Awaitable[None] | None:
            if failed:
                return None
            try:
                outcome = listener(event)
            except Exception as error:
                report(error)
                return None
            if inspect.isawaitable(outcome):
                return finish(outcome)
            return None

        return guarded

    def _record_provider_usage(
        self,
        telemetry_context: TelemetryContext,
        usage: ProviderUsage,
        iteration: int,
    ) -> None:
        if self.telemetry is None:
            return
        values = {
            "model.provider_input_tokens": usage.input_tokens,
            "model.provider_output_tokens": usage.output_tokens,
            "model.provider_cached_input_tokens": usage.cached_input_tokens,
            "model.provider_reasoning_tokens": usage.reasoning_tokens,
            "model.provider_context_window_tokens": usage.context_window_tokens,
        }
        for metric_id, value in values.items():
            if value is None:
                record_metric_unavailable(
                    self.telemetry,
                    telemetry_context,
                    metric_id,
                    "tokens",
                    "Selected provider did not report this token counter.",
                    details={"iteration": iteration, "request_id": usage.request_id},
                )
                continue
            record_metric_value(
                self.telemetry,
                telemetry_context,
                metric_id,
                float(value),
                "tokens",
                details={
                    "iteration": iteration,
                    "request_id": usage.request_id,
                    "kind": "provider-reported",
                },
            )

        if usage.reported_cost is None:
            record_metric_unavailable(
                self.telemetry,
                telemetry_context,
                "model.provider_reported_cost",
                "currency",
                "Selected provider did not report a cost for this response.",
                details={"iteration": iteration, "request_id": usage.request_id},
            )
        else:
            record_metric_value(
                self.telemetry,
                telemetry_context,
                "model.provider_reported_cost",
                usage.reported_cost,
                "currency",
                details={
                    "iteration": iteration,
                    "request_id": usage.request_id,
                    "kind": "provider-reported",
                },
            )

        if usage.context_window_tokens is None or usage.input_tokens is None:
            record_metric_unavailable(
                self.telemetry,
                telemetry_context,
                "model.provider_remaining_context_tokens",
                "tokens",
                "Provider did not report both context-window capacity and input usage.",
                details={"iteration": iteration, "request_id": usage.request_id},
            )
        else:
            record_metric_value(
                self.telemetry,
                telemetry_context,
                "model.provider_remaining_context_tokens",
                float(max(usage.context_window_tokens - usage.input_tokens, 0)),
                "tokens",
                details={
                    "iteration": iteration,
                    "request_id": usage.request_id,
                    "kind": "provider-reported",
                },
            )

    def _record_cost(
        self, telemetry_context: TelemetryContext, usage: ProviderUsage, iteration: int
    ) -> None:
        if self.price_table is None:
            return
        binding = self.definition.model_binding
        details = {"iteration": iteration, "request_id": usage.request_id}
        try:
            price = self.price_table.price_for(binding.provider, binding.model)
            cost = price_usage(usage, price)
        except AgentSdkError as error:
            if self.telemetry is not None:
                for metric_id, unit in _COST_METRICS:
                    record_metric_unavailable(
                        self.telemetry,
                        telemetry_context,
                        metric_id,
                        unit,
                        f"{error.code}: {error.message}",
                        details=details,
                    )
            return
        self.cost_ledger.record(cost)
        if self.telemetry is None:
            return
        values = {
            "model.cost": float(cost.total),
            "model.cache_savings": float(cost.savings),
            "model.cache_hit_ratio": float(cost.cache_hit_ratio),
        }
        for metric_id, unit in _COST_METRICS:
            record_metric_value(
                self.telemetry,
                telemetry_context,
                metric_id,
                values[metric_id],
                unit,
                details={**details, "kind": "derived-from-provider-usage"},
            )

    def _record_request_diagnostics(
        self, task_id: str, telemetry_context: TelemetryContext, iteration: int
    ) -> None:
        if self.telemetry is None or not isinstance(self.model, RequestDiagnosticsSource):
            return
        diagnostics = self.model.request_diagnostics(task_id)
        if diagnostics is None:
            return
        for metric_id, value in (
            ("model.estimated_request_tokens", diagnostics.estimated_request_tokens),
            ("model.estimated_shared_prefix_tokens", diagnostics.estimated_shared_prefix_tokens),
        ):
            record_metric_value(
                self.telemetry,
                telemetry_context,
                metric_id,
                float(value),
                "tokens",
                details={"iteration": iteration, "kind": "sdk-estimate"},
            )

    def _terminate(
        self,
        status: AgentRunStatus,
        task: ScopedAgentTask,
        iterations: int,
        reason: str | None,
        prompt: Any,
        episodes: InMemoryEpisodeGraph,
        events: list[AgentLifecycleEvent],
        emit: Callable[..., None],
        projection_history: Sequence[ContextProjectionMetadata] = (),
        output: Any = None,
        failure: AgentFailure | None = None,
    ) -> AgentResult:
        project_state = self._active_project_state
        recorded = False
        if project_state is not None and self._active_project_id is not None:
            try:
                project_state = self.project_state_store.apply(
                    self._active_project_id,
                    ProjectStateReducer.agent_result_transition(
                        task.id,
                        status.value,
                        project_state_hash_from_result(status, output, reason),
                    ),
                )
            except Exception as error:
                status, reason, failure = _demote_for_state_failure(
                    status, reason, failure, _state_update_failure(error)
                )
            else:
                self._active_project_state = project_state
                recorded = True
        escalation = None
        target = self.definition.termination_policy.escalation
        if status is not AgentRunStatus.COMPLETED and target.value != "none":
            escalation = AgentEscalation(
                target=target.value, reason=reason or "Agent did not complete."
            )
        emit(
            "terminated",
            iterations,
            status=status.value,
            reason=reason,
            failure_code=failure.code if failure is not None else None,
            failure_details=failure.details if failure is not None and failure.details else None,
        )
        if escalation:
            emit("escalated", iterations, target=escalation.target, reason=escalation.reason)
        if recorded and project_state is not None:
            emit(
                "state-updated",
                iterations,
                project_id=project_state.project_id,
                revision=project_state.revision,
                state_hash=project_state.state_hash,
                action_id=f"agent-result:{task.id}",
            )
        profile_status = {
            AgentRunStatus.COMPLETED: ProfileSpanStatus.COMPLETED,
            AgentRunStatus.BLOCKED: ProfileSpanStatus.BLOCKED,
            AgentRunStatus.FAILED: ProfileSpanStatus.FAILED,
            AgentRunStatus.CANCELLED: ProfileSpanStatus.CANCELLED,
        }[status]
        if self._profile_root_span is not None:
            self.profiler.finish_span(
                self._profile_root_span,
                profile_status,
                attributes={
                    "agent_status": status.value,
                    "iterations": iterations,
                    "gen_ai.operation.name": "invoke_agent",
                    "gen_ai.agent.name": _span_attribute_text(self.definition.identity),
                    "gen_ai.agent.id": _span_attribute_text(self.definition.identity),
                    "gen_ai.agent.version": _span_attribute_text(
                        self.definition.instructions.version
                    ),
                    "nailong.agent.definition_sha256": definition_digests(self.definition)[
                        "definition_sha256"
                    ],
                },
            )
        profile = self.profiler.finish_run(profile_status)
        profile_dump = profile.model_dump(mode="json")
        if self.telemetry is not None:
            telemetry_context = self._active_telemetry_context or TelemetryContext(
                run_id=task.id,
                task_id=task.id,
                agent_id=self.definition.identity,
            )
            audit_head = None
            if self.audit_logs is not None:
                footprint = self.audit_logs.footprint(telemetry_context.run_id)
                audit_head = {"entries": footprint.entries, "head_hash": footprint.head_hash}
            profile_event = self.telemetry.emit(
                "agent.profile-completed",
                telemetry_context,
                actor=TelemetryActor(
                    kind="agent", identifier=self.definition.identity, role="base-agent"
                ),
                authority=TelemetryAuthority.DETERMINISTIC,
                status=status.value,
                payload={
                    **({} if audit_head is None else {"audit_head": audit_head}),
                    "integrity_hash": profile.integrity_hash,
                    "trace_id": profile.trace_id,
                    "resource": resource_attributes(),
                    "wall_duration_ns": profile.wall_duration_ns,
                    "process_cpu_duration_ns": profile.process_cpu_duration_ns,
                    "phase_counts": {
                        summary.kind.value: summary.count for summary in profile.summaries
                    },
                    "span_count": len(profile.spans),
                    "spans": profile_dump["spans"][-_PROFILE_EVENT_SPAN_LIMIT:],
                },
            )
            if not self._provider_usage_reported:
                for metric_id in (
                    "model.provider_input_tokens",
                    "model.provider_output_tokens",
                    "model.provider_cached_input_tokens",
                    "model.provider_reasoning_tokens",
                    "model.provider_context_window_tokens",
                    "model.provider_remaining_context_tokens",
                    "model.provider_reported_cost",
                ):
                    record_metric_unavailable(
                        self.telemetry,
                        telemetry_context,
                        metric_id,
                        "currency" if metric_id == "model.provider_reported_cost" else "tokens",
                        "Selected model adapter did not return provider usage.",
                        source_event_id=profile_event.event_id,
                    )
            for span in profile.spans:
                if span.kind is ProfileSpanKind.TOOL:
                    record_metric_value(
                        self.telemetry,
                        telemetry_context,
                        "tool.duration_ms",
                        span.duration_ns / 1_000_000,
                        "milliseconds",
                        source_event_id=profile_event.event_id,
                        details={"tool": span.name, "status": span.status.value},
                    )
            record_terminal_agent_metrics(
                self.telemetry,
                telemetry_context,
                self.telemetry.iter_events(
                    telemetry_context.run_id, after_sequence=self._telemetry_start_sequence
                ),
                profile_dump,
                completed=status is AgentRunStatus.COMPLETED,
                terminal_reason=reason,
                source_event_id=profile_event.event_id,
            )
            self.telemetry.commit_metrics(telemetry_context.run_id)
            if self.audit_logs is not None:
                self.audit_logs.append(
                    telemetry_context.run_id,
                    "profile-completed",
                    {
                        "integrity_hash": profile.integrity_hash,
                        "trace_id": profile.trace_id,
                        "status": status.value,
                        "phase_counts": {
                            summary.kind.value: summary.count for summary in profile.summaries
                        },
                    },
                    task_id=task.id,
                    iteration=iterations,
                )
                self.audit_logs.append(
                    telemetry_context.run_id,
                    "terminal-link",
                    {
                        "telemetry_head": {
                            "sequence": profile_event.sequence,
                            "integrity_hash": profile_event.integrity_hash,
                        }
                    },
                    task_id=task.id,
                    iteration=iterations,
                )
        result = AgentResult(
            status=status,
            task_id=task.id,
            iterations=iterations,
            output=output,
            reason=reason,
            failure=failure,
            escalation=escalation,
            context=prompt,
            project_state=project_state.model_view() if project_state is not None else None,
            episodes=episodes.list(),
            episodes_total=episodes.total if self._episode_history_limit is not None else None,
            episodes_omitted=episodes.omitted,
            projection_history=list(projection_history),
            events=list(events),
            profile=profile_dump,
        )
        self._clear_active_run()
        return result

    def _record_tool_outcome(
        self,
        outcome: ToolCallOutcome,
        task: ScopedAgentTask,
        iteration: int,
        prompt: Any,
        episodes: InMemoryEpisodeGraph,
        events: list[AgentLifecycleEvent],
        emit: Callable[..., None],
    ) -> AgentResult | None:
        try:
            self._apply_tool_outcome_to_project_state(outcome, emit, iteration)
        except Exception as error:
            failure = _state_update_failure(error)
            return self._terminate(
                AgentRunStatus.FAILED,
                task,
                iteration,
                failure.message,
                prompt,
                episodes,
                events,
                emit,
                failure=failure,
            )
        return None

    def _apply_tool_outcome_to_project_state(
        self,
        outcome: ToolCallOutcome,
        emit: Callable[..., None],
        iteration: int,
    ) -> ProjectState:
        if self._active_project_id is None or self._active_project_state is None:
            raise RuntimeError(
                "Project state must be initialized before a tool outcome is recorded."
            )
        projected = outcome.observation.result
        if projected is None:
            raise RuntimeError("Tool outcomes must carry a projected journal result.")
        action_output_summary_chars = (
            self.project_state_projector.policy.action_output_summary_chars
        )
        state = self.project_state_store.apply(
            self._active_project_id,
            ProjectStateReducer.tool_transition(
                outcome.call,
                outcome.result,
                projected.handle,
                output_summary_max_chars=action_output_summary_chars,
            ),
            summary_max_chars=action_output_summary_chars + _STATE_SUMMARY_HEADROOM_CHARS,
        )
        self._active_project_state = state
        emit(
            "state-updated",
            iteration,
            project_id=state.project_id,
            revision=state.revision,
            state_hash=state.state_hash,
            action_id=outcome.call.id,
        )
        return state

    @staticmethod
    def _episode_summary_text(
        call: ToolCall, result: ToolExecutionResult, *, max_chars: int = 320
    ) -> str:
        arguments_preview = BaseAgent._bounded_json_text(call.arguments, 120)
        detail = (
            BaseAgent._bounded_json_text(result.output, max_chars)
            if result.status == "succeeded"
            else (result.error or "no error detail")[:max_chars]
        )
        return f'Tool "{call.name}"({arguments_preview}) {result.status}: {detail}'

    @staticmethod
    def _bounded_json_text(value: Any, max_chars: int) -> str:
        try:
            encoded = canonical_json(value)
        except TypeError:
            encoded = str(value)
        return encoded if len(encoded) <= max_chars else f"{encoded[:max_chars]}...(truncated)"

    @staticmethod
    def _project_id_for(task: ScopedAgentTask) -> str:
        candidate = task.scope.boundaries.get("project_id")
        return candidate if isinstance(candidate, str) and candidate.strip() else task.id

    @staticmethod
    def _stage_schema_for(task: ScopedAgentTask) -> StageStateSchema:
        stage = task.scope.boundaries.get("stage")
        label = stage if isinstance(stage, str) and stage.strip() else "unclassified"
        return StageStateSchema(schema_id=f"{label}-v1", stage=label)

    @staticmethod
    def _estimate_model_context_tokens(prompt: Any, project_state_view: Any) -> int:
        """Conservatively estimate only material actually supplied to a model adapter."""

        payload = {
            "prompt": prompt.model_dump(mode="json"),
            "project_state": project_state_view.model_dump(mode="json"),
        }
        return estimate_tokens(payload)

    @staticmethod
    def _with_projection_history(
        result: AgentResult,
        projection_history: Sequence[ContextProjectionMetadata],
    ) -> AgentResult:
        return result.model_copy(update={"projection_history": list(projection_history)})


async def _until_cancelled(cancellation: CancellationToken) -> None:
    while not cancellation.is_cancelled():
        await asyncio.sleep(_CANCELLATION_POLL_SECONDS)


async def _interruptible(operation: Awaitable[Any], cancellation: CancellationToken) -> Any:
    work = asyncio.ensure_future(operation)
    watcher = asyncio.ensure_future(_until_cancelled(cancellation))
    try:
        await asyncio.wait({work, watcher}, return_when=asyncio.FIRST_COMPLETED)
    except BaseException:
        work.cancel()
        watcher.cancel()
        await asyncio.gather(work, watcher, return_exceptions=True)
        raise
    if work.done():
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
        return work.result()
    work.cancel()
    await asyncio.gather(work, return_exceptions=True)
    raise RunCancelled


def _verification_rejection(
    decision: VerificationDecision, gate_id: str | None, output_digest: str
) -> AgentFailure:
    undetermined = decision.status is VerificationStatus.UNKNOWN
    default = (
        "Verification gate could not decide whether the output is acceptable."
        if undetermined
        else "Deterministic verification gate rejected output."
    )
    return AgentFailure(
        code="VERIFICATION_GATE_UNDETERMINED" if undetermined else "VERIFICATION_GATE_REJECTED",
        message=decision.reason or default,
        details={
            "verification_gate_id": gate_id,
            "verifier_id": decision.verifier_id,
            "output_digest": output_digest,
        },
    )


def _verifier_details(
    decision: VerificationDecision, rejection: AgentFailure | None = None
) -> dict[str, Any]:
    details: dict[str, Any] = {}
    if decision.verifier_id is not None:
        details["verifier_id"] = decision.verifier_id
    if decision.authority is not None:
        details["verifier_kind"] = decision.authority.value
    if decision.evidence is not None:
        details["evidence"] = dict(decision.evidence)
    if rejection is not None:
        details["failure_code"] = rejection.code
    return details


def _naming_call(failure: AgentFailure | None, call: ToolCall) -> AgentFailure | None:
    if failure is None:
        return None
    return AgentFailure(
        code=failure.code,
        message=failure.message,
        details={"tool": call.name, "tool_call_id": call.id, **failure.details},
    )


def _batch_outcome(item: ToolCallOutcome) -> dict[str, Any]:
    outcome: dict[str, Any] = {
        "tool_call_id": item.call.id,
        "tool": item.call.name,
        "status": item.result.status,
    }
    if item.result.status != "succeeded":
        failure = item.result.failure
        outcome["failure_code"] = failure.code if failure is not None else None
        error = item.result.error
        outcome["error"] = (
            error
            if error is None or len(error) <= _OUTCOME_ERROR_CHARS
            else f"{error[: _OUTCOME_ERROR_CHARS - 3]}..."
        )
    return outcome


def _still_running_note(expired: WatchdogExpired) -> str:
    if not expired.still_running:
        return ""
    return (
        f" The tool function(s) {', '.join(expired.still_running)} cannot be stopped and are "
        "still running in the background, so their effects may still happen; no other tool "
        "starts until they finish."
    )


def _watchdog_detail(expired: WatchdogExpired, label: str) -> str:
    if expired.source == "run-deadline":
        return "the run's configured deadline"
    return f"its {expired.seconds}s {label}"


def _span_attribute_text(value: str) -> str:
    if len(value) <= _SPAN_ATTRIBUTE_TEXT_CHARS:
        return value
    return value[: _SPAN_ATTRIBUTE_TEXT_CHARS - 3] + "..."


def _model_turn_attributes(response: Any) -> dict[str, Any]:
    usage = response.usage if isinstance(response, ModelTurnResponse) else None
    if usage is None:
        return {}
    reported = {
        "gen_ai.usage.input_tokens": usage.input_tokens,
        "gen_ai.usage.output_tokens": usage.output_tokens,
        "gen_ai.response.id": _span_attribute_text(usage.request_id) if usage.request_id else None,
        "gen_ai.response.model": usage.response_model,
        "gen_ai.response.finish_reasons": (
            [usage.finish_reason] if usage.finish_reason is not None else None
        ),
        "nailong.usage.reasoning_tokens": usage.reasoning_tokens,
        "nailong.usage.cached_input_tokens": usage.cached_input_tokens,
        "nailong.usage.reported_cost": usage.reported_cost,
    }
    return {name: value for name, value in reported.items() if value is not None}


def _state_update_failure(error: Exception) -> AgentFailure:
    if isinstance(error, AgentSdkError):
        return AgentFailure.from_sdk_error(error)
    return AgentFailure(
        code="PROJECT_STATE_UPDATE_FAILED",
        message=f"Project state update raised {type(error).__name__}: {error}",
        details={"error_type": type(error).__name__},
    )


def _demote_for_state_failure(
    status: AgentRunStatus,
    reason: str | None,
    failure: AgentFailure | None,
    state_failure: AgentFailure,
) -> tuple[AgentRunStatus, str, AgentFailure | None]:
    if status is AgentRunStatus.COMPLETED:
        return (
            AgentRunStatus.FAILED,
            "The agent finished and its output was accepted, but the result could not be "
            f"recorded in project state: {state_failure.message}",
            state_failure,
        )
    detail = (
        f"Additionally, the result could not be recorded in project state: {state_failure.message}"
    )
    return status, f"{reason} {detail}" if reason else detail, failure


def project_state_hash_from_result(
    status: AgentRunStatus,
    output: Any,
    reason: str | None,
) -> str:
    """Produce provenance for a terminal state reduction without retaining its raw output."""

    return canonical_hash({"status": status.value, "output": output, "reason": reason})
