# Copyright (c) 2026 David Michael Indraputra

"""Typed approval gates for state-changing harness actions."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from pydantic import Field

from ..foundations.atomic_io import (
    exclusive_file_lock,
    read_text_retrying,
    replace_atomic,
    unique_temporary_path,
)
from ..foundations.contracts import StrictModel
from ..foundations.jcs import jcs_bytes
from ..foundations.logging import get_logger
from ..observability.telemetry_models import DecisionSource, TelemetryAuthority
from .authorization_policy import DeciderClass, class_of

_logger = get_logger("approvals")


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVOKED = "revoked"
    CONSUMED = "consumed"


class ApprovalRequest(StrictModel):
    approval_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    node_id: str = Field(min_length=1)
    capability: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    status: ApprovalStatus = ApprovalStatus.PENDING
    decision_reason: str | None = None
    decided_by: str | None = None
    decision_authority: TelemetryAuthority | None = None
    arguments_digest: str | None = None
    single_use: bool = False
    decided_at: str | None = None
    rule_id: str | None = None
    required_class: str | None = None
    required_rule: str | None = None
    required_approvers: list[str] | None = None
    decision_signature: str | None = None
    plan_sha256: str | None = None
    plan_step: str | None = None


class ApprovalEventKind(StrEnum):
    REQUESTED = "requested"
    GRANTED = "granted"
    REJECTED = "rejected"
    REVOKED = "revoked"
    CONSUMED = "consumed"
    USED = "used"
    EXPIRED = "expired"
    DENIED = "denied"


class ApprovalEvent(StrictModel):
    """One structured record of what happened to an approval or to a call it governs."""

    kind: ApprovalEventKind
    run_id: str = Field(min_length=1)
    node_id: str = Field(min_length=1)
    capability: str = Field(min_length=1)
    approval_id: str | None = None
    tool: str | None = None
    tool_call_id: str | None = None
    reason: str | None = None
    decided_by: str | None = None
    decision_authority: TelemetryAuthority | None = None
    arguments_digest: str | None = None
    single_use: bool = False
    binding: str | None = None
    side_effect: str | None = None
    rule_id: str | None = None
    required_class: str | None = None
    required_rule: str | None = None
    decision_signature: str | None = None
    plan_sha256: str | None = None
    plan_step: str | None = None
    signer_id: str | None = None
    signature: str | None = None

    def signed_message(self) -> bytes:
        """The bytes a signature covers: every field but the signature, in JCS.

        The plan fields are left out when empty, so an event signed before they existed still
        verifies.
        """

        left_out = {"signature"}
        if self.plan_sha256 is None and self.plan_step is None:
            left_out |= {"plan_sha256", "plan_step"}
        return jcs_bytes(self.model_dump(mode="json", exclude=left_out))


class ApprovalEventSink(Protocol):
    def record(self, event: ApprovalEvent) -> None: ...


class ApproverKeyCheck(Protocol):
    def problem(self, source: DecisionSource | None, message: bytes) -> str | None: ...


class _PersistedApprovals(StrictModel):
    schema_version: str = "approvals-v1"
    next_id: int = Field(ge=1)
    requests: list[ApprovalRequest] = Field(default_factory=list)


class ApprovalRegistry:
    """Own approval state as typed data rather than conversation text."""

    def __init__(
        self,
        path: Path | None = None,
        *,
        sink: ApprovalEventSink | None = None,
        approver_keys: ApproverKeyCheck | None = None,
    ) -> None:
        self._path = path
        self._sink = sink
        self._approver_keys = approver_keys
        self._verified_plans: set[str] = set()
        self._lock = threading.RLock()
        self._requests: dict[str, ApprovalRequest] = {}
        self._next_id = 1
        self._fingerprint: tuple[int, int] | None = None
        self._changed = False
        self._refresh()

    def trust_plan(self, plan_sha256: str) -> None:
        """Accept grants under this plan without a signature on each request.

        Only a caller that has checked the plan's own approval, signature included, may call this;
        a request that names a plan not trusted here is checked like any other.
        """

        with self._lock:
            self._verified_plans.add(plan_sha256)

    @property
    def sink(self) -> ApprovalEventSink | None:
        return self._sink

    def record_event(self, event: ApprovalEvent, *, strict: bool = False) -> None:
        """Hand an event to the sink; ``strict`` lets a recording failure reach the caller."""

        if self._sink is None:
            return
        try:
            self._sink.record(event)
        except Exception as error:
            if strict:
                raise
            _logger.warning(
                'The %s event of approval "%s" could not be recorded: %s: %s',
                event.kind.value,
                event.approval_id,
                type(error).__name__,
                error,
            )

    def _announce(
        self, request: ApprovalRequest, kind: ApprovalEventKind, reason: str | None = None
    ) -> None:
        self.record_event(event_of(request, kind, reason))

    def request(
        self,
        run_id: str,
        node_id: str,
        capability: str,
        reason: str,
        *,
        arguments_digest: str | None = None,
        single_use: bool = False,
        required_class: str | None = None,
        required_rule: str | None = None,
        required_approvers: list[str] | None = None,
        plan_sha256: str | None = None,
        plan_step: str | None = None,
    ) -> ApprovalRequest:
        with self._transaction():
            for existing in self._matching(run_id, node_id, capability):
                if (
                    existing.status is ApprovalStatus.PENDING
                    and existing.arguments_digest == arguments_digest
                    and existing.single_use == single_use
                    and existing.required_class == required_class
                    and existing.required_rule == required_rule
                    and existing.required_approvers == required_approvers
                    and existing.plan_sha256 == plan_sha256
                    and existing.plan_step == plan_step
                ):
                    return existing
            request = ApprovalRequest(
                approval_id=f"approval-{self._next_id}",
                run_id=run_id,
                node_id=node_id,
                capability=capability,
                reason=reason,
                arguments_digest=arguments_digest,
                single_use=single_use,
                required_class=required_class,
                required_rule=required_rule,
                required_approvers=required_approvers,
                plan_sha256=plan_sha256,
                plan_step=plan_step,
            )
            self._next_id += 1
            self._requests[request.approval_id] = request
            self._changed = True
        self._announce(request, ApprovalEventKind.REQUESTED, reason)
        return request

    def submit(
        self,
        approval_id: str,
        approved: bool,
        reason: str | None = None,
        *,
        source: DecisionSource | None = None,
    ) -> ApprovalRequest:
        updated = self._decide(
            approval_id,
            ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED,
            reason,
            source,
        )
        self._announce(
            updated,
            ApprovalEventKind.GRANTED if approved else ApprovalEventKind.REJECTED,
            reason,
        )
        return updated

    def expire(
        self,
        approval_id: str,
        reason: str,
        *,
        source: DecisionSource | None = None,
    ) -> ApprovalRequest:
        """Reject a request nobody decided in time; the record shows it expired, not refused."""

        updated = self._decide(approval_id, ApprovalStatus.REJECTED, reason, source)
        self._announce(updated, ApprovalEventKind.EXPIRED, reason)
        return updated

    def _decide(
        self,
        approval_id: str,
        status: ApprovalStatus,
        reason: str | None,
        source: DecisionSource | None,
    ) -> ApprovalRequest:
        with self._transaction():
            request = self._requests.get(approval_id)
            if request is None:
                raise ValueError(f'Approval request "{approval_id}" is unknown.')
            if request.status is not ApprovalStatus.PENDING:
                raise ValueError(
                    f'Approval request "{approval_id}" already has the decision '
                    f'"{request.status.value}".'
                )
            if status is ApprovalStatus.APPROVED:
                _require_class(request, source)
                if request.plan_sha256 not in self._verified_plans:
                    self._require_signature(request, source)
            updated = request.model_copy(
                update={
                    "status": status,
                    "decision_reason": reason,
                    "decided_by": source.identifier if source is not None else None,
                    "decision_authority": source.authority if source is not None else None,
                    "decided_at": datetime.now(UTC).isoformat(),
                    "rule_id": source.rule if source is not None else None,
                    "decision_signature": source.signature if source is not None else None,
                }
            )
            self._requests[approval_id] = updated
            self._changed = True
        return updated

    def _require_signature(self, request: ApprovalRequest, source: DecisionSource | None) -> None:
        problem = self._signature_problem(request, source)
        if problem is not None:
            raise ValueError(f'Approval request "{request.approval_id}" was refused: {problem}.')

    def unproven(self, request: ApprovalRequest) -> str | None:
        """Why an approved request cannot be trusted now, or None.

        Approvals kept in a file can be edited there, so with approver keys the signature is
        checked again when the approval is used, not only when it was given.
        """

        if self._approver_keys is None or request.status is not ApprovalStatus.APPROVED:
            return None
        if request.plan_sha256 is not None and request.plan_sha256 in self._verified_plans:
            return None
        source = (
            None
            if request.decision_authority is None
            else DecisionSource(
                authority=request.decision_authority,
                identifier=request.decided_by,
                rule=request.rule_id,
                signature=request.decision_signature,
            )
        )
        return self._signature_problem(request, source)

    def _signature_problem(
        self, request: ApprovalRequest, source: DecisionSource | None
    ) -> str | None:
        if self._approver_keys is None:
            return None
        from .decision_signatures import request_decision_message

        who = "" if source is None or source.identifier is None else source.identifier
        return self._approver_keys.problem(source, request_decision_message(request, True, who))

    def revoke(
        self,
        approval_id: str,
        reason: str,
        *,
        source: DecisionSource | None = None,
    ) -> ApprovalRequest:
        with self._transaction():
            request = self._requests.get(approval_id)
            if request is None:
                raise ValueError(f'Approval request "{approval_id}" is unknown.')
            if request.status not in {ApprovalStatus.PENDING, ApprovalStatus.APPROVED}:
                raise ValueError(
                    f'Approval request "{approval_id}" has the decision '
                    f'"{request.status.value}" and cannot be revoked.'
                )
            updated = request.model_copy(
                update={
                    "status": ApprovalStatus.REVOKED,
                    "decision_reason": reason,
                    "decided_by": source.identifier if source is not None else request.decided_by,
                    "decision_authority": (
                        source.authority if source is not None else request.decision_authority
                    ),
                    "rule_id": source.rule if source is not None else request.rule_id,
                }
            )
            self._requests[approval_id] = updated
            self._changed = True
        self._announce(updated, ApprovalEventKind.REVOKED, reason)
        return updated

    def consume(self, approval_id: str) -> bool:
        """Use an approval once: a single-use approval turns ``CONSUMED``, others stay approved."""

        with self._transaction():
            request = self._requests.get(approval_id)
            if request is None or request.status is not ApprovalStatus.APPROVED:
                return False
            if self.unproven(request) is not None:
                return False
            if request.single_use:
                self._requests[approval_id] = request.model_copy(
                    update={"status": ApprovalStatus.CONSUMED}
                )
                self._changed = True
            return True

    def get(self, approval_id: str) -> ApprovalRequest | None:
        with self._lock:
            self._refresh()
            return self._requests.get(approval_id)

    def find(
        self,
        run_id: str,
        node_id: str,
        capability: str,
        arguments_digest: str | None = None,
    ) -> ApprovalRequest | None:
        with self._lock:
            self._refresh()
            matching = [
                request
                for request in self._matching(run_id, node_id, capability)
                if request.arguments_digest in {None, arguments_digest}
            ]
            return matching[-1] if matching else None

    def list(self, run_id: str | None = None) -> list[ApprovalRequest]:
        with self._lock:
            self._refresh()
            values = self._requests.values()
            if run_id is not None:
                values = (request for request in values if request.run_id == run_id)
            return sorted(values, key=_approval_order)

    def _matching(self, run_id: str, node_id: str, capability: str) -> list[ApprovalRequest]:
        return sorted(
            (
                request
                for request in self._requests.values()
                if request.run_id == run_id
                and request.node_id == node_id
                and request.capability == capability
            ),
            key=_approval_order,
        )

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        with self._lock:
            path = self._path
            self._changed = False
            if path is None:
                yield
                return
            with exclusive_file_lock(
                path.with_suffix(".lock"), timeout_code="APPROVAL_LOCK_TIMEOUT"
            ):
                self._load(path)
                yield
                if self._changed:
                    self._save(path)

    def _refresh(self) -> None:
        path = self._path
        if path is None:
            return
        try:
            status = path.stat()
        except FileNotFoundError:
            return
        if self._fingerprint != (status.st_mtime_ns, status.st_size):
            self._load(path)

    def _load(self, path: Path) -> None:
        try:
            status = path.stat()
        except FileNotFoundError:
            return
        persisted = _PersistedApprovals.model_validate_json(read_text_retrying(path))
        self._requests = {request.approval_id: request for request in persisted.requests}
        self._next_id = persisted.next_id
        self._fingerprint = (status.st_mtime_ns, status.st_size)

    def _save(self, path: Path) -> None:
        persisted = _PersistedApprovals(
            next_id=self._next_id, requests=sorted(self._requests.values(), key=_approval_order)
        )
        temporary = unique_temporary_path(path)
        temporary.write_text(persisted.model_dump_json(indent=2), encoding="utf-8")
        replace_atomic(temporary, path)
        status = path.stat()
        self._fingerprint = (status.st_mtime_ns, status.st_size)


def _approval_order(request: ApprovalRequest) -> tuple[int, str]:
    number = request.approval_id.rpartition("-")[2]
    return (int(number) if number.isdigit() else 0, request.approval_id)


def event_of(
    request: ApprovalRequest,
    kind: ApprovalEventKind,
    reason: str | None = None,
    *,
    tool: str | None = None,
    tool_call_id: str | None = None,
    binding: str | None = None,
    side_effect: str | None = None,
) -> ApprovalEvent:
    return ApprovalEvent(
        kind=kind,
        run_id=request.run_id,
        node_id=request.node_id,
        capability=request.capability,
        approval_id=request.approval_id,
        tool=tool,
        tool_call_id=tool_call_id,
        reason=reason,
        decided_by=request.decided_by,
        decision_authority=request.decision_authority,
        arguments_digest=request.arguments_digest,
        single_use=request.single_use,
        binding=binding,
        side_effect=side_effect,
        rule_id=request.rule_id,
        required_class=request.required_class,
        required_rule=request.required_rule,
        decision_signature=request.decision_signature,
        plan_sha256=request.plan_sha256,
        plan_step=request.plan_step,
    )


def _require_class(request: ApprovalRequest, source: DecisionSource | None) -> None:
    if request.required_class is None:
        return
    needed = DeciderClass(request.required_class)
    rule = request.required_rule or "the policy"
    if source is None:
        raise ValueError(
            f'Approval request "{request.approval_id}" needs a {needed.value} decision under '
            f'rule "{rule}"; the decision names no authority class.'
        )
    given = class_of(source.authority)
    who = source.identifier or "the decider"
    if given.rank < needed.rank:
        raise ValueError(
            f'Approval request "{request.approval_id}" needs a {needed.value} decision under '
            f'rule "{rule}"; {who} decides as {given.value}.'
        )
    allowed = request.required_approvers
    if allowed is not None and source.identifier not in allowed:
        raise ValueError(
            f'Approval request "{request.approval_id}" may be decided under rule "{rule}" only '
            f"by {', '.join(allowed) or 'nobody'}; {who} is not one of them."
        )
