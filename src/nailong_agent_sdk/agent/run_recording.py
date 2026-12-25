# Copyright (c) 2026 David Michael Indraputra

"""What an agent run records besides its lifecycle, wherever the agent was built."""

from __future__ import annotations

from collections.abc import Callable
from contextvars import Token
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..foundations.logging import get_logger
from ..observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
    TelemetrySeverity,
)
from ..observability.telemetry_store import TelemetryStore
from ..tools.artifact_locations import STORES_DECLARED_EVENT, written_store_locations
from ..tools.artifacts import WRITTEN_STORES, WrittenStore
from ..tools.tools import ToolExecutor
from .continuity import DEFAULT_HEARTBEAT_SECONDS, Heartbeat, WriteAheadExecutor
from .model import AgentModel
from .model_recording import (
    DEFAULT_STABILITY,
    MODEL_CALL_FAILED_EVENT,
    MODEL_TURN_EVENT,
    ModelTurnStore,
    RedactionRules,
    StabilityRules,
    record_model_turns,
)

RECORDING_FAILED_EVENT = "run.recording-failed"
MAX_RECORDED_ERROR_CHARS = 500
_logger = get_logger("run-recording")
_ACTOR = TelemetryActor(kind="system", identifier="run-recorder", role="runtime")


@dataclass(frozen=True)
class RunRecording:
    record_model_turns: bool = True
    record_reasoning: bool = True
    write_ahead_calls: bool = True
    heartbeat_seconds: float | None = DEFAULT_HEARTBEAT_SECONDS
    declare_artifact_stores: bool = True
    stability_rules: StabilityRules = field(default_factory=lambda: DEFAULT_STABILITY)
    redaction: RedactionRules = field(default_factory=RedactionRules)


class ActiveRecording:
    def __init__(
        self,
        settings: RunRecording,
        run_root: Path,
        telemetry: TelemetryStore,
        context: TelemetryContext,
        task_id: str,
    ) -> None:
        self._settings = settings
        self._run_root = run_root
        self._telemetry = telemetry
        self._context = context
        self._task_id = task_id
        self._beats: Heartbeat | None = None
        self._bodies: ModelTurnStore | None = None
        self._written: dict[Path, WrittenStore] = {}
        self._token: Token[dict[Path, WrittenStore] | None] | None = None

    def wrap(
        self, model: AgentModel, executor: ToolExecutor | None
    ) -> tuple[AgentModel, ToolExecutor | None]:
        settings = self._settings
        if executor is not None and settings.write_ahead_calls:
            executor = WriteAheadExecutor(executor, self._emit)
        if settings.record_model_turns:
            self._bodies = ModelTurnStore(self._run_root)
            model = record_model_turns(
                model,
                self._bodies,
                self._context.run_id,
                lambda envelope: self._emit(MODEL_TURN_EVENT, "recorded", envelope),
                stability=settings.stability_rules,
                redaction=settings.redaction,
                record_reasoning=settings.record_reasoning,
                emit_failure=lambda failure: self._emit(MODEL_CALL_FAILED_EVENT, "failed", failure),
            )
        return model, executor

    def start(self) -> None:
        if self._settings.declare_artifact_stores:
            self._token = WRITTEN_STORES.set(self._written)
        if self._settings.heartbeat_seconds is not None:
            self._beats = Heartbeat(self._emit, self._settings.heartbeat_seconds).start()

    def stop(self) -> None:
        """Close the run's records; a part that fails is recorded and never replaces the result."""

        beats, self._beats = self._beats, None
        if beats is not None:
            self._attempt("heartbeat", beats.stop)
            if beats.failures:
                self._note_failure(
                    "heartbeat",
                    "HeartbeatNotRecorded",
                    f"{beats.failures} of {beats.beats} beat(s) could not be recorded",
                )
        if self._bodies is not None:
            self._attempt("model-turn-bodies", self._bodies.release_pins)
        token, self._token = self._token, None
        if token is None:
            return
        self._attempt("artifact-stores", lambda: WRITTEN_STORES.reset(token))
        self._attempt("artifact-stores", self._declare_stores)

    def _declare_stores(self) -> None:
        stores = written_store_locations(self._run_root, self._written)
        if stores:
            self._emit(
                STORES_DECLARED_EVENT,
                "declared",
                {"stores": [store.model_dump(mode="json") for store in stores]},
            )

    def _attempt(self, part: str, action: Callable[[], object]) -> None:
        try:
            action()
        except Exception as error:
            self._note_failure(part, type(error).__name__, str(error))

    def _note_failure(self, part: str, error_type: str, message: str) -> None:
        run_id = self._context.run_id
        _logger.warning(
            'Recording "%s" of run "%s" failed: %s: %s', part, run_id, error_type, message
        )
        try:
            self._emit(
                RECORDING_FAILED_EVENT,
                "failed",
                {
                    "part": part,
                    "error_type": error_type,
                    "error": message[:MAX_RECORDED_ERROR_CHARS],
                },
                TelemetrySeverity.WARNING,
            )
        except Exception as error:
            _logger.warning(
                'The failed recording of "%s" in run "%s" could not itself be recorded: %s: %s',
                part,
                run_id,
                type(error).__name__,
                error,
            )

    def _emit(
        self,
        event_type: str,
        status: str,
        payload: dict[str, Any],
        severity: TelemetrySeverity = TelemetrySeverity.INFO,
    ) -> None:
        self._telemetry.emit(
            event_type,
            self._context,
            actor=_ACTOR,
            authority=TelemetryAuthority.DETERMINISTIC,
            status=status,
            severity=severity,
            payload=payload,
        )
