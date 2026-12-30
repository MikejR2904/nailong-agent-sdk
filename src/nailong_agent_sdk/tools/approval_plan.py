# Copyright (c) 2026 David Michael Indraputra

"""Approve a bounded plan of calls once, so each call inside it needs no prompt of its own.

A plan lists what an agent intends to do: for each step the tool, the target patterns it may touch,
the argument values it must use, and how many calls it may make. A person approves the plan's
digest and the digest of the text they were shown, which they sign when the host registers their
key. While the plan is in force, a call that matches a step and is within its count gets an
approval of its own, decided by the plan's approver, through the same registry and the same
authorizer as any other, so the class the policy requires, the approvers it names and the
recording of each use all apply unchanged. A call that matches no step, exhausts one, arrives
after the plan expired or is made by another run is a deviation: it is recorded and left to an
ordinary approval. The plan never widens what the policy would let that approver decide.
"""

from __future__ import annotations

import json
import posixpath
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import Field, field_validator, model_validator

from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_hash, sha256_hex
from ..foundations.jcs import jcs_bytes
from ..observability.signers import CheckpointSigner
from ..observability.telemetry_models import (
    DecisionSource,
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from ..observability.telemetry_store import TelemetryStore
from .approvals import ApprovalRegistry, ApprovalRequest, ApproverKeyCheck
from .path_patterns import path_matches

PLAN_SCHEMA_VERSION = "agent-sdk-approval-plan-v1"
PLAN_APPROVED_EVENT = "approval.plan-approved"
PLAN_DEVIATION_EVENT = "approval.plan-deviation"
MAX_PLAN_STEPS = 200
MAX_DEVIATIONS_RECORDED = 1_000
ID_PATTERN = r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$"
_SHA256 = r"^[0-9a-f]{64}$"
_DRIVE = re.compile(r"^[A-Za-z]:")


class PlanStep(StrictModel):
    """One kind of call the plan allows: a tool, where it may act, with which arguments, how often.

    A step with no ``targets`` matches only a call that names no target path. ``targets`` are
    patterns matched against the path with separators as ``/``: ``*`` and ``?`` stay inside one
    folder, and ``**`` covers any depth. A call matches only when every path it names matches one
    of them, and a path that climbs out of the workspace never does.
    """

    id: str = Field(pattern=ID_PATTERN)
    tool: str = Field(min_length=1, max_length=128)
    targets: list[str] = Field(default_factory=list, max_length=50)
    arguments: dict[str, str | int | float | bool] = Field(default_factory=dict, max_length=20)
    max_calls: int = Field(ge=1, le=100_000)
    note: str | None = Field(default=None, max_length=500)

    @field_validator("targets")
    @classmethod
    def targets_are_patterns_inside_the_workspace(cls, value: list[str]) -> list[str]:
        for pattern in value:
            if not pattern.strip():
                raise ValueError("A target pattern is empty.")
            if _normal(pattern.replace("*", "x").replace("?", "x")) is None:
                raise ValueError(
                    f'Target pattern "{pattern}" is absolute or climbs out of the workspace.'
                )
        return value


class ApprovalPlan(StrictModel):
    """What a person approves in one decision: the steps, the caps and when it ends."""

    schema_version: str = PLAN_SCHEMA_VERSION
    plan_id: str = Field(pattern=ID_PATTERN)
    run_id: str | None = Field(default=None, min_length=1)
    created_by: str = Field(min_length=1, max_length=128)
    steps: list[PlanStep] = Field(min_length=1, max_length=MAX_PLAN_STEPS)
    max_total_calls: int | None = Field(default=None, ge=1)
    expires_at_utc: str | None = None

    @model_validator(mode="after")
    def steps_are_distinct_and_the_expiry_is_a_time(self) -> ApprovalPlan:
        names = [step.id for step in self.steps]
        repeated = sorted({name for name in names if names.count(name) > 1})
        if repeated:
            raise ValueError(f"Plan step ids must be distinct; repeated: {repeated}.")
        if self.expires_at_utc is not None and _moment(self.expires_at_utc) is None:
            raise ValueError(
                f'expires_at_utc "{self.expires_at_utc}" is not a timestamp with a UTC offset.'
            )
        return self

    @property
    def digest(self) -> str:
        return canonical_hash(self.model_dump(mode="json"))

    @property
    def total_calls(self) -> int:
        capped = sum(step.max_calls for step in self.steps)
        return capped if self.max_total_calls is None else min(capped, self.max_total_calls)


def render_plan(plan: ApprovalPlan) -> str:
    """The text a person is shown to approve, built only from the plan so it is reproducible."""

    lines = [
        f"Plan {plan.plan_id} by {plan.created_by}",
        f"Run: {plan.run_id or 'any'}",
        f"Expires: {plan.expires_at_utc or 'never'}",
        f"At most {plan.total_calls} call(s) in all.",
    ]
    for tool in dict.fromkeys(step.tool for step in plan.steps):
        lines.append(f"{tool}:")
        for step in (item for item in plan.steps if item.tool == tool):
            where = ", ".join(step.targets) if step.targets else "no target path"
            using = (
                "; with " + json.dumps(step.arguments, sort_keys=True, separators=(",", ":"))
                if step.arguments
                else ""
            )
            note = f" ({step.note})" if step.note else ""
            lines.append(f"  [{step.id}] up to {step.max_calls} call(s) on {where}{using}{note}")
    return "\n".join(lines)


def rendered_sha256(plan: ApprovalPlan) -> str:
    return sha256_hex(render_plan(plan))


def plan_decision_message(plan_sha256: str, rendered: str, decided_by: str) -> bytes:
    """The bytes a person signs to approve a plan: its digest, the digest of the text shown."""

    return jcs_bytes(
        {
            "kind": "approval-plan",
            "plan_sha256": plan_sha256,
            "rendered_sha256": rendered,
            "approved": True,
            "decided_by": decided_by,
        }
    )


class PlanDecision(StrictModel):
    """A person's approval of one plan: which plan, which text they saw, who and in what class."""

    plan_sha256: str = Field(pattern=_SHA256)
    rendered_sha256: str = Field(pattern=_SHA256)
    decided_by: str = Field(min_length=1, max_length=128)
    authority: TelemetryAuthority
    rule: str | None = None
    signature: str | None = None
    decided_at_utc: str

    def source(self) -> DecisionSource:
        return DecisionSource(
            authority=self.authority, identifier=self.decided_by, rule=self.rule, signature=None
        )

    def signing_source(self) -> DecisionSource:
        return DecisionSource(
            authority=self.authority,
            identifier=self.decided_by,
            rule=self.rule,
            signature=self.signature,
        )


def approve_plan(
    plan: ApprovalPlan,
    decided_by: str,
    *,
    authority: TelemetryAuthority = TelemetryAuthority.HUMAN,
    signer: CheckpointSigner | None = None,
    rule: str | None = None,
    now: datetime | None = None,
) -> PlanDecision:
    """Approve a plan as shown by ``render_plan``, signing with the decider's own key if given."""

    digest, shown = plan.digest, rendered_sha256(plan)
    return PlanDecision(
        plan_sha256=digest,
        rendered_sha256=shown,
        decided_by=decided_by,
        authority=authority,
        rule=rule,
        signature=None
        if signer is None
        else signer.sign(plan_decision_message(digest, shown, decided_by)),
        decided_at_utc=(now or datetime.now(UTC)).isoformat(),
    )


class PlanEventSink(Protocol):
    def record(
        self, event_type: str, run_id: str, node_id: str, payload: dict[str, Any]
    ) -> None: ...


class TelemetryPlanSink:
    """Writes the plan's approval and each deviation into the hash-chained telemetry ledger."""

    def __init__(self, telemetry: TelemetryStore) -> None:
        self._telemetry = telemetry

    def record(self, event_type: str, run_id: str, node_id: str, payload: dict[str, Any]) -> None:
        self._telemetry.emit(
            event_type,
            TelemetryContext(run_id=run_id, node_id=node_id, task_id=node_id),
            actor=TelemetryActor(kind="approval-plan", identifier="approval-plan", role="runtime"),
            authority=TelemetryAuthority.SYSTEM,
            status="recorded",
            payload=payload,
        )


class PlanEnforcer:
    """Holds an approved plan and grants an approval to each call that fits it.

    The plan's approval is checked on construction: it must name this plan and the text that
    ``render_plan`` gives, and, with ``approver_keys``, carry a valid signature of the decider.
    """

    def __init__(
        self,
        plan: ApprovalPlan,
        decision: PlanDecision,
        *,
        approver_keys: ApproverKeyCheck | None = None,
        sink: PlanEventSink | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if decision.plan_sha256 != plan.digest:
            raise ValueError(
                f'The approval is for plan {decision.plan_sha256[:12]}, not plan "{plan.plan_id}" '
                f"({plan.digest[:12]})."
            )
        shown = rendered_sha256(plan)
        if decision.rendered_sha256 != shown:
            raise ValueError(
                f"The approver saw text {decision.rendered_sha256[:12]}, not the plan's rendering "
                f"{shown[:12]}, so what they approved is not what is enforced."
            )
        if approver_keys is not None:
            problem = approver_keys.problem(
                decision.signing_source(),
                plan_decision_message(decision.plan_sha256, shown, decision.decided_by),
            )
            if problem is not None:
                raise ValueError(f'The approval of plan "{plan.plan_id}" was refused: {problem}.')
        self._plan = plan
        self._decision = decision
        self._sink = sink
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.Lock()
        self._used: dict[str, int] = {}
        self._total = 0
        self._announced = False
        self.deviations: list[dict[str, Any]] = []
        self.deviation_count = 0

    @property
    def plan(self) -> ApprovalPlan:
        return self._plan

    @property
    def decision(self) -> PlanDecision:
        return self._decision

    @property
    def digest(self) -> str:
        return self._plan.digest

    def used(self) -> dict[str, int]:
        with self._lock:
            return dict(self._used)

    def announce(self, run_id: str, node_id: str) -> None:
        """Record the approved plan in the ledger, once."""

        with self._lock:
            if self._announced or self._sink is None:
                return
            self._announced = True
        self._sink.record(
            PLAN_APPROVED_EVENT,
            run_id,
            node_id,
            {
                "plan": self._plan.model_dump(mode="json"),
                "decision": self._decision.model_dump(mode="json"),
            },
        )

    def admit(
        self,
        registry: ApprovalRegistry,
        *,
        run_id: str,
        node_id: str,
        tool: str,
        capability: str,
        arguments: Mapping[str, Any],
        paths: Sequence[str],
        paths_known: bool,
        digest: str | None,
        required_class: str | None,
        required_rule: str | None,
        required_approvers: list[str] | None,
    ) -> ApprovalRequest | None:
        """An approval for this call when the plan covers it, else None after recording why not.

        The approval is single-use and decided by the plan's approver, so the registry still
        checks the class and the approvers the policy requires. When that check fails the call is
        left as an ordinary pending request for someone with the authority to answer.
        """

        self.announce(run_id, node_id)
        with self._lock:
            reason = self._refusal(run_id)
            step = None
            if reason is None:
                step = self._match(tool, arguments, paths, paths_known)
                if step is None:
                    reason = f'no step of plan "{self._plan.plan_id}" matches this call'
                elif self._used.get(step.id, 0) >= step.max_calls:
                    reason = f'step "{step.id}" is used up ({step.max_calls} call(s))'
                    step = None
                elif self._total >= self._plan.total_calls:
                    reason = f"the plan's {self._plan.total_calls} call(s) are used up"
                    step = None
            if step is None:
                self._deviate(run_id, node_id, tool, capability, reason or "no step matches")
                return None
            registry.trust_plan(self.digest)
            request = registry.request(
                run_id,
                node_id,
                capability,
                f'Covered by plan "{self._plan.plan_id}" step "{step.id}".',
                arguments_digest=digest,
                single_use=True,
                required_class=required_class,
                required_rule=required_rule,
                required_approvers=required_approvers,
                plan_sha256=self.digest,
                plan_step=step.id,
            )
            try:
                granted = registry.submit(
                    request.approval_id,
                    True,
                    f'Plan "{self._plan.plan_id}" approved by {self._decision.decided_by}.',
                    source=self._decision.source(),
                )
            except ValueError as error:
                self._deviate(run_id, node_id, tool, capability, str(error))
                return None
            self._used[step.id] = self._used.get(step.id, 0) + 1
            self._total += 1
            return granted

    def _refusal(self, run_id: str) -> str | None:
        plan = self._plan
        if plan.run_id is not None and plan.run_id != run_id:
            return f'the plan is for run "{plan.run_id}", not "{run_id}"'
        if plan.expires_at_utc is not None:
            ended = _moment(plan.expires_at_utc)
            if ended is not None and self._clock() >= ended:
                return f"the plan expired at {plan.expires_at_utc}"
        return None

    def _match(
        self,
        tool: str,
        arguments: Mapping[str, Any],
        paths: Sequence[str],
        paths_known: bool,
    ) -> PlanStep | None:
        for step in self._plan.steps:
            if step.tool != tool:
                continue
            if any(arguments.get(name) != value for name, value in step.arguments.items()):
                continue
            if not _covers(step.targets, paths, paths_known):
                continue
            return step
        return None

    def _deviate(self, run_id: str, node_id: str, tool: str, capability: str, reason: str) -> None:
        self.deviation_count += 1
        record = {
            "plan_sha256": self.digest,
            "plan_id": self._plan.plan_id,
            "tool": tool,
            "capability": capability,
            "reason": reason,
        }
        if len(self.deviations) < MAX_DEVIATIONS_RECORDED:
            self.deviations.append(record)
            if self._sink is not None:
                self._sink.record(PLAN_DEVIATION_EVENT, run_id, node_id, record)


def _covers(patterns: Sequence[str], paths: Sequence[str], paths_known: bool) -> bool:
    if not patterns:
        return paths_known and not paths
    if not paths_known or not paths:
        return False
    for path in paths:
        normal = _normal(path)
        if normal is None:
            return False
        if not any(path_matches(normal, _normal(pattern) or pattern) for pattern in patterns):
            return False
    return True


def _normal(path: str) -> str | None:
    text = path.replace("\\", "/")
    if text.startswith("/") or _DRIVE.match(text):
        return None
    cleaned = posixpath.normpath(text)
    if cleaned == ".." or cleaned.startswith("../"):
        return None
    return cleaned


def _moment(value: str) -> datetime | None:
    try:
        found = datetime.fromisoformat(value)
    except ValueError:
        return None
    return found if found.tzinfo is not None else None
