# Copyright (c) 2026 David Michael Indraputra

"""Run one scoped agent task from parameters the caller supplies."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path, PureWindowsPath
from typing import Any, Literal

from pydantic import Field, SecretStr, field_validator, model_validator

from ..foundations.contracts import (
    AgentDefinition,
    AgentResult,
    EpisodeKind,
    RuntimeOptions,
    ScopedAgentTask,
    StrictModel,
    ToolDefinition,
    ToolExecutionResult,
)
from ..foundations.identifiers import file_safe_name, require_unique
from ..foundations.paths import relative_to_base
from ..mcp.client_types import McpServerConfig, McpStdioServerConfig
from ..memory.context_projection import ContextProjectionPolicy
from ..observability.keyring import KeyRing
from ..observability.telemetry_models import (
    DecisionSource,
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from ..observability.trace_context import new_trace_id, parse_traceparent
from ..state.planning import ModelTier, PlanTask
from ..state.project_state_models import ProjectStateProjectionPolicy
from ..tools.approval_audit import TelemetryApprovalSink
from ..tools.approval_plan import ApprovalPlan, PlanDecision, PlanEnforcer, TelemetryPlanSink
from ..tools.approvals import (
    ApprovalEventKind,
    ApprovalEventSink,
    ApprovalRegistry,
    ApprovalRequest,
    ApprovalStatus,
    ApproverKeyCheck,
)
from ..tools.artifacts import ArtifactStore
from ..tools.authorization import DEFAULT_APPROVAL_BINDING, ApprovalBinding
from ..tools.authorization_policy import AuthorizationPolicy, Deriver, EffectivePolicy
from ..tools.core import DuckDuckGoHtmlClient, core_tool_definitions
from ..tools.decision_declaration import DECISION_CAPABILITY, DECLARE_DECISION_TOOL
from ..tools.delegation_receipts import (
    DELEGATION_ACCEPTED_EVENT,
    AcceptedChain,
    DelegationGuard,
    DelegationReceipt,
    verify_chain,
)
from ..tools.escalation import EscalationPolicy, EscalationScorer
from ..tools.policy import CapabilityGrant, CapabilityPolicy, SideEffectClass
from ..tools.registry import HarnessExecutionContext, HarnessToolExecutor, HarnessToolRegistry
from ..tools.requirement_support import RequirementCatalog, freeze_catalog
from ..tools.sandbox_profile import SANDBOX_PROFILE_EVENT, SandboxProfile
from ..tools.supervisor import CommandTemplate, ProcessSupervisor
from ..tools.tools import (
    InMemoryTaskToolExecutor,
    ToolAuthorization,
    ToolAuthorizer,
    ToolExecutor,
    ToolInvocationContext,
)
from .base_agent import AgentWatchdogPolicy, CancellationToken, PostToolHook, PreToolHook
from .continuity import DEFAULT_HEARTBEAT_SECONDS, Heartbeat, WriteAheadExecutor
from .definition_digest import definition_digests
from .model import AgentModel, FailoverAgentModel, ScriptedModel
from .model_recording import (
    DEFAULT_STABILITY,
    MODEL_CALL_FAILED_EVENT,
    MODEL_TURN_EVENT,
    ModelTurnStore,
    RedactionRules,
    StabilityRules,
    record_model_turns,
)
from .openai_compatible import (
    AsyncJsonHttpTransport,
    HttpxAsyncJsonTransport,
    JsonHttpTransport,
    OpenAICompatibleAgentModel,
    OpenAICompatibleEndpoint,
    StreamingJsonHttpTransport,
)
from .periodic_checkpoints import PeriodicCheckpoints
from .references import ApprovedInputs, ApprovedInputsGate
from .runtime import AgentRuntimeServices
from .verification import VerificationContext, VerificationGateRegistry, VerificationStatus


class TaskOptionError(ValueError):
    """A run option cannot be honoured; raised before the agent starts."""


class ModelEndpointOptions(StrictModel):
    """Where and how to reach an OpenAI-compatible chat endpoint."""

    base_url: str = Field(min_length=1)
    api_key: SecretStr
    timeout_seconds: float = Field(default=120.0, gt=0, le=3_600)
    allow_insecure_http: bool = False
    propagate_trace_context: bool = False


class PermissionOptions(StrictModel):
    """The capabilities a run may use, and which of them the caller approves in advance."""

    role: str = Field(default="agent", min_length=1)
    capabilities: list[str] = Field(default_factory=list)
    allowed_paths: list[str] = Field(default_factory=lambda: ["."])
    approved_capabilities: list[str] = Field(default_factory=list)
    approval_mode: Literal["block", "wait"] = "block"
    approval_timeout_seconds: float = Field(default=300.0, gt=0, le=86_400)
    single_use_capabilities: list[str] = Field(default_factory=list)
    bind_approvals_to_arguments: bool = False
    approval_binding: dict[str, Literal["capability", "target", "arguments"]] = Field(
        default_factory=dict
    )
    approval_max_age_seconds: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def lists_are_consistent(self) -> PermissionOptions:
        unknown_classes = sorted(
            set(self.approval_binding) - {item.value for item in SideEffectClass}
        )
        if unknown_classes:
            valid = ", ".join(item.value for item in SideEffectClass)
            raise ValueError(
                f"permissions.approval_binding names unknown side-effect classes "
                f"{unknown_classes}; use {valid}."
            )
        require_unique(self.capabilities, "permissions.capabilities")
        require_unique(self.allowed_paths, "permissions.allowed_paths")
        require_unique(self.approved_capabilities, "permissions.approved_capabilities")
        require_unique(self.single_use_capabilities, "permissions.single_use_capabilities")
        ungranted = sorted(set(self.approved_capabilities) - set(self.capabilities))
        if ungranted:
            raise ValueError(
                f"permissions.approved_capabilities {ungranted} must also be listed in "
                "permissions.capabilities."
            )
        unlisted = sorted(set(self.single_use_capabilities) - set(self.capabilities))
        if unlisted:
            raise ValueError(
                f"permissions.single_use_capabilities {unlisted} must also be listed in "
                "permissions.capabilities."
            )
        return self


class TaskRunOptions(RuntimeOptions):
    """Everything a run takes from the caller: model, tools, permissions, workspace, limits."""

    model_endpoint: ModelEndpointOptions | None = None
    permissions: PermissionOptions | None = None
    builtin_tools: list[str] = Field(default_factory=list)
    workspace: str | None = None
    declared_output_paths: list[str] = Field(default_factory=list)
    command_templates: list[CommandTemplate] = Field(default_factory=list)
    mcp_servers: list[McpServerConfig] = Field(default_factory=list)
    web_search: Literal["duckduckgo-html"] | None = None
    traceparent: str | None = None
    checkpoint_interval_seconds: float | None = Field(default=None, gt=0, le=86_400)
    requirements: RequirementCatalog | None = None
    authorization_policy: AuthorizationPolicy | None = None
    approval_plan: ApprovalPlan | None = None
    plan_approval: PlanDecision | None = None
    escalation_policy: EscalationPolicy | None = None
    delegation: list[DelegationReceipt] | None = None
    approved_inputs: ApprovedInputs | None = None
    approved_definition_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    decision_requirement: SideEffectClass | None = None
    record_model_turns: bool = True
    record_reasoning: bool = True
    recover_from_unknown_tools: bool = False
    write_ahead_calls: bool = True
    heartbeat_seconds: float | None = Field(default=DEFAULT_HEARTBEAT_SECONDS, gt=0, le=3_600)
    sandbox_profile: SandboxProfile | None = None
    stability_rules: StabilityRules = Field(default_factory=lambda: DEFAULT_STABILITY)
    redaction: RedactionRules = Field(default_factory=RedactionRules)

    @field_validator("traceparent")
    @classmethod
    def traceparent_is_a_w3c_header_value(cls, value: str | None) -> str | None:
        if value is not None:
            parse_traceparent(value)
        return value

    @model_validator(mode="after")
    def options_are_consistent(self) -> TaskRunOptions:
        if self.model_endpoint is not None and self.scripted_turns:
            raise ValueError(
                "model_endpoint and scripted_turns are mutually exclusive: a live run takes its "
                "turns from the model."
            )
        if self.model_endpoint is not None and self.mode == "deterministic":
            raise ValueError('mode "deterministic" conflicts with model_endpoint.')
        require_unique(self.builtin_tools, "builtin_tools")
        require_unique([template.name for template in self.command_templates], "command_templates")
        require_unique([server.name for server in self.mcp_servers], "mcp_servers")
        needing_permissions = {
            "builtin_tools": bool(self.builtin_tools),
            "declared_output_paths": bool(self.declared_output_paths),
            "command_templates": bool(self.command_templates),
            "mcp_servers": bool(self.mcp_servers),
            "web_search": self.web_search is not None,
            "requirements": self.requirements is not None,
            "decision_requirement": self.decision_requirement is not None,
        }
        if self.permissions is None:
            given = [name for name, present in needing_permissions.items() if present]
            if given:
                raise ValueError(
                    f"{', '.join(given)} require permissions: without a capability grant every "
                    "tool call is blocked."
                )
            return self
        if self.permissions.approval_mode == "wait":
            wait = self.permissions.approval_timeout_seconds
            for name in ("tool_call_timeout_seconds", "run_deadline_seconds"):
                limit = getattr(self, name)
                if limit is not None and limit < wait:
                    raise ValueError(
                        f"{name} ({limit:g}) is shorter than permissions.approval_timeout_seconds "
                        f"({wait:g}), so the watchdog would end the run before the approval wait "
                        f"does; raise {name} or lower permissions.approval_timeout_seconds."
                    )
        granted = set(self.permissions.capabilities)
        if self.requirements is not None:
            absent = []
            if "declare_support" not in self.builtin_tools:
                absent.append('builtin_tools must list "declare_support"')
            if "requirements.declare" not in granted:
                absent.append('permissions.capabilities must grant "requirements.declare"')
            if absent:
                raise ValueError(
                    "requirements need the agent to be able to declare support: "
                    + "; ".join(absent)
                    + "."
                )
        if self.decision_requirement is not None:
            absent = []
            if DECLARE_DECISION_TOOL not in self.builtin_tools:
                absent.append(f'builtin_tools must list "{DECLARE_DECISION_TOOL}"')
            if DECISION_CAPABILITY not in granted:
                absent.append(f'permissions.capabilities must grant "{DECISION_CAPABILITY}"')
            if absent:
                raise ValueError(
                    "decision_requirement needs the agent to be able to declare decisions: "
                    + "; ".join(absent)
                    + "."
                )
        for server in self.mcp_servers:
            if f"mcp.{server.name}" not in granted:
                raise ValueError(
                    f'mcp_servers lists "{server.name}" but permissions.capabilities does not '
                    f'grant "mcp.{server.name}".'
                )
        return self

    @property
    def is_live(self) -> bool:
        return self.model_endpoint is not None


class _RunToken:
    def __init__(
        self, outer: CancellationToken | None, sink: ApprovalEventSink | None = None
    ) -> None:
        self._event = threading.Event()
        self._outer = outer
        self.approvals = ApprovalRegistry(sink=sink)
        self.authorizer: ToolAuthorizer | None = None
        self.artifacts: ArtifactStore | None = None

    def cancel(self) -> None:
        self._event.set()

    def is_cancelled(self) -> bool:
        return self._event.is_set() or (self._outer is not None and self._outer.is_cancelled())


class AgentTaskRunner:
    """Build a governed agent from caller parameters, run one task and report the result."""

    def __init__(
        self,
        services: AgentRuntimeServices,
        *,
        allow_process_options: bool = True,
        process_options_hint: str = "",
        transport: JsonHttpTransport | AsyncJsonHttpTransport | None = None,
        streaming_transport: StreamingJsonHttpTransport | None = None,
        authorization_policy: AuthorizationPolicy | None = None,
        authorization_derive: Deriver | None = None,
        approver_keys: ApproverKeyCheck | None = None,
        delegation_keys: KeyRing | None = None,
    ) -> None:
        self._services = services
        self._approver_keys = approver_keys
        self._delegation_keys = delegation_keys
        self._authorization_policy = authorization_policy
        self._authorization_derive = authorization_derive
        self._allow_process_options = allow_process_options
        self._process_options_hint = process_options_hint
        self._transport = transport or HttpxAsyncJsonTransport()
        self._streaming_transport = streaming_transport
        self._running: dict[str, _RunToken] = {}
        self._running_lock = threading.Lock()

    def cancel(self, task_id: str) -> bool:
        with self._running_lock:
            token = self._running.get(task_id)
        if token is None:
            return False
        token.cancel()
        return True

    def approvals(self, task_id: str) -> list[ApprovalRequest]:
        return self._running_token(task_id).approvals.list(task_id)

    def decide_approval(
        self,
        task_id: str,
        approval_id: str,
        approved: bool,
        reason: str | None = None,
        *,
        source: DecisionSource | None = None,
    ) -> ApprovalRequest:
        registry = self._running_token(task_id).approvals
        request = registry.get(approval_id)
        if request is None or request.run_id != task_id:
            raise TaskOptionError(
                f'Agent task "{task_id}" has no approval request "{approval_id}".'
            )
        return registry.submit(approval_id, approved, reason, source=source)

    def revoke_approval(
        self,
        task_id: str,
        approval_id: str,
        reason: str,
        *,
        source: DecisionSource | None = None,
    ) -> ApprovalRequest:
        registry = self._running_token(task_id).approvals
        request = registry.get(approval_id)
        if request is None or request.run_id != task_id:
            raise TaskOptionError(
                f'Agent task "{task_id}" has no approval request "{approval_id}".'
            )
        return registry.revoke(approval_id, reason, source=source)

    def _running_token(self, task_id: str) -> _RunToken:
        with self._running_lock:
            token = self._running.get(task_id)
        if token is None:
            raise TaskOptionError(f'No agent task "{task_id}" is running.')
        return token

    async def run(
        self,
        definition: AgentDefinition,
        task: ScopedAgentTask,
        options: TaskRunOptions | None = None,
        *,
        model: AgentModel | None = None,
        verification_gates: VerificationGateRegistry | None = None,
        pre_tool_hooks: Sequence[PreToolHook] = (),
        post_tool_hooks: Sequence[PostToolHook] = (),
        cancellation: CancellationToken | None = None,
        approved_by: DecisionSource | None = None,
        approval_reason: str | None = None,
        tool_executor_wrapper: Callable[[ToolExecutor], ToolExecutor] | None = None,
    ) -> AgentResult:
        options = options or TaskRunOptions()
        self._require_process_options_allowed(options)
        if options.checkpoint_interval_seconds is not None and (
            self._services.checkpointer is None
        ):
            raise TaskOptionError(
                "checkpoint_interval_seconds asks for checkpoints while the run is going, but "
                "this service has no RunHeadCheckpointer; open it with "
                "AgentRuntimeServices.open(checkpointer=...)."
            )
        self._require_preapprovals_for(options, approved_by, approval_reason)
        live = model is not None or options.is_live
        token = _RunToken(
            cancellation,
            TelemetryApprovalSink(
                self._services.telemetry,
                kinds=_AUDITED_APPROVAL_EVENTS,
                signer=(
                    self._services.checkpointer.signer
                    if self._services.checkpointer is not None
                    else None
                ),
            ),
        )
        with self._running_lock:
            if task.id in self._running:
                raise TaskOptionError(f'Agent task "{task.id}" is already running.')
            self._running[task.id] = token
        manager = None
        try:
            manager = await self._connect_mcp(options)
            caller = parse_traceparent(options.traceparent) if options.traceparent else None
            context = TelemetryContext(
                run_id=task.id,
                task_id=task.id,
                agent_id=definition.identity,
                trace_id=caller.trace_id if caller else new_trace_id(),
                span_id=caller.parent_span_id if caller else None,
            )
            self._check_definition(definition, options, context)
            run_definition, executor = self._prepare_tools(
                definition,
                task,
                options,
                manager,
                token,
                context,
                live=live,
                approved_by=approved_by,
                approval_reason=approval_reason,
            )
            if tool_executor_wrapper is not None:
                executor = tool_executor_wrapper(executor)
            if options.write_ahead_calls:
                executor = WriteAheadExecutor(
                    executor,
                    lambda kind, status, payload: self._emit(kind, context, status, payload),
                )
            run_definition, verification_gates = self._with_approved_inputs(
                run_definition, task, options, verification_gates, context
            )
            agent_model = model or self._model_for(run_definition, options)
            if options.record_model_turns:
                agent_model = record_model_turns(
                    agent_model,
                    ModelTurnStore(self._services.run_root),
                    task.id,
                    lambda envelope: self._emit(MODEL_TURN_EVENT, context, "recorded", envelope),
                    stability=options.stability_rules,
                    redaction=options.redaction,
                    record_reasoning=options.record_reasoning,
                    emit_failure=lambda failure: self._emit(
                        MODEL_CALL_FAILED_EVENT, context, "failed", failure
                    ),
                )
            permissions = options.permissions
            self._emit(
                "run.created",
                context,
                "started",
                {
                    "mode": "live" if live else "deterministic",
                    "model_binding": definition.model_binding.model_dump(mode="json"),
                    "capabilities": list(permissions.capabilities) if permissions else [],
                    "builtin_tools": list(options.builtin_tools),
                    "command_templates": [template.name for template in options.command_templates],
                    "mcp_servers": [server.name for server in options.mcp_servers],
                },
            )
            if options.sandbox_profile is not None:
                self._emit(
                    SANDBOX_PROFILE_EVENT,
                    context,
                    "declared",
                    {
                        "profile": options.sandbox_profile.model_dump(mode="json"),
                        "profile_sha256": options.sandbox_profile.digest,
                    },
                )
            self._record_preapprovals(token, task.id, context)
            agent = self._services.create_agent(
                run_definition,
                agent_model,
                tool_executor=executor,
                tool_authorizer=token.authorizer,
                require_tool_authorization=token.authorizer is not None,
                recover_from_unknown_tools=options.recover_from_unknown_tools,
                verification_gates=verification_gates,
                pre_tool_hooks=pre_tool_hooks,
                post_tool_hooks=post_tool_hooks,
                watchdog_policy=AgentWatchdogPolicy(
                    run_deadline_seconds=options.run_deadline_seconds,
                    model_turn_timeout_seconds=options.model_turn_timeout_seconds,
                    tool_call_timeout_seconds=options.tool_call_timeout_seconds,
                    verification_timeout_seconds=options.verification_timeout_seconds,
                ),
                context_projection_policy=ContextProjectionPolicy(
                    **{
                        key: value
                        for key, value in {
                            "context_token_budget": options.context_token_budget,
                            "episode_token_budget": options.episode_token_budget,
                            "tool_result_preview_chars": options.tool_result_preview_chars,
                        }.items()
                        if value is not None
                    }
                ),
                project_state_projection_policy=ProjectStateProjectionPolicy(
                    **(
                        {"token_budget": options.project_state_token_budget}
                        if options.project_state_token_budget is not None
                        else {}
                    )
                ),
                telemetry_context=context,
            )
            periodic = (
                PeriodicCheckpoints(
                    self._services,
                    task.id,
                    options.checkpoint_interval_seconds,
                    artifacts=token.artifacts,
                    context=context,
                ).start()
                if options.checkpoint_interval_seconds is not None
                else None
            )
            beats = (
                Heartbeat(
                    lambda kind, status, payload: self._emit(kind, context, status, payload),
                    options.heartbeat_seconds,
                ).start()
                if options.heartbeat_seconds is not None
                else None
            )
            try:
                result = await agent.run(task, token)
            finally:
                if beats is not None:
                    beats.stop()
                if periodic is not None:
                    periodic.stop()
            self._emit(
                "run.completed" if result.status.value == "completed" else "run.terminated",
                context,
                result.status.value,
                {"iterations": result.iterations, "reason": result.reason},
            )
            await self._services.checkpoint_after_run(task.id, context)
            if token.artifacts is not None:
                await self._services.anchor_artifacts_after_run(task.id, token.artifacts, context)
            return result
        finally:
            with self._running_lock:
                self._running.pop(task.id, None)
            if manager is not None:
                await manager.close()

    @staticmethod
    def _require_preapprovals_for(
        options: TaskRunOptions, approved_by: DecisionSource | None, approval_reason: str | None
    ) -> None:
        named = [
            name
            for name, value in (("approved_by", approved_by), ("approval_reason", approval_reason))
            if value is not None
        ]
        approved = options.permissions.approved_capabilities if options.permissions else []
        if named and not approved:
            raise TaskOptionError(
                f"{' and '.join(named)} describe who approved permissions.approved_capabilities "
                "in advance, but that list is empty; list the capabilities approved in advance "
                "or leave them out."
            )

    def _record_preapprovals(
        self, token: _RunToken, task_id: str, context: TelemetryContext
    ) -> None:
        for request in token.approvals.list(task_id):
            if request.status is ApprovalStatus.APPROVED:
                self._emit(
                    "approval.decided",
                    context,
                    request.status.value,
                    _decision_payload(request),
                    request.decision_authority or TelemetryAuthority.DETERMINISTIC,
                )

    def _require_process_options_allowed(self, options: TaskRunOptions) -> None:
        if self._allow_process_options:
            return
        requested = []
        if options.command_templates:
            requested.append("command_templates")
        if any(isinstance(server, McpStdioServerConfig) for server in options.mcp_servers):
            requested.append("a stdio entry in mcp_servers")
        if requested:
            hint = f" {self._process_options_hint}" if self._process_options_hint else ""
            raise TaskOptionError(
                f"{' and '.join(requested)} would start processes on the host running this "
                f"agent, and this runner does not allow that.{hint}"
            )

    async def _connect_mcp(self, options: TaskRunOptions) -> Any:
        if not options.mcp_servers:
            return None
        from ..mcp.client import McpClientManager
        from ..mcp.client_types import McpConnectionState

        manager = McpClientManager(list(options.mcp_servers))
        try:
            await manager.connect_all()
            failed = [
                f'"{status.name}": {status.detail}'
                for status in manager.list_statuses()
                if status.state is not McpConnectionState.CONNECTED
            ]
            if failed:
                raise TaskOptionError("MCP servers did not connect: " + "; ".join(failed))
        except BaseException:
            await manager.close()
            raise
        return manager

    def _prepare_tools(
        self,
        definition: AgentDefinition,
        task: ScopedAgentTask,
        options: TaskRunOptions,
        manager: Any,
        token: _RunToken,
        telemetry_context: TelemetryContext,
        *,
        live: bool,
        approved_by: DecisionSource | None = None,
        approval_reason: str | None = None,
    ) -> tuple[AgentDefinition, ToolExecutor]:
        if options.permissions is None and not live:
            return definition, InMemoryTaskToolExecutor()
        permissions = options.permissions or PermissionOptions()
        registry = HarnessToolRegistry()
        extra_tools = self._builtin_definitions(options.builtin_tools)
        if manager is not None:
            from ..mcp.client_bridge import mcp_tools_as_extensions, registered_tool_name

            extensions, handlers = mcp_tools_as_extensions(manager)
            registry = HarnessToolRegistry.with_extensions(extensions, handlers=handlers)
            extra_tools += [
                _mcp_tool_definition(info, registered_tool_name(info.server_name, info.name))
                for info in manager.list_tools()
            ]
        declared = {tool.name for tool in definition.tools}
        tools = [*definition.tools, *(tool for tool in extra_tools if tool.name not in declared)]
        require_unique([tool.name for tool in tools], "agent tool names")
        unknown = [tool.name for tool in tools if registry.resolve(tool.name) is None]
        if unknown:
            raise TaskOptionError(
                f"Tools {unknown} have no implementation: the built-in tools are "
                f"{list(registry.names())}, and an MCP server's tools are named "
                "mcp__<server>__<tool>."
            )
        workspace = self._workspace(task.id, options.workspace)
        if options.requirements is not None:
            try:
                frozen = freeze_catalog(workspace, task.id, options.requirements)
            except ValueError as error:
                raise TaskOptionError(str(error)) from error
            self._emit(
                "requirements.frozen",
                telemetry_context,
                "frozen",
                {
                    "catalog_id": frozen.catalog.catalog_id,
                    "digest": frozen.digest,
                    "frozen_at": frozen.frozen_at,
                    "requirements": len(frozen.catalog.requirements),
                    "questions": len(frozen.catalog.questions),
                },
            )
        if options.decision_requirement is not None:
            self._emit(
                "decisions.required",
                telemetry_context,
                "required",
                {"required_from": options.decision_requirement.value},
            )
        scorer = (
            EscalationScorer(options.escalation_policy)
            if options.escalation_policy is not None
            else None
        )
        effective = EffectivePolicy.of(
            self._authorization_policy,
            options.authorization_policy,
            derive=self._authorization_derive,
            advisor=None if scorer is None else scorer.advise,
        )
        if scorer is not None and effective is None:
            raise TaskOptionError(
                "escalation_policy only raises the class an authorization policy requires: set an "
                "authorization_policy on the runner or in the options."
            )
        enforcer = self._plan_enforcer(options)
        if enforcer is not None:
            enforcer.announce(task.id, task.id)
        guard = self._delegation_guard(options, definition.identity, telemetry_context)
        if effective is not None:
            self._announce_policy(
                telemetry_context, self._authorization_policy, options.authorization_policy
            )
        approvals = token.approvals
        approval_ids: dict[str, str] = {}
        reason = approval_reason or _RUN_OPTIONS_REASON
        single_use = frozenset(permissions.single_use_capabilities)
        for capability in permissions.approved_capabilities:
            request = approvals.request(
                task.id, task.id, capability, reason, single_use=capability in single_use
            )
            approvals.submit(
                request.approval_id, True, reason, source=approved_by or _RUN_OPTIONS_SOURCE
            )
            approval_ids[capability] = request.approval_id
        locked = task.locked_interface
        plan_task = PlanTask(
            task_id=task.id,
            scope=task.scope.label,
            locked_interface=locked if isinstance(locked, dict) else {"value": locked},
            instructions=task.instructions,
            acceptance_criteria="\n".join(task.acceptance_criteria),
            model_tier=ModelTier.STANDARD,
        )
        token.artifacts = ArtifactStore(workspace, durable=self._services.checkpointer is not None)
        context = HarnessExecutionContext(
            run_id=task.id,
            node_id=task.id,
            role=permissions.role,
            plan_task=plan_task,
            run_root=workspace,
            artifacts=token.artifacts,
            policy=CapabilityPolicy(
                [
                    CapabilityGrant(
                        role=permissions.role,
                        capabilities=list(permissions.capabilities),
                        allowed_paths=list(permissions.allowed_paths),
                    )
                ]
            ),
            approvals=approvals,
            supervisor=ProcessSupervisor(
                list(options.command_templates),
                telemetry=self._services.telemetry,
                telemetry_context_factory=lambda _template: telemetry_context,
            ),
            declared_output_paths=tuple(options.declared_output_paths),
            approval_ids_by_capability=approval_ids,
            result_journal=self._services.result_journal,
            search_client=DuckDuckGoHtmlClient() if options.web_search else None,
            bind_approvals_to_arguments=permissions.bind_approvals_to_arguments,
            single_use_capabilities=single_use,
            approval_binding={
                **DEFAULT_APPROVAL_BINDING,
                **{
                    SideEffectClass(name): ApprovalBinding(level)
                    for name, level in permissions.approval_binding.items()
                },
            },
            approval_max_age_seconds=permissions.approval_max_age_seconds,
            requirements=options.requirements,
            authorization_policy=effective,
            approval_plan=enforcer,
            delegation=guard,
            decision_requirement=options.decision_requirement,
        )
        harness = HarnessToolExecutor(registry, context)
        executor: ToolExecutor = harness
        token.authorizer = harness.authorizer
        if permissions.approval_mode == "wait":
            token.authorizer = _ApprovalWaitingAuthorizer(
                harness.authorizer,
                approvals,
                permissions.approval_timeout_seconds,
                lambda event_type, status, payload, authority: self._emit(
                    event_type, telemetry_context, status, payload, authority
                ),
            )
        return definition.model_copy(update={"tools": tools}), executor

    def _delegation_guard(
        self, options: TaskRunOptions, identity: str, telemetry_context: TelemetryContext
    ) -> DelegationGuard | None:
        if not options.delegation:
            return None
        if self._delegation_keys is None:
            raise TaskOptionError(
                "delegation needs the runner's delegation_keys: the keys of the organisations "
                "whose receipts it may trust."
            )
        verdict = verify_chain(options.delegation, self._delegation_keys)
        if not verdict.ok:
            raise TaskOptionError(
                "The delegation chain does not verify: " + "; ".join(verdict.problems[:3]) + "."
            )
        leaf = options.delegation[-1]
        if leaf.subject != identity:
            raise TaskOptionError(
                f'The delegation was granted to "{leaf.subject}", but this agent is "{identity}".'
            )
        accepted = AcceptedChain(
            receipts=list(options.delegation),
            leaf_sha256=leaf.digest,
            cross_org_hops=verdict.cross_org_hops,
        )
        self._emit(DELEGATION_ACCEPTED_EVENT, telemetry_context, "accepted", accepted.payload())
        return DelegationGuard(options.delegation, verdict)

    def _plan_enforcer(self, options: TaskRunOptions) -> PlanEnforcer | None:
        if options.approval_plan is None:
            if options.plan_approval is not None:
                raise TaskOptionError("plan_approval is set but approval_plan is not.")
            return None
        if options.plan_approval is None:
            raise TaskOptionError(
                f'approval_plan "{options.approval_plan.plan_id}" needs plan_approval: the '
                "decision of the person who approved it."
            )
        try:
            return PlanEnforcer(
                options.approval_plan,
                options.plan_approval,
                approver_keys=self._approver_keys,
                sink=TelemetryPlanSink(self._services.telemetry),
            )
        except ValueError as error:
            raise TaskOptionError(str(error)) from error

    @staticmethod
    def _builtin_definitions(names: Sequence[str]) -> list[ToolDefinition]:
        available = {tool.name: tool for tool in core_tool_definitions()}
        unknown = [name for name in names if name not in available]
        if unknown:
            raise TaskOptionError(
                f"builtin_tools {unknown} are not built-in tools; the built-in tools are "
                f"{sorted(available)}."
            )
        return [available[name] for name in names]

    def workspace_for(self, task_id: str, requested: str | None = None) -> Path:
        path = self._workspace_path(task_id, requested)
        if not path.is_dir():
            label = requested if requested is not None else f"workspaces/{file_safe_name(task_id)}"
            raise TaskOptionError(
                f'Agent task "{task_id}" has no workspace directory "{label}": nothing has been '
                "written there yet."
            )
        return path

    def _workspace(self, task_id: str, requested: str | None) -> Path:
        path = self._workspace_path(task_id, requested)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _workspace_path(self, task_id: str, requested: str | None) -> Path:
        root = self._services.run_root
        if requested is None:
            path = root / "workspaces" / file_safe_name(task_id)
        else:
            windows = PureWindowsPath(requested)
            if (
                not requested.strip()
                or requested.startswith(("/", "\\"))
                or windows.is_absolute()
                or windows.drive
            ):
                raise TaskOptionError(
                    f'workspace "{requested}" must be a non-empty path relative to the service '
                    "run root."
                )
            path = (root / requested).resolve()
            try:
                parts = relative_to_base(path, root).parts
            except ValueError as error:
                raise TaskOptionError(
                    f'workspace "{requested}" escapes the service run root.'
                ) from error
            if not parts or parts[0].startswith("."):
                raise TaskOptionError(
                    f'workspace "{requested}" is the service run root or a hidden directory '
                    "inside it, which hold the SDK's own records; name another subdirectory."
                )
        return path

    def _model_for(self, definition: AgentDefinition, options: TaskRunOptions) -> AgentModel:
        endpoint_options = options.model_endpoint
        if endpoint_options is None:
            return ScriptedModel(options.scripted_turns)
        try:
            endpoint = OpenAICompatibleEndpoint(
                base_url=endpoint_options.base_url,
                api_key=endpoint_options.api_key.get_secret_value(),
                timeout_seconds=endpoint_options.timeout_seconds,
                allow_insecure_http=endpoint_options.allow_insecure_http,
                propagate_trace_context=endpoint_options.propagate_trace_context,
            )
        except ValueError as error:
            raise TaskOptionError(f"model_endpoint is invalid: {error}") from error
        binding = definition.model_binding

        def adapter(provider: str, model: str) -> OpenAICompatibleAgentModel:
            return OpenAICompatibleAgentModel(
                endpoint,
                provider=provider,
                model=model,
                transport=self._transport,
                streaming_transport=self._streaming_transport,
            )

        primary = adapter(binding.provider, binding.model)
        if not binding.fallbacks:
            return primary
        return FailoverAgentModel(
            [primary, *(adapter(item.provider, item.model) for item in binding.fallbacks)],
            bindings=[binding, *binding.fallbacks],
        )

    def _check_definition(
        self, definition: AgentDefinition, options: TaskRunOptions, context: TelemetryContext
    ) -> None:
        approved = options.approved_definition_sha256
        if approved is None:
            return
        found = definition_digests(definition)["definition_sha256"]
        self._emit(
            "definition.checked",
            context,
            "matched" if found == approved else "differs",
            {"approved": approved, "found": found},
        )
        if found != approved:
            raise TaskOptionError(
                f"The agent definition hashes to {found[:12]} but the approved definition is "
                f"{approved[:12]}, so it is not the one that was approved."
            )

    def _with_approved_inputs(
        self,
        definition: AgentDefinition,
        task: ScopedAgentTask,
        options: TaskRunOptions,
        registry: VerificationGateRegistry | None,
        context: TelemetryContext,
    ) -> tuple[AgentDefinition, VerificationGateRegistry | None]:
        approved = options.approved_inputs
        if approved is None:
            return definition, registry
        workspace = self._workspace(task.id, options.workspace)
        gate = ApprovedInputsGate(
            workspace, approved.files, origin=approved.origin, version=approved.version
        )
        start = gate.verify(VerificationContext(output=None, definition=definition, task=task))
        self._emit(
            "inputs.checked",
            context,
            "matched" if start.passed else start.status.value,
            {"stage": "start", "reason": start.reason, "evidence": dict(start.evidence or {})},
        )
        if start.status is not VerificationStatus.PASS:
            raise TaskOptionError(
                f"The approved inputs do not hold before the run starts: {start.reason}"
            )
        gates = registry or VerificationGateRegistry()
        own = f"approved-inputs:{task.id}"
        gates.register(own, gate, replace=True)
        existing = definition.verification_gate_id
        if existing is None:
            return definition.model_copy(update={"verification_gate_id": own}), gates
        combined = f"{existing}+{own}"
        gates.register_all_of(combined, [existing, own], replace=True, stop_at_first_failure=False)
        return definition.model_copy(update={"verification_gate_id": combined}), gates

    def _announce_policy(
        self,
        context: TelemetryContext,
        service: AuthorizationPolicy | None,
        run: AuthorizationPolicy | None,
    ) -> None:
        in_force = [
            {
                "source": source,
                "policy_id": policy.policy_id,
                "version": policy.version,
                "sha256": policy.digest,
                "rules": len(policy.rules),
                "default_required": policy.default_required.value,
            }
            for source, policy in (("service", service), ("run", run))
            if policy is not None
        ]
        self._emit("authorization.policy-applied", context, "applied", {"policies": in_force})

    def _emit(
        self,
        event_type: str,
        context: TelemetryContext,
        status: str,
        payload: Any,
        authority: TelemetryAuthority = TelemetryAuthority.DETERMINISTIC,
    ) -> None:
        self._services.telemetry.emit(
            event_type,
            context,
            actor=TelemetryActor(kind="system", identifier="task-runner", role="runtime"),
            authority=authority,
            status=status,
            payload=payload,
        )


_APPROVAL_POLL_SECONDS = 0.05
_AUDITED_APPROVAL_EVENTS = frozenset(
    {
        ApprovalEventKind.REVOKED,
        ApprovalEventKind.CONSUMED,
        ApprovalEventKind.USED,
        ApprovalEventKind.EXPIRED,
        ApprovalEventKind.DENIED,
    }
)
_RUN_OPTIONS_SOURCE = DecisionSource(
    authority=TelemetryAuthority.DETERMINISTIC, identifier="run-options", rule="run-options"
)
_RUN_OPTIONS_REASON = "Approved by the caller in the run options."
_EXPIRY_SOURCE = DecisionSource(
    authority=TelemetryAuthority.SYSTEM, identifier="approval-timeout", rule="approval-timeout"
)


def _decision_payload(request: ApprovalRequest) -> dict[str, Any]:
    return {
        "approval_id": request.approval_id,
        "capability": request.capability,
        "decision_reason": request.decision_reason,
        "decided_by": request.decided_by,
        "decision_authority": (
            request.decision_authority.value if request.decision_authority else None
        ),
    }


class _ApprovalWaitingAuthorizer:
    """Hold a call that needs an approval until it is decided, then authorize it again."""

    def __init__(
        self,
        inner: ToolAuthorizer,
        approvals: ApprovalRegistry,
        timeout_seconds: float,
        record: Callable[[str, str, dict[str, Any], TelemetryAuthority], None],
    ) -> None:
        self._inner = inner
        self._approvals = approvals
        self._timeout_seconds = timeout_seconds
        self._record = record

    async def authorize(
        self, tool: ToolDefinition, invocation: ToolInvocationContext
    ) -> ToolAuthorization:
        verdict = self._inner.authorize(tool, invocation)
        if verdict.allowed or verdict.result is None:
            return verdict
        result = verdict.result
        approval_id = _awaited_approval_id(result)
        if approval_id is None:
            return verdict
        request = self._approvals.get(approval_id)
        if request is None:
            return verdict
        self._record(
            "approval.requested",
            "pending",
            {
                "approval_id": approval_id,
                "capability": request.capability,
                "tool": tool.name,
                "tool_call_id": invocation.call.id,
                "timeout_seconds": self._timeout_seconds,
            },
            TelemetryAuthority.DETERMINISTIC,
        )
        request = await self._decision(approval_id)
        if request.status is ApprovalStatus.PENDING:
            request = self._expire(request)
            if request.decision_reason == self._expiry_reason:
                self._record_decision(request, "timed-out")
                return self._refused(
                    verdict,
                    f'Approval "{approval_id}" for capability '
                    f'"{request.capability}" was not decided within '
                    f"{self._timeout_seconds:g}s.",
                )
        self._record_decision(request, request.status.value)
        if request.status is ApprovalStatus.APPROVED:
            return self._inner.authorize(tool, invocation)
        detail = f": {request.decision_reason}" if request.decision_reason else "."
        return self._refused(
            verdict,
            f'Approval "{approval_id}" for capability "{request.capability}" '
            f"was {request.status.value}{detail}",
        )

    @staticmethod
    def _refused(verdict: ToolAuthorization, error: str) -> ToolAuthorization:
        assert verdict.result is not None
        return replace(verdict, result=verdict.result.model_copy(update={"error": error}))

    @property
    def _expiry_reason(self) -> str:
        return f"Expired: not decided within {self._timeout_seconds:g}s."

    def _expire(self, request: ApprovalRequest) -> ApprovalRequest:
        try:
            return self._approvals.expire(
                request.approval_id, self._expiry_reason, source=_EXPIRY_SOURCE
            )
        except ValueError:
            return self._approvals.get(request.approval_id) or request

    async def _decision(self, approval_id: str) -> ApprovalRequest:
        loop = asyncio.get_running_loop()
        end = loop.time() + self._timeout_seconds
        while True:
            request = self._approvals.get(approval_id)
            if request is None:
                raise TaskOptionError(
                    f'Approval request "{approval_id}" disappeared while waiting.'
                )
            remaining = end - loop.time()
            if request.status is not ApprovalStatus.PENDING or remaining <= 0:
                return request
            await asyncio.sleep(min(_APPROVAL_POLL_SECONDS, remaining))

    def _record_decision(self, request: ApprovalRequest, status: str) -> None:
        self._record(
            "approval.decided",
            status,
            _decision_payload(request),
            request.decision_authority or TelemetryAuthority.DETERMINISTIC,
        )


def _awaited_approval_id(result: ToolExecutionResult) -> str | None:
    if result.status != "blocked" or not isinstance(result.output, dict):
        return None
    approval_id = result.output.get("approval_id")
    return approval_id if isinstance(approval_id, str) else None


def _mcp_tool_definition(info: Any, registered_name: str) -> ToolDefinition:
    try:
        return ToolDefinition(
            name=registered_name,
            description=info.description.strip()
            or f'Tool "{info.name}" of MCP server "{info.server_name}".',
            input_schema=info.input_schema,
            episode_kind=EpisodeKind.ACTION,
        )
    except ValueError as error:
        raise TaskOptionError(
            f'MCP tool "{info.server_name}::{info.name}" cannot be offered to the agent: {error}'
        ) from error
