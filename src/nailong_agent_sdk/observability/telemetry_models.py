# Copyright (c) 2026 David Michael Indraputra

"""Telemetry event, context, actor, and metric contracts.
Defines structured records for:
- Events: who acted, what happened, when, and with what authority.
- Context: run IDs, task IDs, trace IDs, environment.
- Actors: kind (category of source), identifier, role (function).
- Metrics: definitions and observations.
- Run summaries and footprints: aggregate counts, statuses, hashes.
- Chain breaks: integrity errors in event sequences.
All records are strictly validated: hidden model reasoning is rejected,
identifiers must be well-formed, and integrity hashes track event chains.
"""

from __future__ import annotations

import math
import uuid
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field, ValidationInfo, field_validator

from ..foundations.contracts import StrictModel
from ..foundations.errors import assert_no_hidden_reasoning
from ..foundations.text import assert_well_formed_text
from .trace_context import require_span_id, require_trace_id

MAX_DECIDER_ID_CHARS = 128


MAX_HISTOGRAM_BOUNDS = 64


class TelemetryAuthority(StrEnum):
    DETERMINISTIC = "deterministic"
    MODEL_MEDIATED = "model-mediated"
    HUMAN = "human"
    TOOL = "tool"
    SYSTEM = "system"


class TelemetrySeverity(StrEnum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class MetricAvailability(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


_STORED_RECORD = "stored_record"


def _is_stored_record(info: ValidationInfo) -> bool:
    return isinstance(info.context, dict) and info.context.get(_STORED_RECORD) is True


class TelemetryActor(StrictModel):
    kind: str = Field(min_length=1)
    identifier: str = Field(min_length=1)
    role: str | None = None


class DecisionSource(StrictModel):
    """Who decided: the class of decider, an identity and the rule. ``signature`` is the
    decider's own signature over the decision, which a registry holding the decider's key checks,
    so the identity is shown rather than claimed."""

    authority: TelemetryAuthority
    identifier: str | None = Field(default=None, min_length=1, max_length=MAX_DECIDER_ID_CHARS)
    rule: str | None = Field(default=None, min_length=1, max_length=MAX_DECIDER_ID_CHARS)
    signature: str | None = Field(default=None, min_length=1, max_length=1_024)

    @field_validator("identifier", "rule")
    @classmethod
    def identifier_is_well_formed(cls, value: str | None, info: ValidationInfo) -> str | None:
        return None if value is None else assert_well_formed_text(value, info.field_name)

    def fields(self) -> dict[str, str]:
        recorded = {"decision_authority": self.authority.value}
        if self.identifier is not None:
            recorded["decided_by"] = self.identifier
        if self.rule is not None:
            recorded["decision_rule"] = self.rule
        return recorded


class TelemetryContext(StrictModel):
    project_id: str | None = None
    experiment_id: str | None = None
    cohort_id: str | None = None
    run_id: str = Field(min_length=1)
    attempt_id: str | None = None
    controller_id: str | None = None
    node_id: str | None = None
    task_id: str | None = None
    agent_id: str | None = None
    trace_id: str | None = None
    span_id: str | None = None
    parent_span_id: str | None = None
    stage: str | None = None
    environment_id: str | None = None

    @field_validator(
        "project_id",
        "experiment_id",
        "cohort_id",
        "attempt_id",
        "controller_id",
        "node_id",
        "task_id",
        "agent_id",
        "trace_id",
        "span_id",
        "parent_span_id",
        "stage",
        "environment_id",
    )
    @classmethod
    def identifiers_are_well_formed(cls, value: str | None, info: ValidationInfo) -> str | None:
        return None if value is None else assert_well_formed_text(value, info.field_name)

    @field_validator("trace_id")
    @classmethod
    def trace_id_is_a_w3c_trace_id(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None or _is_stored_record(info):
            return value
        return require_trace_id(value, info.field_name)

    @field_validator("span_id", "parent_span_id")
    @classmethod
    def span_ids_are_w3c_span_ids(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None or _is_stored_record(info):
            return value
        return require_span_id(value, info.field_name)


TELEMETRY_SCHEMAS = ("telemetry-event-v1", "telemetry-event-v2")
CURRENT_TELEMETRY_SCHEMA = TELEMETRY_SCHEMAS[-1]


class TelemetryEvent(StrictModel):
    schema_version: str = CURRENT_TELEMETRY_SCHEMA
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    sequence: int = Field(default=0, ge=0)
    event_type: str = Field(min_length=1)
    occurred_at_utc: str
    occurred_at_monotonic_ns: int = Field(ge=0)
    context: TelemetryContext
    actor: TelemetryActor
    authority: TelemetryAuthority
    status: str = Field(min_length=1)  #  Lifecycle status of the event
    severity: TelemetrySeverity = TelemetrySeverity.INFO
    links: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)
    previous_event_hash: str | None = None
    integrity_hash: str = ""

    @field_validator("schema_version")
    @classmethod
    def schema_is_known(cls, value: str) -> str:
        if value not in TELEMETRY_SCHEMAS:
            raise ValueError(
                f'schema_version "{value}" is not one of {list(TELEMETRY_SCHEMAS)}, so '
                "its hash cannot be recomputed."
            )
        return value

    @field_validator("payload", "links")
    @classmethod
    def reject_hidden_reasoning(cls, value: dict[str, Any]) -> dict[str, Any]:
        assert_no_hidden_reasoning(value)
        return value

    @classmethod
    def parse_stored(cls, row: str) -> TelemetryEvent:
        return cls.model_validate_json(row, context={_STORED_RECORD: True})


class MetricDefinition(StrictModel):
    metric_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    direction: str = Field(min_length=1)
    formula: str = Field(min_length=1)
    numerator: str | None = None
    denominator: str | None = None
    aggregation: str = Field(min_length=1)
    missing_data_rule: str = Field(min_length=1)
    source_description: str = Field(min_length=1)
    instrument: Literal["counter", "up_down_counter", "histogram", "gauge"] | None = None
    histogram_bounds: list[float] | None = None
    schema_version: str = "metric-definition-v1"

    @field_validator("histogram_bounds")
    @classmethod
    def bounds_are_finite_and_strictly_increasing(
        cls, value: list[float] | None
    ) -> list[float] | None:
        if value is None:
            return value
        if not value or len(value) > MAX_HISTOGRAM_BOUNDS:
            raise ValueError(
                f"histogram_bounds must hold 1 to {MAX_HISTOGRAM_BOUNDS} values, got {len(value)}"
            )
        if any(not math.isfinite(item) for item in value):
            raise ValueError("histogram_bounds must be finite numbers")
        if any(left >= right for left, right in zip(value, value[1:], strict=False)):
            raise ValueError("histogram_bounds must be strictly increasing")
        return value


class MetricObservation(StrictModel):
    observation_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    metric_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    value: float | None = None
    unit: str = Field(min_length=1)
    availability: MetricAvailability
    unavailable_reason: str | None = None
    source_event_id: str | None = None
    source_artifact_id: str | None = None
    parser_version: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)
    observed_at_utc: str


class TelemetryRunSummary(StrictModel):
    run_id: str
    event_count: int = Field(ge=0)
    started_at: str | None = None
    last_event_at: str | None = None
    statuses: dict[str, int] = Field(default_factory=dict)
    event_types: dict[str, int] = Field(default_factory=dict)


class TelemetryRunActivity(StrictModel):
    run_id: str
    event_count: int = Field(ge=0)
    first_event_at: str
    last_event_at: str
    last_sequence: int = Field(ge=1)
    terminal: bool = False


class TelemetryFootprint(StrictModel):
    run_id: str
    event_count: int = Field(ge=0)
    metric_count: int = Field(ge=0)
    bytes: int = Field(ge=0)
    first_sequence: int = Field(ge=0)
    last_sequence: int = Field(ge=0)
    head_hash: str | None = None


class TelemetryMaintenance(StrictModel):
    database_bytes: int = Field(ge=0)
    wal_bytes: int = Field(ge=0)
    page_size: int = Field(ge=0)
    page_count: int = Field(ge=0)
    free_pages: int = Field(ge=0)
    reclaimable_bytes: int = Field(ge=0)


class TelemetryVacuum(StrictModel):
    before: TelemetryMaintenance
    after: TelemetryMaintenance
    integrity_check: str
    reclaimed_bytes: int = Field(ge=0)

    @property
    def clean(self) -> bool:
        return self.integrity_check == "ok"


class ChainBreak(StrictModel):
    sequence: int = Field(ge=1)
    kind: Literal[
        "content-hash-mismatch", "previous-hash-mismatch", "unreadable-entry", "wrong-run"
    ]
    message: str = Field(min_length=1)
