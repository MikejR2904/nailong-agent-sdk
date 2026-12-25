# Copyright (c) 2026 David Michael Indraputra

"""What an agent run records besides its lifecycle, wherever the agent was built."""

from __future__ import annotations

from contextvars import Token
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..observability.telemetry_models import TelemetryActor, TelemetryAuthority, TelemetryContext
from ..observability.telemetry_store import TelemetryStore
from ..tools.artifact_locations import STORES_DECLARED_EVENT, written_store_locations
from ..tools.artifacts import WRITTEN_STORES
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
        self._written: dict[Path, Path] = {}
        self._token: Token[dict[Path, Path] | None] | None = None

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
        beats, self._beats = self._beats, None
        if beats is not None:
            beats.stop()
        if self._bodies is not None:
            self._bodies.release_pins()
        token, self._token = self._token, None
        if token is None:
            return
        WRITTEN_STORES.reset(token)
        stores = written_store_locations(self._run_root, self._written)
        if stores:
            self._emit(
                STORES_DECLARED_EVENT,
                "declared",
                {"stores": [store.model_dump(mode="json") for store in stores]},
            )

    def _emit(self, event_type: str, status: str, payload: dict[str, Any]) -> None:
        self._telemetry.emit(
            event_type,
            self._context,
            actor=_ACTOR,
            authority=TelemetryAuthority.DETERMINISTIC,
            status=status,
            payload=payload,
        )
