# Copyright (c) 2026 David Michael Indraputra

"""Read the verification verdicts and approval decisions a run recorded, without changing them."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import Field

from ..foundations.contracts import StrictModel
from ..observability.telemetry_store import TelemetryStore
from ..tools.approvals import ApprovalEventKind

VERIFICATION_EVENT = "agent.verification-completed"
FROZEN_CATALOG_EVENT = "requirements.frozen"
DECISION_REQUIRED_EVENT = "decisions.required"
DELEGATION_EVENT = "orchestration.delegated"
APPROVAL_EVENT_PREFIX = "approval."
_APPROVAL_EVENTS = frozenset(f"{APPROVAL_EVENT_PREFIX}{kind.value}" for kind in ApprovalEventKind)
_AUTHORIZING = frozenset({"consumed", "used"})
_REFUSING = frozenset({"denied", "rejected", "revoked", "expired"})
_REFERENCE_KEYS = ("origin", "version", "sha256")


class VerificationRecord(StrictModel):
    """One verdict of an output gate: what it decided, why, and against which reference."""

    sequence: int = Field(ge=1)
    run_id: str
    gate_id: str | None = None
    verifier_id: str | None = None
    verdict: str
    reason: str | None = None
    failure_code: str | None = None
    reference: dict[str, str] | None = None
    problems: list[dict[str, str]] = Field(default_factory=list)
    occurred_at_utc: str | None = None
    calibration_sha256: str | None = None


class ApprovalRecord(StrictModel):
    """One approval decision or refusal that touched a tool call, with who decided it."""

    sequence: int = Field(ge=1)
    run_id: str
    kind: str
    approval_id: str | None = None
    capability: str
    tool: str | None = None
    tool_call_id: str | None = None
    decided_by: str | None = None
    decision_authority: str | None = None
    reason: str | None = None
    arguments_bound: bool = False
    single_use: bool = False
    binding: str | None = None
    side_effect: str | None = None
    rule_id: str | None = None
    required_class: str | None = None
    required_rule: str | None = None

    @property
    def authorizing(self) -> bool:
        return self.kind in _AUTHORIZING

    @property
    def refusing(self) -> bool:
        return self.kind in _REFUSING


class DelegationRecord(StrictModel):
    """One delegation of an orchestration and what was granted beyond the delegator."""

    sequence: int = Field(ge=1)
    orchestration_id: str
    delegator_role: str
    agent_identity: str
    profile_id: str
    capability_ids: list[str] = Field(default_factory=list)
    expanded_capability_ids: list[str] = Field(default_factory=list)
    expanded_paths: list[str] = Field(default_factory=list)
    authorized_by: str | None = None


def delegation_records(run_root: Path, orchestration_id: str) -> list[DelegationRecord]:
    """The delegations an orchestration recorded, in the order they were recorded."""

    found: list[DelegationRecord] = []
    for event in _events(run_root, orchestration_id, {DELEGATION_EVENT}):
        payload = event.payload
        identity = _text(payload.get("agent_identity"))
        role = _text(payload.get("delegator_role"))
        profile = _text(payload.get("profile_id"))
        if identity is None or role is None or profile is None:
            continue
        found.append(
            DelegationRecord(
                sequence=event.sequence,
                orchestration_id=orchestration_id,
                delegator_role=role,
                agent_identity=identity,
                profile_id=profile,
                capability_ids=_texts(payload.get("capability_ids")),
                expanded_capability_ids=_texts(payload.get("expanded_capability_ids")),
                expanded_paths=_texts(payload.get("expanded_paths")),
                authorized_by=_text(payload.get("authorized_by")),
            )
        )
    return found


def verification_records(run_root: Path, run_id: str) -> list[VerificationRecord]:
    """The output-gate verdicts of a run, in the order they were recorded."""

    found: list[VerificationRecord] = []
    for event in _events(run_root, run_id, {VERIFICATION_EVENT}):
        details = event.payload.get("details")
        if not isinstance(details, dict):
            continue
        passed = details.get("passed")
        verdict = details.get("verdict") or ("pass" if passed is True else "fail")
        evidence = details.get("evidence")
        evidence = evidence if isinstance(evidence, dict) else {}
        found.append(
            VerificationRecord(
                sequence=event.sequence,
                run_id=run_id,
                gate_id=_text(details.get("gate_id")),
                verifier_id=_text(details.get("verifier_id")),
                verdict=str(verdict),
                reason=_text(details.get("reason")),
                failure_code=_text(details.get("failure_code")),
                reference=_reference(evidence.get("reference")),
                problems=_problems(evidence.get("problems")),
                occurred_at_utc=event.occurred_at_utc,
                calibration_sha256=_calibration(evidence.get("calibration")),
            )
        )
    return found


def approval_records(run_root: Path, run_id: str) -> list[ApprovalRecord]:
    """The approval events of a run that name a tool call, in the order they were recorded."""

    found: list[ApprovalRecord] = []
    for event in _events(run_root, run_id, _APPROVAL_EVENTS):
        payload = event.payload
        capability = _text(payload.get("capability"))
        if capability is None:
            continue
        found.append(
            ApprovalRecord(
                sequence=event.sequence,
                run_id=run_id,
                kind=event.event_type.removeprefix(APPROVAL_EVENT_PREFIX),
                approval_id=_text(payload.get("approval_id")),
                capability=capability,
                tool=_text(payload.get("tool")),
                tool_call_id=_text(payload.get("tool_call_id")),
                decided_by=_text(payload.get("decided_by")),
                decision_authority=_text(payload.get("decision_authority")),
                reason=_text(payload.get("reason")),
                arguments_bound=_text(payload.get("arguments_digest")) is not None,
                single_use=payload.get("single_use") is True,
                binding=_text(payload.get("binding")),
                side_effect=_text(payload.get("side_effect")),
                rule_id=_text(payload.get("rule_id")),
                required_class=_text(payload.get("required_class")),
                required_rule=_text(payload.get("required_rule")),
            )
        )
    return found


def frozen_catalog_events(run_root: Path, run_id: str) -> list[dict[str, Any]]:
    """The payloads of a run's ``requirements.frozen`` events, in the order they were recorded."""

    return [dict(event.payload) for event in _events(run_root, run_id, {FROZEN_CATALOG_EVENT})]


def decision_requirement_events(run_root: Path, run_id: str) -> list[dict[str, Any]]:
    """The payloads of a run's ``decisions.required`` events, in the order they were recorded."""

    return [dict(event.payload) for event in _events(run_root, run_id, {DECISION_REQUIRED_EVENT})]


def _events(run_root: Path, run_id: str, event_types: frozenset[str] | set[str]) -> list[Any]:
    database = run_root.resolve() / ".agent-telemetry" / "telemetry.sqlite3"
    if not database.is_file():
        return []
    telemetry = TelemetryStore(run_root.resolve(), read_only=True)
    try:
        return list(telemetry.iter_events(run_id, event_types=event_types))
    finally:
        telemetry.close()


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _texts(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _calibration(value: object) -> str | None:
    if isinstance(value, dict) and isinstance(value.get("sha256"), str):
        return value["sha256"]
    return None


def _reference(value: object) -> dict[str, str] | None:
    if not isinstance(value, dict):
        return None
    chosen = {key: value[key] for key in _REFERENCE_KEYS if isinstance(value.get(key), str)}
    return chosen or None


def _problems(value: object) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    return [
        {key: item[key] for key in ("path", "state") if isinstance(item.get(key), str)}
        for item in value
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    ]
