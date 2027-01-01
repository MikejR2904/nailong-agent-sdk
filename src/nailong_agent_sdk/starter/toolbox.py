# Copyright (c) 2026 David Michael Indraputra

"""Everything an agent may call, behind one executor that runs only what was handed to it.

A tool that needs approval asks the ``approve`` callback. The callback may answer with a bare
``bool`` or ``Refusal``, or with a ``Decision`` that names who decided: the class of decider, an
identity and the rule. Every answer is recorded through the ``approvals`` sink as an approval
event bound to that one call, so the record says which call was approved, by whom and under which
rule, or that the callback did not say. A grant that cannot be recorded refuses the call.

With an ``authorization_policy`` every call that may write needs a decider of at least the class
the policy names for it. A call the policy leaves to a deterministic check runs on the strength of
its registration and is recorded as such; any other is asked of the callback, whose answer must
name a class at least as high. An unattributed answer satisfies no requirement.

With ``effects`` the files a call that may write changes are recorded as versions with that call
as writer, so a command or an MCP tool leaves the same record as a write tool.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from ..foundations.contracts import (
    CALL_DECLINED,
    CALL_REFUSED,
    AgentFailure,
    EpisodeKind,
    ToolDefinition,
    ToolExecutionResult,
)
from ..foundations.detached import run_detached
from ..foundations.hashing import canonical_hash
from ..observability.telemetry_models import DecisionSource, TelemetryAuthority
from ..tools.approvals import ApprovalEvent, ApprovalEventKind, ApprovalEventSink
from ..tools.authorization_policy import (
    CallFeatures,
    DeciderClass,
    EffectivePolicy,
    Requirement,
    shortfall,
)
from ..tools.decision_signatures import ApproverKeys, call_decision_message
from ..tools.tools import ToolInvocationContext
from .effects import EffectRecorder, EffectReport
from .holds import HeldCall, hold_reason
from .hooks import BeforeTool, event_for, refusal_reason
from .tools import CURRENT_CALL, FunctionTool

REGISTRATION = "tool registration"


@dataclass(frozen=True)
class ApprovalRequest:
    """The call to decide; ``run_id`` and ``call_id`` are part of what a decider signs."""

    tool: str
    arguments: dict[str, Any]
    run_id: str = ""
    call_id: str = ""


@dataclass(frozen=True)
class Refusal:
    reason: str

    def __bool__(self) -> bool:
        return False


@dataclass(frozen=True)
class Decision:
    """An approval answer that names who decided; true when it approves."""

    approved: bool
    source: DecisionSource
    reason: str = ""

    def __bool__(self) -> bool:
        return self.approved


type Verdict = bool | Refusal | Decision
Approver = Callable[[ApprovalRequest], Verdict | Awaitable[Verdict]]


class ToolGroup(Protocol):
    definitions: Sequence[ToolDefinition]

    async def run(self, name: str, call_arguments: dict[str, Any]) -> ToolExecutionResult: ...


class Toolbox:
    enforces_authorization = True

    def __init__(
        self,
        tools: Sequence[FunctionTool | ToolGroup],
        approve: Approver | None = None,
        *,
        guards: Sequence[BeforeTool] = (),
        refusal_status: Literal["blocked", "failed"] = "blocked",
        approvals: ApprovalEventSink | None = None,
        authorization_policy: EffectivePolicy | None = None,
        effects: EffectRecorder | None = None,
        on_effects: Callable[[EffectReport, ToolInvocationContext], None] | None = None,
        approver_keys: ApproverKeys | None = None,
    ) -> None:
        self._approve = approve
        self._approvals = approvals
        self._policy = authorization_policy
        self._effects = effects
        self._on_effects = on_effects
        self._approver_keys = approver_keys
        self._guards = tuple(guards)
        self._refusal_status = refusal_status
        self._functions: dict[str, FunctionTool] = {}
        self.groups: list[ToolGroup] = []
        for item in tools:
            if isinstance(item, FunctionTool):
                if item.name in self._functions:
                    raise ValueError(
                        f'Two tools are named "{item.name}"; give one of them a different '
                        "name= so the model can tell them apart."
                    )
                self._functions[item.name] = item
            else:
                self.groups.append(item)
        self._unique(self._collect())

    @property
    def definitions(self) -> list[ToolDefinition]:
        return self._unique(self._collect())

    def _collect(self) -> list[ToolDefinition]:
        found = [function.definition for function in self._functions.values()]
        for group in self.groups:
            found.extend(group.definitions)
        return found

    @staticmethod
    def _unique(found: list[ToolDefinition]) -> list[ToolDefinition]:
        seen: set[str] = set()
        for definition in found:
            if definition.name in seen:
                raise ValueError(
                    f'Two tools are named "{definition.name}"; give one of them a different '
                    "name= so the model can tell them apart."
                )
            seen.add(definition.name)
        return found

    async def execute(
        self, tool: ToolDefinition, context: ToolInvocationContext
    ) -> ToolExecutionResult:
        arguments = context.call.arguments
        if self._guards:
            event = event_for(context)
            for guard in self._guards:
                reason = await refusal_reason(guard, event)
                if reason is not None:
                    return self._refused(reason)
            arguments = event.arguments
        function = self._functions.get(tool.name)
        group = None if function is not None else self._group_for(tool.name)
        if function is None and group is None:
            return ToolExecutionResult(
                status="failed", error=f'This agent was not given a tool named "{tool.name}".'
            )
        writes = tool.episode_kind is EpisodeKind.ACTION
        if writes:
            declared = function.side_effect if function is not None else None
            held = hold_reason(HeldCall(tool.name, declared, arguments))
            if held is not None:
                self._record(ApprovalEventKind.DENIED, tool.name, arguments, context, held, None)
                return self._refused(held)
        required, features = (
            self._required(tool.name, arguments, function, context.agent_identity)
            if writes
            else (None, None)
        )
        needs = (
            function.needs_approval if function else bool(getattr(group, "needs_approval", False))
        )
        asks = required is not None and (
            required.cls is not DeciderClass.D or required.approvers is not None
        )
        if needs or asks:
            refusal = await self._refusal(tool.name, arguments, context, required)
            if refusal is not None:
                return refusal
        elif required is not None:
            refusal = self._registered(tool.name, arguments, context, required)
            if refusal is not None:
                return refusal
        if required is not None and features is not None and required.checks:
            assert self._policy is not None
            failed = self._policy.failed_checks(required, features)
            if failed:
                message = (
                    f'Tool "{tool.name}" was refused: rule "{required.rule_id}" of policy '
                    f'"{required.policy_id}" needs its checks to pass as well as a decision: '
                    f"{'; '.join(failed)}."
                )
                self._record(
                    ApprovalEventKind.DENIED, tool.name, arguments, context, message, None, required
                )
                return self._refused(message)
        token = CURRENT_CALL.set(context)
        try:
            watch = self._effects if writes else None
            before = await run_detached(watch.snapshot) if watch is not None else None

            def note_effects() -> None:
                assert watch is not None and before is not None
                report = watch.record(before, tool.name)
                if self._on_effects is not None:
                    self._on_effects(report, context)

            try:
                if function is not None:
                    result = await function.run(arguments, None if watch is None else note_effects)
                else:
                    assert group is not None
                    result = await group.run(tool.name, arguments)
            except BaseException as error:
                if watch is not None:
                    try:
                        await run_detached(note_effects)
                    except Exception as failure:
                        error.add_note(
                            f'What the stopped call to "{tool.name}" changed could not be '
                            f"recorded: {type(failure).__name__}: {failure}"
                        )
                raise
            if watch is not None:
                await run_detached(note_effects)
            return result
        finally:
            CURRENT_CALL.reset(token)

    def _required(
        self, name: str, arguments: dict[str, Any], function: FunctionTool | None, role: str
    ) -> tuple[Requirement | None, CallFeatures | None]:
        if self._policy is None:
            return None, None
        side_effect = function.side_effect if function is not None else None
        targets = function.target_arguments if function is not None else ()
        paths = tuple(
            value for item in targets if isinstance(value := arguments.get(item), str) and value
        )
        features = CallFeatures(
            tool=name,
            capability=name,
            side_effect="" if side_effect is None else side_effect.value,
            paths=paths,
            arguments=arguments,
            paths_known=bool(targets),
            role=role,
        )
        return self._policy.required_for(features), features

    def _registered(
        self,
        name: str,
        arguments: dict[str, Any],
        context: ToolInvocationContext,
        required: Requirement,
    ) -> ToolExecutionResult | None:
        source = DecisionSource(
            authority=TelemetryAuthority.DETERMINISTIC,
            identifier=REGISTRATION,
            rule=required.rule_id,
        )
        try:
            self._record(
                ApprovalEventKind.GRANTED,
                name,
                arguments,
                context,
                f'Rule "{required.rule_id}" of policy "{required.policy_id}" leaves this call to '
                "a deterministic check; the tool runs without approval as registered.",
                source,
                required,
                strict=True,
            )
        except Exception as error:
            return self._refused(
                (
                    f'Tool "{name}" could not record its authorization '
                    f"({type(error).__name__}: {error}), so the call was refused."
                ),
            )
        return None

    def _group_for(self, name: str) -> ToolGroup | None:
        for group in self.groups:
            if any(definition.name == name for definition in group.definitions):
                return group
        return None

    async def _refusal(
        self,
        name: str,
        arguments: dict[str, Any],
        context: ToolInvocationContext,
        required: Requirement | None = None,
    ) -> ToolExecutionResult | None:
        if self._approve is None:
            message = f'Tool "{name}" needs approval and this agent has no approve= callback.'
            self._record(
                ApprovalEventKind.DENIED, name, arguments, context, message, None, required
            )
            return self._refused(message)
        verdict = self._approve(ApprovalRequest(name, arguments, context.task.id, context.call.id))
        if inspect.isawaitable(verdict):
            verdict = await verdict
        source = verdict.source if isinstance(verdict, Decision) else None
        reason = getattr(verdict, "reason", "")
        if verdict and self._approver_keys is not None:
            who = "" if source is None or source.identifier is None else source.identifier
            unsigned = self._approver_keys.problem(
                source,
                call_decision_message(
                    name, arguments, context.call.id, True, who, run_id=context.task.id
                ),
            )
            if unsigned is not None:
                self._record(
                    ApprovalEventKind.DENIED, name, arguments, context, unsigned, source, required
                )
                return self._refused(f'Tool "{name}" was refused: {unsigned}.')
        if verdict and required is not None:
            gap = (
                f'Rule "{required.rule_id}" of policy "{required.policy_id}" needs a '
                f"{required.cls.value} decision; the approve= callback did not say who decided."
                if source is None
                else shortfall(required, source.authority, source.identifier)
            )
            if gap is not None:
                self._record(
                    ApprovalEventKind.DENIED, name, arguments, context, gap, source, required
                )
                return self._refused(f'Tool "{name}" was refused: {gap}')
        if verdict:
            try:
                self._record(
                    ApprovalEventKind.GRANTED,
                    name,
                    arguments,
                    context,
                    reason,
                    source,
                    required,
                    strict=True,
                )
            except Exception as error:
                return self._refused(
                    (
                        f'Tool "{name}" was approved but the approval could not be recorded '
                        f"({type(error).__name__}: {error}), so the call was refused."
                    ),
                )
            return None
        declined = f'Tool "{name}" was declined by the approve= callback.'
        self._record(ApprovalEventKind.REJECTED, name, arguments, context, reason, source, required)
        return self._refused(f"{declined} {reason}" if reason else declined, CALL_DECLINED)

    def _refused(self, error: str, code: str = CALL_REFUSED) -> ToolExecutionResult:
        """The result of a call that was not made because a person, a rule or a hook said no."""

        said = (
            "The approve= callback said no."
            if code == CALL_DECLINED
            else "A rule or a hook said no."
        )
        failure = AgentFailure(code=code, message=said)
        return ToolExecutionResult(status=self._refusal_status, error=error, failure=failure)

    def _record(
        self,
        kind: ApprovalEventKind,
        name: str,
        arguments: dict[str, Any],
        context: ToolInvocationContext,
        reason: str,
        source: DecisionSource | None,
        required: Requirement | None = None,
        *,
        strict: bool = False,
    ) -> None:
        if self._approvals is None:
            return
        event = ApprovalEvent(
            kind=kind,
            run_id=context.task.id,
            node_id=context.agent_identity,
            capability=name,
            tool=name,
            tool_call_id=context.call.id,
            reason=reason or None,
            decided_by=None if source is None else source.identifier,
            decision_authority=None if source is None else source.authority,
            rule_id=None if source is None else source.rule,
            arguments_digest=canonical_hash({"tool": name, "arguments": arguments}),
            single_use=True,
            binding="arguments",
            required_class=None if required is None else required.cls.value,
            required_rule=None if required is None else required.rule_id,
            decision_signature=None if source is None else source.signature,
        )
        try:
            self._approvals.record(event)
        except Exception:
            if strict:
                raise
