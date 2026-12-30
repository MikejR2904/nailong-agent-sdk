# Copyright (c) 2026 David Michael Indraputra

"""The capability, path and approval check every governed tool call passes before it runs.

``CapabilityToolAuthorizer`` is the one implementation of that check. ``BaseAgent`` consults it
at the shared dispatch boundary, ahead of whichever ``ToolExecutor`` the host supplied, and
``HarnessToolExecutor`` consults the same object, so the decision does not depend on which
executor carries the call out.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol

from ..foundations.contracts import AgentFailure, ToolDefinition, ToolExecutionResult
from ..foundations.hashing import canonical_hash
from .approvals import (
    ApprovalEvent,
    ApprovalEventKind,
    ApprovalRegistry,
    ApprovalRequest,
    ApprovalStatus,
    event_of,
)
from .authorization_policy import CallFeatures, EffectivePolicy, Requirement, shortfall
from .policy import CapabilityPolicy, PolicyDecision, SideEffectClass
from .tools import ToolAuthorization, ToolInvocationContext

UNREGISTERED_CAPABILITY = "unregistered"


class ApprovalBinding(StrEnum):
    """What an approval is tied to: the capability, the capability and target, or the exact call."""

    CAPABILITY = "capability"
    TARGET = "target"
    ARGUMENTS = "arguments"


DEFAULT_APPROVAL_BINDING: Mapping[SideEffectClass, ApprovalBinding] = MappingProxyType(
    {
        SideEffectClass.READ_ONLY: ApprovalBinding.CAPABILITY,
        SideEffectClass.MUTATING: ApprovalBinding.TARGET,
        SideEffectClass.PROCESS: ApprovalBinding.ARGUMENTS,
        SideEffectClass.DESTRUCTIVE: ApprovalBinding.ARGUMENTS,
    }
)


class RegisteredToolLike(Protocol):
    @property
    def capability(self) -> str: ...

    @property
    def side_effect(self) -> SideEffectClass: ...

    @property
    def target_arguments(self) -> tuple[str, ...]: ...


class AuthorizationScope(Protocol):
    """The run-level facts an authorization depends on; read live, never copied."""

    @property
    def run_id(self) -> str: ...

    @property
    def node_id(self) -> str: ...

    @property
    def role(self) -> str: ...

    @property
    def run_root(self) -> Path: ...

    @property
    def policy(self) -> CapabilityPolicy: ...

    @property
    def approvals(self) -> ApprovalRegistry: ...

    @property
    def approval_ids_by_capability(self) -> Mapping[str, str]: ...

    @property
    def bind_approvals_to_arguments(self) -> bool: ...

    @property
    def single_use_capabilities(self) -> Collection[str]: ...

    @property
    def approval_binding(self) -> Mapping[SideEffectClass, ApprovalBinding]: ...

    @property
    def approval_max_age_seconds(self) -> float | None: ...

    @property
    def authorization_policy(self) -> EffectivePolicy | None: ...


def binding_digest(
    binding: ApprovalBinding,
    tool_name: str,
    arguments: dict[str, Any],
    target_arguments: Sequence[str] = (),
) -> str | None:
    """The digest an approval is bound to, or None when it covers the whole capability; a
    target binding falls back to the exact arguments when the tool declares no target."""

    if binding is ApprovalBinding.CAPABILITY:
        return None
    if binding is ApprovalBinding.TARGET:
        targets = sorted(requested_paths(target_arguments, arguments))
        if targets:
            return canonical_hash({"tool": tool_name, "targets": targets})
    return canonical_hash({"tool": tool_name, "arguments": arguments})


def _age_seconds(decided_at: str | None) -> float | None:
    if decided_at is None:
        return None
    try:
        decided = datetime.fromisoformat(decided_at)
    except ValueError:
        return None
    if decided.tzinfo is None:
        return None
    return (datetime.now(UTC) - decided).total_seconds()


def requested_paths(target_arguments: Sequence[str], arguments: dict[str, Any]) -> list[str]:
    """The paths a call names in the arguments its tool declares as targets."""

    return [
        value
        for name in target_arguments
        if isinstance(value := arguments.get(name), str) and value.strip()
    ]


def _targets_of(registered: RegisteredToolLike) -> tuple[str, ...]:
    return tuple(getattr(registered, "target_arguments", ()))


class CapabilityToolAuthorizer:
    """Authorize one call: closed registry, role grant, paths, then a typed approval.

    A state-changing call is allowed only after its approval is consumed inside the registry's
    transaction, so a single-use approval allows one call however many run at once, and an
    approval that was revoked, used up or granted for other arguments allows none. Every denial,
    and every consumption of a single-use approval, is recorded through the registry's sink;
    a consumption that cannot be recorded refuses the call.
    """

    def __init__(
        self,
        resolve: Callable[[str], RegisteredToolLike | None],
        scope: AuthorizationScope,
    ) -> None:
        self._resolve = resolve
        self._scope = scope

    def authorize(self, tool: ToolDefinition, context: ToolInvocationContext) -> ToolAuthorization:
        scope = self._scope
        registered = self._resolve(tool.name)
        if registered is None:
            failure = AgentFailure(
                code="HARNESS_TOOL_UNKNOWN",
                message=f'No harness tool named "{tool.name}" exists.',
                details={"tool": tool.name},
            )
            self._deny_event(UNREGISTERED_CAPABILITY, tool, context, failure.message)
            return self._refusal(
                tool,
                context,
                None,
                ToolExecutionResult(status="failed", error=failure.message, failure=failure),
            )
        capability = registered.capability
        arguments = context.call.arguments
        single_use = capability in scope.single_use_capabilities
        guard = getattr(scope, "delegation", None)
        if guard is not None:
            held = _targets_of(registered)
            problem = guard.admit(
                tool=tool.name,
                capability=capability,
                side_effect=registered.side_effect.value,
                paths=requested_paths(held, arguments),
                paths_known=bool(held),
            )
            if problem is not None:
                return self._denied(tool, context, capability, problem, None)
        required, features = self._required(registered, tool, arguments, context.call.id)
        if guard is not None:
            required = guard.raised(required, registered.side_effect.value)
        binding = self._binding(
            registered.side_effect, single_use or (required is not None and required.bind_content)
        )
        targets = _targets_of(registered)
        digest = binding_digest(binding, tool.name, arguments, targets)
        approval = self._approval_for(capability, digest)
        approval = self._planned(
            approval, registered, tool, arguments, capability, digest, required
        )
        foreign = self._foreign(approval)
        if foreign is not None:
            return self._denied(tool, context, capability, foreign, approval)
        unproven = None if approval is None else scope.approvals.unproven(approval)
        if approval is not None and unproven is not None:
            return self._denied(
                tool,
                context,
                capability,
                f'Approval "{approval.approval_id}" is stored as approved, but {unproven}.',
                approval,
            )
        approval = self._unless_expired(approval, tool, context)
        approval = self._sufficient(approval, required, capability, digest)
        decision = scope.policy.evaluate(
            role=scope.role,
            capability=capability,
            side_effect=registered.side_effect,
            run_root=scope.run_root,
            requested_paths=requested_paths(targets, arguments),
            approval=approval,
            arguments_digest=digest,
        )
        gap = self._gap(approval, required)
        if decision.allowed and gap is not None:
            decision = PolicyDecision(allowed=False, reason=gap, approval_required=True)
        if decision.allowed and required is not None and features is not None:
            failed = self._failed_checks(required, features)
            if failed is not None:
                return self._denied(tool, context, capability, failed, approval)
        if (
            decision.allowed
            and approval is not None
            and registered.side_effect is not SideEffectClass.READ_ONLY
        ):
            decision = self._consume(
                approval, tool, context, capability, decision, binding, registered.side_effect
            )
        if decision.allowed:
            return ToolAuthorization(
                allowed=True,
                tool=tool.name,
                call_id=context.call.id,
                issuer=self,
                capability=capability,
                approval_id=None if approval is None else approval.approval_id,
            )
        if decision.approval_required:
            request = (
                approval
                if approval is not None and approval.status is ApprovalStatus.PENDING
                else scope.approvals.request(
                    scope.run_id,
                    scope.node_id,
                    capability,
                    decision.reason,
                    arguments_digest=digest,
                    single_use=single_use,
                    required_class=None if required is None else required.cls.value,
                    required_rule=None if required is None else required.rule_id,
                    required_approvers=(
                        None
                        if required is None or required.approvers is None
                        else list(required.approvers)
                    ),
                )
            )
            return self._refusal(
                tool,
                context,
                capability,
                ToolExecutionResult(
                    status="blocked",
                    output={"approval_id": request.approval_id, "capability": capability},
                    error=decision.reason,
                    failure=AgentFailure(
                        code="TOOL_APPROVAL_REQUIRED",
                        message=decision.reason,
                        details={
                            "tool": tool.name,
                            "capability": capability,
                            "approval_id": request.approval_id,
                        },
                    ),
                ),
                request.approval_id,
            )
        return self._denied(tool, context, capability, decision.reason, approval)

    def _planned(
        self,
        approval: ApprovalRequest | None,
        registered: RegisteredToolLike,
        tool: ToolDefinition,
        arguments: dict[str, Any],
        capability: str,
        digest: str | None,
        required: Requirement | None,
    ) -> ApprovalRequest | None:
        plan = getattr(self._scope, "approval_plan", None)
        if plan is None or registered.side_effect is SideEffectClass.READ_ONLY:
            return approval
        if (
            approval is not None
            and approval.status is ApprovalStatus.APPROVED
            and self._gap(approval, required) is None
        ):
            return approval
        scope = self._scope
        targets = _targets_of(registered)
        granted = plan.admit(
            scope.approvals,
            run_id=scope.run_id,
            node_id=scope.node_id,
            tool=tool.name,
            capability=capability,
            arguments=arguments,
            paths=requested_paths(targets, arguments),
            paths_known=bool(targets),
            digest=digest,
            required_class=None if required is None else required.cls.value,
            required_rule=None if required is None else required.rule_id,
            required_approvers=(
                None if required is None or required.approvers is None else list(required.approvers)
            ),
        )
        return approval if granted is None else granted

    def _required(
        self,
        registered: RegisteredToolLike,
        tool: ToolDefinition,
        arguments: dict[str, Any],
        call_id: str = "",
    ) -> tuple[Requirement | None, CallFeatures | None]:
        policy = self._scope.authorization_policy
        if policy is None or registered.side_effect is SideEffectClass.READ_ONLY:
            return None, None
        targets = _targets_of(registered)
        features = CallFeatures(
            tool=tool.name,
            capability=registered.capability,
            side_effect=registered.side_effect.value,
            paths=tuple(requested_paths(targets, arguments)),
            arguments=arguments,
            paths_known=bool(targets),
            role=self._scope.role,
            call_id=call_id,
        )
        return policy.required_for(features), features

    def _failed_checks(self, required: Requirement, features: CallFeatures) -> str | None:
        policy = self._scope.authorization_policy
        if policy is None or not required.checks:
            return None
        failed = policy.failed_checks(required, features)
        if not failed:
            return None
        return (
            f'Rule "{required.rule_id}" of policy "{required.policy_id}" needs its checks to pass '
            f"as well as a decision: {'; '.join(failed)}."
        )

    def _sufficient(
        self,
        approval: ApprovalRequest | None,
        required: Requirement | None,
        capability: str,
        digest: str | None,
    ) -> ApprovalRequest | None:
        if self._gap(approval, required) is None:
            return approval
        scope = self._scope
        later = scope.approvals.find(scope.run_id, scope.node_id, capability, digest)
        if later is not None and self._gap(later, required) is None:
            return later
        return approval

    @staticmethod
    def _gap(approval: ApprovalRequest | None, required: Requirement | None) -> str | None:
        if approval is None or required is None or approval.status is not ApprovalStatus.APPROVED:
            return None
        return shortfall(required, approval.decision_authority, approval.decided_by)

    def _binding(self, side_effect: SideEffectClass, single_use: bool) -> ApprovalBinding:
        scope = self._scope
        if single_use or scope.bind_approvals_to_arguments:
            return ApprovalBinding.ARGUMENTS
        return scope.approval_binding.get(side_effect, ApprovalBinding.ARGUMENTS)

    def _unless_expired(
        self,
        approval: ApprovalRequest | None,
        tool: ToolDefinition,
        context: ToolInvocationContext,
    ) -> ApprovalRequest | None:
        limit = self._scope.approval_max_age_seconds
        if approval is None or limit is None or approval.status is not ApprovalStatus.APPROVED:
            return approval
        age = _age_seconds(approval.decided_at)
        if age is not None and age <= limit:
            return approval
        if age is None:
            reason = (
                f'Approval "{approval.approval_id}" has no readable decision time, so its '
                f"age cannot be checked against the {limit:g} second limit; a new approval "
                "is required."
            )
        else:
            reason = (
                f'Approval "{approval.approval_id}" was decided {age:.0f} seconds ago, '
                f"beyond the {limit:g} second limit; a new approval is required."
            )
        self._scope.approvals.record_event(
            event_of(
                approval,
                ApprovalEventKind.EXPIRED,
                reason,
                tool=tool.name,
                tool_call_id=context.call.id,
            )
        )
        return None

    def _approval_for(self, capability: str, digest: str | None) -> ApprovalRequest | None:
        scope = self._scope
        approval_id = scope.approval_ids_by_capability.get(capability)
        if approval_id:
            mapped = scope.approvals.get(approval_id)
            if mapped is not None and mapped.status is ApprovalStatus.CONSUMED:
                found = scope.approvals.find(scope.run_id, scope.node_id, capability, digest)
                return found if found is not None else mapped
            return mapped
        return scope.approvals.find(scope.run_id, scope.node_id, capability, digest)

    def _foreign(self, approval: ApprovalRequest | None) -> str | None:
        scope = self._scope
        if approval is None:
            return None
        if approval.run_id == scope.run_id and approval.node_id == scope.node_id:
            return None
        return (
            f'Approval "{approval.approval_id}" belongs to run "{approval.run_id}" node '
            f'"{approval.node_id}", not to run "{scope.run_id}" node "{scope.node_id}"; an '
            "approval cannot be used by another node."
        )

    def _consume(
        self,
        approval: ApprovalRequest,
        tool: ToolDefinition,
        context: ToolInvocationContext,
        capability: str,
        decision: PolicyDecision,
        binding: ApprovalBinding,
        side_effect: SideEffectClass,
    ) -> PolicyDecision:
        approvals = self._scope.approvals
        if not approvals.consume(approval.approval_id):
            return PolicyDecision(
                allowed=False,
                reason=(
                    f'Approval "{approval.approval_id}" for capability "{capability}" was used '
                    "up or withdrawn before this call ran; a new approval is required."
                ),
                approval_required=True,
            )
        event = event_of(
            approval,
            ApprovalEventKind.CONSUMED if approval.single_use else ApprovalEventKind.USED,
            f'Used by call "{context.call.id}" of tool "{tool.name}".',
            tool=tool.name,
            tool_call_id=context.call.id,
            binding=binding.value,
            side_effect=side_effect.value,
        )
        if not approval.single_use:
            approvals.record_event(event)
        else:
            try:
                approvals.record_event(event, strict=True)
            except Exception as error:
                return PolicyDecision(
                    allowed=False,
                    reason=(
                        f'The consumption of single-use approval "{approval.approval_id}" could '
                        f"not be recorded ({type(error).__name__}: {error}), so the call was "
                        "refused and the approval stays used."
                    ),
                )
        return decision

    def _denied(
        self,
        tool: ToolDefinition,
        context: ToolInvocationContext,
        capability: str,
        reason: str,
        approval: ApprovalRequest | None,
    ) -> ToolAuthorization:
        self._deny_event(capability, tool, context, reason, approval)
        return self._refusal(
            tool,
            context,
            capability,
            ToolExecutionResult(
                status="blocked",
                error=reason,
                failure=AgentFailure(
                    code="TOOL_DENIED_BY_POLICY",
                    message=reason,
                    details={"tool": tool.name, "capability": capability},
                ),
            ),
            None if approval is None else approval.approval_id,
        )

    def _refusal(
        self,
        tool: ToolDefinition,
        context: ToolInvocationContext,
        capability: str | None,
        result: ToolExecutionResult,
        approval_id: str | None = None,
    ) -> ToolAuthorization:
        return ToolAuthorization(
            allowed=False,
            tool=tool.name,
            call_id=context.call.id,
            issuer=self,
            capability=capability,
            approval_id=approval_id,
            result=result,
        )

    def _deny_event(
        self,
        capability: str,
        tool: ToolDefinition,
        context: ToolInvocationContext,
        reason: str,
        approval: ApprovalRequest | None = None,
    ) -> None:
        scope = self._scope
        scope.approvals.record_event(
            ApprovalEvent(
                kind=ApprovalEventKind.DENIED,
                run_id=scope.run_id,
                node_id=scope.node_id,
                capability=capability,
                approval_id=None if approval is None else approval.approval_id,
                tool=tool.name,
                tool_call_id=context.call.id,
                reason=reason,
                arguments_digest=None if approval is None else approval.arguments_digest,
                single_use=False if approval is None else approval.single_use,
            )
        )
