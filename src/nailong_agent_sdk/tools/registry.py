# Copyright (c) 2026 David Michael Indraputra

"""Capability-bound harness tools and their BaseAgent executor adapter."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ..foundations.contracts import AgentFailure, ToolDefinition, ToolExecutionResult
from ..foundations.identifiers import require_unique
from ..memory.context_projection import ToolResultJournal
from ..state.elastic import ELASTIC_REQUEST_TOOL_NAME
from ..state.planning import PlanTask
from .approval_plan import PlanEnforcer
from .approvals import ApprovalRegistry
from .artifacts import ArtifactStore
from .authorization import DEFAULT_APPROVAL_BINDING, ApprovalBinding, CapabilityToolAuthorizer
from .authorization_policy import EffectivePolicy
from .core import CoreToolDispatcher, CoreToolServices, HumanQuestionResponder, WebSearchClient
from .decision_declaration import (
    DECISION_CAPABILITY,
    DECISION_DIFFERS,
    DECISION_NOT_DECLARED,
    DECLARE_DECISION_TOOL,
    DeclarationBook,
    PairingKind,
    describe_action,
    requires_declaration,
    unbound_arguments,
)
from .delegation_receipts import DelegationGuard
from .policy import CapabilityPolicy, SideEffectClass
from .requirement_support import RequirementCatalog
from .result_cache import ToolResultCache
from .supervisor import ProcessExecutionRecord, ProcessExitKind, ProcessSupervisor
from .tools import ToolExecutor, ToolInvocationContext


@dataclass(frozen=True)
class HarnessExecutionContext:
    """Non-prompt state available to a single scheduled node only."""

    run_id: str
    node_id: str
    role: str
    plan_task: PlanTask
    run_root: Path
    artifacts: ArtifactStore
    policy: CapabilityPolicy
    approvals: ApprovalRegistry
    supervisor: ProcessSupervisor
    spec_snapshots: dict[str, str] = field(default_factory=dict)
    declared_output_paths: tuple[str, ...] = ()
    approval_ids_by_capability: dict[str, str] = field(default_factory=dict)
    result_journal: ToolResultJournal | None = None
    search_client: WebSearchClient | None = None
    ask_human: HumanQuestionResponder | None = None
    pdf_image_cache: dict[str, tuple[str, bytes]] | None = None
    trace_parent: str | None = None
    bind_approvals_to_arguments: bool = False
    single_use_capabilities: frozenset[str] = frozenset()
    approval_binding: Mapping[SideEffectClass, ApprovalBinding] = DEFAULT_APPROVAL_BINDING
    approval_max_age_seconds: float | None = None
    requirements: RequirementCatalog | None = None
    authorization_policy: EffectivePolicy | None = None
    approval_plan: PlanEnforcer | None = None
    delegation: DelegationGuard | None = None
    decision_requirement: SideEffectClass | None = None


@dataclass(frozen=True)
class RegisteredTool:
    """A tool the harness may run; ``target_arguments`` names the arguments that hold the paths
    it changes, which approvals bind to and path rules match."""

    name: str
    capability: str
    side_effect: SideEffectClass
    command_template: str | None = None
    target_arguments: tuple[str, ...] = ()


HarnessToolHandler = Callable[[HarnessExecutionContext, dict[str, Any]], Awaitable[Any]]


class HarnessToolRegistry:
    """A closed registry: no generic shell or dynamically named tool is accepted."""

    def __init__(
        self,
        tools: list[RegisteredTool] | None = None,
        *,
        custom_handlers: dict[str, HarnessToolHandler] | None = None,
    ) -> None:
        values = list(tools) if tools is not None else self.default_tools()
        require_unique([tool.name for tool in values], "Harness tool names")
        self._tools = {tool.name: tool for tool in values}
        self._custom_handlers = dict(custom_handlers or {})
        unknown = set(self._custom_handlers) - set(self._tools)
        if unknown:
            raise ValueError(f"Custom handlers require registered tools: {sorted(unknown)}")

    @staticmethod
    def default_tools() -> list[RegisteredTool]:
        """Return a fresh list of the policy-governed standard tool declarations."""

        return [
            RegisteredTool("read_spec", "spec.read", SideEffectClass.READ_ONLY),
            RegisteredTool("read_file", "filesystem.read", SideEffectClass.READ_ONLY),
            RegisteredTool("glob", "filesystem.read", SideEffectClass.READ_ONLY),
            RegisteredTool("grep", "filesystem.read", SideEffectClass.READ_ONLY),
            RegisteredTool("read_artifact", "artifact.read", SideEffectClass.READ_ONLY),
            RegisteredTool("grep_artifact", "artifact.read", SideEffectClass.READ_ONLY),
            RegisteredTool("get_tool_result", "evidence.read", SideEffectClass.READ_ONLY),
            RegisteredTool(
                "write_draft", "draft.write", SideEffectClass.MUTATING, target_arguments=("path",)
            ),
            RegisteredTool(
                "edit_draft", "draft.write", SideEffectClass.MUTATING, target_arguments=("path",)
            ),
            RegisteredTool(
                "notebook_edit", "draft.write", SideEffectClass.MUTATING, target_arguments=("path",)
            ),
            RegisteredTool("diff_declared_artifacts", "artifact.diff", SideEffectClass.READ_ONLY),
            RegisteredTool("web_fetch", "web.research", SideEffectClass.READ_ONLY),
            RegisteredTool("render_pdf_page", "web.research", SideEffectClass.READ_ONLY),
            RegisteredTool("web_search", "web.research", SideEffectClass.READ_ONLY),
            RegisteredTool("sleep", "utility.wait", SideEffectClass.READ_ONLY),
            RegisteredTool("brief", "utility.brief", SideEffectClass.READ_ONLY),
            RegisteredTool("ask_human_question", "human.question", SideEffectClass.READ_ONLY),
            RegisteredTool(
                ELASTIC_REQUEST_TOOL_NAME, "graph.elastic.request", SideEffectClass.READ_ONLY
            ),
            RegisteredTool("run_registered_command", "process.execute", SideEffectClass.PROCESS),
            RegisteredTool("declare_support", "requirements.declare", SideEffectClass.READ_ONLY),
            RegisteredTool(DECLARE_DECISION_TOOL, DECISION_CAPABILITY, SideEffectClass.READ_ONLY),
        ]

    @classmethod
    def with_extensions(
        cls,
        extensions: list[RegisteredTool],
        *,
        handlers: dict[str, HarnessToolHandler],
    ) -> HarnessToolRegistry:
        """Build a closed registry containing standard tools plus named extensions."""

        return cls([*cls.default_tools(), *extensions], custom_handlers=handlers)

    def resolve(self, name: str) -> RegisteredTool | None:
        return self._tools.get(name)

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._tools))

    def handler_for(self, name: str) -> HarnessToolHandler | None:
        return self._custom_handlers.get(name)


class HarnessToolExecutor(ToolExecutor):
    """Bridge BaseAgent tool calls into policy-governed typed harness actions."""

    def __init__(
        self,
        registry: HarnessToolRegistry,
        context: HarnessExecutionContext,
        cache: ToolResultCache | None = None,
    ) -> None:
        self._registry = registry
        self._context = context
        self._cache = cache
        self._authorizer = CapabilityToolAuthorizer(registry.resolve, context)
        self._decisions = DeclarationBook()
        self._core = CoreToolDispatcher(
            CoreToolServices(
                root=context.run_root,
                artifacts=context.artifacts,
                declared_output_paths=context.declared_output_paths,
                write_manifest={
                    "run_id": context.run_id,
                    "node_id": context.node_id,
                    "task_id": context.plan_task.task_id,
                },
                read_scope=context.policy.read_scope(context.role),
                result_journal=context.result_journal,
                search_client=context.search_client,
                ask_human=context.ask_human,
                requirements=context.requirements,
                decisions=self._decisions,
                pdf_image_cache=(
                    context.pdf_image_cache if context.pdf_image_cache is not None else {}
                ),
            )
        )

    @property
    def enforces_authorization(self) -> bool:
        return True

    @property
    def authorizer(self) -> CapabilityToolAuthorizer:
        return self._authorizer

    async def execute(
        self,
        tool: ToolDefinition,
        invocation: ToolInvocationContext,
    ) -> ToolExecutionResult:
        authorization = invocation.authorization
        if (
            authorization is None
            or authorization.issuer is not self._authorizer
            or authorization.tool != tool.name
            or authorization.call_id != invocation.call.id
        ):
            authorization = self._authorizer.authorize(tool, invocation)
        if not authorization.allowed:
            if authorization.result is None:
                raise RuntimeError(
                    f'The authorizer refused tool "{tool.name}" without a result to return.'
                )
            return authorization.result
        registered = self._registry.resolve(tool.name)
        if registered is None:
            raise RuntimeError(f'Tool "{tool.name}" was authorized but is no longer registered.')
        undeclared = self._without_declaration(registered, invocation)
        if undeclared is not None:
            return undeclared

        cache = self._cache
        cacheable = (
            cache is not None
            and registered.side_effect is SideEffectClass.READ_ONLY
            and cache.cacheable(tool.name)
        )
        if cache is not None and cacheable:
            replay = cache.lookup(
                tool.name,
                invocation.call.arguments,
                call_id=invocation.call.id,
                iteration=invocation.iteration,
            )
            if replay is not None:
                return replay
        result = await self._invoke(registered, tool, invocation)
        if cache is not None:
            if registered.side_effect is not SideEffectClass.READ_ONLY:
                cache.invalidate(f"{tool.name} ({registered.side_effect.value})")
            elif cacheable:
                cache.store(
                    tool.name,
                    invocation.call.arguments,
                    result,
                    call_id=invocation.call.id,
                    iteration=invocation.iteration,
                )
        return result

    def _without_declaration(
        self, registered: RegisteredTool, invocation: ToolInvocationContext
    ) -> ToolExecutionResult | None:
        required = self._context.decision_requirement
        if registered.name == DECLARE_DECISION_TOOL or not requires_declaration(
            registered.side_effect, required
        ):
            return None
        call = invocation.call
        pairing = self._decisions.pair(
            registered.name, call.arguments, registered.side_effect, registered.target_arguments
        )
        if pairing.kind is PairingKind.MATCHED:
            return None
        attempted = describe_action(registered.name, call.arguments)
        if pairing.declaration is None:
            code = DECISION_NOT_DECLARED
            message = (
                f"Tool {attempted} is {registered.side_effect.value} and needs a declared "
                f'decision first: call "{DECLARE_DECISION_TOOL}" with this tool and its target, '
                "then repeat the call."
            )
        else:
            declared = pairing.declaration
            code = DECISION_DIFFERS
            message = (
                f'Decision "{declared.id}" declares '
                f"{describe_action(declared.action.tool, declared.action.arguments)} but this "
                f"call is {attempted}: make the declared call, or declare this one first."
            )
            left_out = unbound_arguments(
                declared.action, call.arguments, registered.side_effect, registered.target_arguments
            )
            if declared.action.tool == registered.name and left_out:
                message += (
                    f" A {registered.side_effect.value} call must declare its arguments {left_out}."
                )
        failure = AgentFailure(
            code=code,
            message=message,
            details={
                "tool": registered.name,
                "required_from": required.value if required is not None else None,
            },
        )
        return ToolExecutionResult(status="failed", error=message, failure=failure)

    async def _invoke(
        self,
        registered: RegisteredTool,
        tool: ToolDefinition,
        invocation: ToolInvocationContext,
    ) -> ToolExecutionResult:
        try:
            output = await self._execute_registered(
                registered,
                invocation.call.arguments,
                invocation.trace_parent,
                {
                    "agent_identity": invocation.agent_identity,
                    "agent_run_id": invocation.task.id,
                    "role": self._context.role,
                    "tool": tool.name,
                    "tool_call_id": invocation.call.id,
                    "iteration": invocation.iteration,
                },
            )
            if isinstance(output, ToolExecutionResult):
                return output
            return ToolExecutionResult(status="succeeded", output=output)
        except Exception as error:
            failure = AgentFailure(
                code="HARNESS_TOOL_EXECUTION_FAILED",
                message=f'Harness tool "{tool.name}" raised {type(error).__name__}: {error}',
                details={"tool": tool.name, "error_type": type(error).__name__},
            )
            return ToolExecutionResult(status="failed", error=failure.message, failure=failure)

    async def _execute_registered(
        self,
        tool: RegisteredTool,
        arguments: dict[str, Any],
        trace_parent: str | None = None,
        writer: dict[str, Any] | None = None,
    ) -> Any:
        if handler := self._registry.handler_for(tool.name):
            context = replace(self._context, trace_parent=trace_parent)
            return await handler(context, arguments)

        if tool.name == "read_spec":
            pointer = _string_argument(arguments, "pointer")
            if pointer != self._context.plan_task.scope:
                raise ValueError("Requested specification pointer is outside the scoped PlanTask.")
            if pointer not in self._context.spec_snapshots:
                raise ValueError("Scoped specification snapshot is unavailable.")
            return {"pointer": pointer, "content": self._context.spec_snapshots[pointer]}

        if tool.name == ELASTIC_REQUEST_TOOL_NAME:
            raise ValueError(
                f'Tool "{ELASTIC_REQUEST_TOOL_NAME}" only works for an agent run as a graph '
                "node through GraphAgentExecutor, which queues the request for the controller; "
                "this agent was not started that way."
            )

        if tool.name == "run_registered_command":
            template_name = _string_argument(arguments, "template_name")
            process = await self._context.supervisor.execute(
                template_name, cwd=self._context.run_root
            )
            payload = process.model_dump(mode="json")
            if not process.successful:
                return ToolExecutionResult(
                    status="failed",
                    output=payload,
                    error=_process_failure_message(template_name, process),
                )
            return payload

        if tool.name in {
            "read_file",
            "glob",
            "grep",
            "get_tool_result",
            "write_draft",
            "edit_draft",
            "notebook_edit",
            "web_fetch",
            "render_pdf_page",
            "web_search",
            "sleep",
            "brief",
            "ask_human_question",
            "declare_support",
            DECLARE_DECISION_TOOL,
        }:
            return await self._core.execute(tool.name, arguments, writer=writer)

        if tool.name in {"read_artifact", "grep_artifact"}:
            artifact_id = _string_argument(arguments, "artifact_id")
            if artifact_id not in self._context.plan_task.authorized_artifact_ids:
                raise ValueError("Artifact is not authorized for this PlanTask.")
            return await self._core.execute(tool.name, arguments)

        if tool.name == "diff_declared_artifacts":
            base = _string_argument(arguments, "base_artifact_id")
            draft = _string_argument(arguments, "draft_artifact_id")
            allowed = set(self._context.plan_task.authorized_artifact_ids)
            if base not in allowed:
                raise ValueError("Base artifact is not authorized for this PlanTask.")
            if draft not in allowed:
                occurrence_id = arguments.get("draft_occurrence_id")
                if not isinstance(occurrence_id, str) or not occurrence_id:
                    raise ValueError(
                        "Draft artifact is not authorized and lacks current-task occurrence proof."
                    )
                if not self._context.artifacts.occurrence_matches_task_draft(
                    occurrence_id,
                    draft,
                    run_id=self._context.run_id,
                    node_id=self._context.node_id,
                    task_id=self._context.plan_task.task_id,
                    declared_output_paths=self._context.declared_output_paths,
                ):
                    raise ValueError(
                        "Draft artifact is not authorized and lacks current-task occurrence proof."
                    )
            return self._context.artifacts.diff(base, draft)

        if tool.command_template:
            process = await self._context.supervisor.execute(
                tool.command_template, cwd=self._context.run_root
            )
            payload = process.model_dump(mode="json")
            if not process.successful:
                return ToolExecutionResult(
                    status="failed",
                    output=payload,
                    error=_process_failure_message(tool.name, process),
                )
            return payload

        raise ValueError(f'No implementation is registered for "{tool.name}".')


def _process_failure_message(name: str, process: ProcessExecutionRecord) -> str:
    detail = {
        ProcessExitKind.EXIT_NONZERO: f"exited with code {process.return_code}",
        ProcessExitKind.TIMED_OUT: "was terminated after exceeding its timeout",
        ProcessExitKind.CANCELLED: "was cancelled",
        ProcessExitKind.RESOURCE_LIMIT: (
            f"was stopped by a resource limit ({process.exit_signal or process.return_code})"
        ),
    }.get(process.exit_kind, f"ended as {process.exit_kind.value}")
    return f'{process.error_code or process.exit_kind.value}: registered command "{name}" {detail}.'


def _string_argument(arguments: dict[str, Any], key: str) -> str:
    value = arguments.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f'Argument "{key}" must be a non-empty string.')
    return value
