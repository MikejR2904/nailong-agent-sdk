# Copyright (c) 2026 David Michael Indraputra

"""Ergonomic composition root for a host-owned durable BaseAgent runtime.

The SDK deliberately requires an embedding application to choose its model and
its capability-governed tool executor.  ``AgentRuntimeServices`` removes only
repetitive persistence wiring: it owns local result, project-state, telemetry,
and audit stores beneath one declared run root.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..foundations.contracts import AgentDefinition
from ..foundations.errors import AgentSdkError
from ..foundations.logging import get_logger
from ..memory.context_projection import ContextProjectionPolicy, FileToolResultJournal
from ..memory.episode_store import InMemoryEpisodeStore
from ..observability.audit_log import AuditTranscriptStore
from ..observability.profiler import AgentRunProfiler
from ..observability.recorder import RecorderMirror
from ..observability.run_checkpoints import RunHeadCheckpoint
from ..observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
    TelemetrySeverity,
)
from ..observability.telemetry_store import TelemetryStore
from ..state.project_state_models import ProjectStateProjectionPolicy
from ..state.project_state_store import FileProjectStateStore
from ..tools.artifact_anchor import ArtifactLogAnchor, anchor_artifact_log, artifact_anchor_name
from ..tools.artifacts import ArtifactStore
from ..tools.tools import ToolAuthorizer, ToolExecutor
from .base_agent import AgentWatchdogPolicy, BaseAgent, PostToolHook, PreToolHook
from .base_agent.types import MessageInbox, PauseGate
from .cost_model import PriceTable, UsageListener
from .evidence_profile import EvidenceProfile
from .model import AgentModel, ModelStreamListener
from .retention import RunRetention
from .run_checkpointer import (
    LOCAL_ANCHOR,
    RunHeadCheckpointer,
    _LocalAnchor,
    resolve_checkpointer,
)
from .run_recording import RunRecording
from .verification import VerificationGateRegistry

_logger = get_logger("runtime")
MAX_RECORDED_CHECKPOINT_ERROR_CHARS = 500


DEFAULT_RECORDING = RunRecording()


@dataclass(frozen=True)
class AgentRuntimeServices:
    """Durable SDK-owned services rooted beneath one host-selected directory.

    This helper does not select a model, create a tool executor, expand
    capabilities, approve a state-changing action, or choose a Sandbox/Desktop/
    SSH target. Those authority decisions stay with the embedding host.
    """

    run_root: Path
    result_journal: FileToolResultJournal
    project_state_store: FileProjectStateStore
    telemetry: TelemetryStore
    audit_logs: AuditTranscriptStore
    checkpointer: RunHeadCheckpointer | None = None
    recorder_mirror: RecorderMirror | None = None
    minimum_retention_seconds: float | None = None

    @classmethod
    def open(
        cls,
        run_root: Path,
        *,
        audit_max_open_handles: int = 32,
        audit_max_payload_chars: int | None = None,
        checkpointer: RunHeadCheckpointer | None = LOCAL_ANCHOR,  # type: ignore[assignment]
        evidence: EvidenceProfile | None = None,
        minimum_retention_seconds: float | None = None,
    ) -> AgentRuntimeServices:
        """Create or reopen SDK-owned durable stores below ``run_root``."""

        resolved = run_root.resolve()
        if evidence is not None:
            if not isinstance(checkpointer, _LocalAnchor):
                raise ValueError(
                    "Pass either checkpointer or evidence, not both: an evidence profile builds "
                    "its own checkpointer."
                )
            own = evidence.checkpointer()
            if own is not None or not evidence.settings.keep_local_checkpoints:
                checkpointer = own  # type: ignore[assignment]
        checkpointer = resolve_checkpointer(checkpointer, resolved)
        if checkpointer is not None:
            checkpointer.require_outside(resolved)
        resolved.mkdir(parents=True, exist_ok=True)
        payload_limit = (
            {}
            if audit_max_payload_chars is None
            else {"max_payload_chars": audit_max_payload_chars}
        )
        telemetry = TelemetryStore(resolved)
        audit_logs = AuditTranscriptStore(
            resolved, max_open_handles=audit_max_open_handles, **payload_limit
        )
        mirror = evidence.apply(telemetry, audit_logs, resolved) if evidence is not None else None
        return cls(
            run_root=resolved,
            result_journal=FileToolResultJournal(resolved),
            project_state_store=FileProjectStateStore(resolved),
            telemetry=telemetry,
            audit_logs=audit_logs,
            checkpointer=checkpointer,
            recorder_mirror=mirror,
            minimum_retention_seconds=(
                minimum_retention_seconds
                if minimum_retention_seconds is not None or evidence is None
                else evidence.settings.minimum_retention_seconds
            ),
        )

    def checkpoint_run(self, run_id: str, *, final: bool = False) -> RunHeadCheckpoint | None:
        checkpoint = None
        if self.checkpointer is not None:
            checkpoint = self.checkpointer.export(
                self.run_root, self.telemetry, self.audit_logs, run_id, incremental=not final
            )
        if self.recorder_mirror is not None:
            if self.recorder_mirror.is_degraded(run_id):
                self.recorder_mirror.backfill(self.telemetry, self.audit_logs, run_id)
            self.recorder_mirror.finish(run_id, final=final)
        return checkpoint

    async def checkpoint_after_run(
        self, run_id: str, context: TelemetryContext | None = None
    ) -> RunHeadCheckpoint | None:
        if self.checkpointer is None and self.recorder_mirror is None:
            return None
        try:
            return await asyncio.to_thread(self.checkpoint_run, run_id, final=True)
        except Exception as error:
            self.record_checkpoint_failure(run_id, context, error)
            return None

    async def anchor_artifacts_after_run(
        self,
        run_id: str,
        store: ArtifactStore,
        context: TelemetryContext | None = None,
    ) -> ArtifactLogAnchor | None:
        if self.checkpointer is None:
            return None
        checkpointer = self.checkpointer
        try:
            return await asyncio.to_thread(
                anchor_artifact_log,
                store,
                checkpointer.sink,
                artifact_anchor_name(run_id),
                checkpointer.signer,
            )
        except Exception as error:
            self.record_checkpoint_failure(run_id, context, error, "artifact-log")
            return None

    def record_checkpoint_failure(
        self,
        run_id: str,
        context: TelemetryContext | None,
        error: Exception,
        subject: str = "run-head",
    ) -> None:
        code = error.code if isinstance(error, AgentSdkError) else None
        message = str(error)[:MAX_RECORDED_CHECKPOINT_ERROR_CHARS]
        _logger.warning(
            'The run-head checkpoint of run "%s" failed: %s: %s',
            run_id,
            type(error).__name__,
            message,
        )
        try:
            self.telemetry.emit(
                "run.checkpoint-failed",
                context or TelemetryContext(run_id=run_id, task_id=run_id),
                actor=TelemetryActor(kind="system", identifier="run-checkpointer", role="runtime"),
                authority=TelemetryAuthority.SYSTEM,
                status="failed",
                severity=TelemetrySeverity.WARNING,
                payload={
                    "run_id": run_id,
                    "subject": subject,
                    "error_type": type(error).__name__,
                    "error_code": code,
                    "error": message,
                },
            )
        except Exception as recording_error:
            _logger.warning(
                'The failed run-head checkpoint of run "%s" could not be recorded in telemetry: '
                "%s: %s",
                run_id,
                type(recording_error).__name__,
                recording_error,
            )

    def retention(self) -> RunRetention:
        return RunRetention(
            self.run_root,
            telemetry=self.telemetry,
            audit_logs=self.audit_logs,
            result_journal=self.result_journal,
            signer=self.checkpointer.signer
            if self.checkpointer is not None and self.checkpointer.signed_tombstones
            else None,
            minimum_age_seconds=self.minimum_retention_seconds,
        )

    def create_agent(
        self,
        definition: AgentDefinition,
        model: AgentModel,
        *,
        tool_executor: ToolExecutor | None = None,
        tool_authorizer: ToolAuthorizer | None = None,
        require_tool_authorization: bool | None = None,
        recover_from_unknown_tools: bool = False,
        verification_gates: VerificationGateRegistry | None = None,
        pre_tool_hooks: Sequence[PreToolHook] = (),
        post_tool_hooks: Sequence[PostToolHook] = (),
        now: Callable[[], datetime] | None = None,
        watchdog_policy: AgentWatchdogPolicy | None = None,
        context_projection_policy: ContextProjectionPolicy | None = None,
        project_state_projection_policy: ProjectStateProjectionPolicy | None = None,
        episode_store_factory: Callable[[], InMemoryEpisodeStore] | None = None,
        telemetry_context: TelemetryContext | None = None,
        on_model_stream: ModelStreamListener | None = None,
        episode_history_limit: int | None = None,
        price_table: PriceTable | None = None,
        on_usage: UsageListener | None = None,
        inbox: MessageInbox | None = None,
        pause: PauseGate | None = None,
        recording: RunRecording | None = DEFAULT_RECORDING,
    ) -> BaseAgent:
        """Construct a BaseAgent with durable local audit and evidence stores.

        A new profiler is intentionally allocated per agent invocation. Model
        adapters, tool executors, verification callbacks, and policy hooks are
        explicit injected dependencies rather than hidden defaults.
        """

        return BaseAgent(
            definition,
            model,
            recording=recording,
            recording_root=self.run_root,
            tool_executor=tool_executor,
            tool_authorizer=tool_authorizer,
            require_tool_authorization=require_tool_authorization,
            recover_from_unknown_tools=recover_from_unknown_tools,
            verification_gates=verification_gates,
            pre_tool_hooks=pre_tool_hooks,
            post_tool_hooks=post_tool_hooks,
            now=now,
            watchdog_policy=watchdog_policy,
            context_projection_policy=context_projection_policy,
            project_state_projection_policy=project_state_projection_policy,
            result_journal=self.result_journal,
            project_state_store=self.project_state_store,
            episode_store_factory=episode_store_factory,
            telemetry=self.telemetry,
            telemetry_context=telemetry_context,
            audit_logs=self.audit_logs,
            profiler=AgentRunProfiler(),
            on_model_stream=on_model_stream,
            episode_history_limit=episode_history_limit,
            price_table=price_table,
            on_usage=on_usage,
            inbox=inbox,
            pause=pause,
        )
