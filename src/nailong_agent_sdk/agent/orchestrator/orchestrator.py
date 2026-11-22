# Copyright (c) 2026 David Michael Indraputra

"""Compile user configuration into a governed controller and graph execution.

The orchestrator is a deterministic composition layer, not another autonomous
agent.  It validates a user-selected skill/model/tool/permission profile, routes
an already-proposed plan, presents the executable plan for approval, and creates
host-bound graph workers only after that approval.  The underlying controller
continues to own the authoritative vertical lifecycle; ``StateGraph`` continues
to own lateral coordination.

It also implements the framework's deterministic complexity route between
single- and multi-agent workflows (systems design, p. 42), while permitting a
bounded, receipt-backed Jev advisory only to *raise* a single-agent route to
multi-agent execution.
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from dataclasses import replace as dataclass_replace
from pathlib import Path
from typing import Any, Concatenate

from ...foundations.contracts import AgentDefinition, SkillContext
from ...integrations.jev.architecture import JevArchitectureAdvice, JevArchitectureRouter
from ...observability.telemetry_models import (
    DecisionSource,
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from ...observability.telemetry_store import TelemetryStore
from ...observability.trace_context import graph_run_trace_id
from ...state.controller_runtime import ControllerRuntime
from ...state.coordination_records import RunRecord
from ...state.elastic import ElasticNodeRole, ElasticNodeSpec
from ...state.graph_models import GraphNode, GraphNodeStatus
from ...state.orchestration_models import (
    ComplexityRouter,
    ControllerPhase,
    ControllerRecord,
    ReconcileAction,
    ReconcileReport,
    SkillToolProfile,
    WorkflowArchitecture,
)
from ...state.planning import ModelTier, Plan, PlanTask, PlanValidator
from ...state.shared_state import SharedSubstrateSnapshot
from ...tools.registry import HarnessToolRegistry
from ..graph_agent_executor import GraphAgentBinding, GraphAgentExecutor
from ..runtime import AgentRuntimeServices
from .models import (
    AgentExecutionProfile,
    GrantExpansion,
    OrchestrationPolicy,
    OrchestrationRecord,
    OrchestrationRequest,
    OrchestrationStatus,
    UserModelSelection,
    WorkerAssignment,
    orchestration_digest,
    plan_digest,
)
from .state_store import OrchestrationStateStore


@dataclass(frozen=True)
class GraphAgentBindingContext:
    """Host-only context delivered to a binding factory after approval."""

    assignment: WorkerAssignment
    execution_task: PlanTask
    selected_skills: tuple[SkillContext, ...]
    model: UserModelSelection
    profile: AgentExecutionProfile
    snapshot: SharedSubstrateSnapshot
    elastic: ElasticNodeSpec | None = None


GraphAgentBindingFactory = Callable[[GraphAgentBindingContext], GraphAgentBinding]


def _serialized[**P, R](
    method: Callable[Concatenate[Orchestrator, str, P], R],
) -> Callable[Concatenate[Orchestrator, str, P], R]:
    @functools.wraps(method)
    def wrapper(
        self: Orchestrator, orchestration_id: str, /, *args: P.args, **kwargs: P.kwargs
    ) -> R:
        if not self._store.exists(orchestration_id):
            return method(self, orchestration_id, *args, **kwargs)
        with self._store.locked(orchestration_id):
            return method(self, orchestration_id, *args, **kwargs)

    return wrapper


class Orchestrator:
    """Compile user configuration into a governed controller and graph execution.

    The class deliberately never asks a model to create a plan, never selects an
    undisclosed provider, and never turns a Jev answer into an approval.  A host
    first supplies a plan, then explicitly approves the compiled execution plan,
    then supplies executable graph bindings for already-authorized workers.
    """

    def __init__(
        self,
        run_root: Path,
        policy: OrchestrationPolicy,
        *,
        controller_runtime: ControllerRuntime | None = None,
        jev_router: JevArchitectureRouter | None = None,
        telemetry: TelemetryStore | None = None,
        tool_registry: HarnessToolRegistry | None = None,
    ) -> None:
        self._policy = policy
        self._run_root = run_root.resolve()
        self._store = OrchestrationStateStore(self._run_root)
        self._store.save_policy(policy)
        self._telemetry = telemetry or TelemetryStore(self._run_root)
        self._controller_runtime = controller_runtime or ControllerRuntime(
            self._run_root,
            telemetry=self._telemetry,
        )
        self._tool_registry = tool_registry or HarnessToolRegistry()
        self._validate_policy_tool_authority()
        self._jev_router = jev_router
        self._counter = 1

    @classmethod
    def resume(
        cls,
        run_root: Path,
        orchestration_id: str,
        *,
        controller_runtime: ControllerRuntime | None = None,
        telemetry: TelemetryStore | None = None,
        tool_registry: HarnessToolRegistry | None = None,
    ) -> Orchestrator:
        """Reconstruct a deterministic policy shell for a persisted orchestration.

        External Jev evaluators and executable host bindings are intentionally
        excluded: receipt-backed advice is already stored in the record, and a
        host must re-register executable callbacks before graph dispatch.
        """

        store = OrchestrationStateStore(run_root)
        record = store.load(orchestration_id)
        return cls(
            run_root,
            store.load_policy(record.policy_id),
            controller_runtime=controller_runtime,
            telemetry=telemetry,
            tool_registry=tool_registry,
        )

    async def prepare(self, request: OrchestrationRequest) -> OrchestrationRecord:
        """Validate and compile an execution plan before human approval.

        The deterministic route is always calculated first.  Jev receives only
        bounded public planning metadata, and may only lift single-agent routing
        to multi-agent routing under its local confidence policy.
        """

        PlanValidator().assert_valid(request.plan)
        self._validate_request_selection(request)
        self._validate_elastic_caps(request.plan)
        deterministic = ComplexityRouter(self._policy.routing_rules).route(request.gap_metadata)
        if (
            deterministic is WorkflowArchitecture.MULTI_AGENT
            and not self._policy.multi_agent_enabled
        ):
            raise ValueError("Policy disables multi-agent execution for this request.")
        advice: JevArchitectureAdvice | None = None
        selected = deterministic
        if self._jev_router is not None:
            advice = await self._jev_router.advise(
                run_id=request.request_id,
                deterministic_architecture=deterministic.value,
                state=_routing_state(request),
            )
            selected = WorkflowArchitecture(advice.architecture)
            if (
                deterministic is WorkflowArchitecture.MULTI_AGENT
                and selected is not WorkflowArchitecture.MULTI_AGENT
            ):
                raise ValueError(
                    "An advisory architecture route may not lower a deterministic route."
                )
        if selected is WorkflowArchitecture.MULTI_AGENT and not self._policy.multi_agent_enabled:
            raise ValueError("Jev cannot override a policy prohibition on multi-agent execution.")
        execution_plan = _execution_plan(request.plan, selected)
        assignments = self._assign_workers(request, execution_plan)
        if len(assignments) > self._policy.max_total_agents:
            raise ValueError("Execution plan exceeds policy max_total_agents.")
        used_skills = {skill_id for assignment in assignments for skill_id in assignment.skill_ids}
        unused_skills = set(request.selected_skill_ids) - used_skills
        if unused_skills:
            raise ValueError(
                "Selected skills are not authorized by any assignment profile: "
                f"{sorted(unused_skills)}"
            )
        orchestration_id = self._next_id()
        record = OrchestrationRecord(
            orchestration_id=orchestration_id,
            request=request,
            policy_id=self._policy.policy_id,
            deterministic_architecture=deterministic,
            architecture=selected,
            routing_advice=advice,
            execution_plan=execution_plan,
            assignments=assignments,
        )
        self._store.save(record)
        self._emit(
            record,
            "orchestration.prepared",
            record.status.value,
            {
                "deterministic_architecture": deterministic.value,
                "selected_architecture": selected.value,
                "assignment_count": len(assignments),
                "jev_advisory_used": advice is not None,
            },
        )
        self._emit_delegations(record)
        return record

    @_serialized
    def submit_for_approval(self, orchestration_id: str) -> OrchestrationRecord:
        """Create a controller and present the compiled plan to the human designer."""

        record, healed = self._align(orchestration_id)
        if healed is not None and record.status is OrchestrationStatus.AWAITING_PLAN_APPROVAL:
            return record
        if record.status is not OrchestrationStatus.PREPARED:
            raise ValueError("Only a prepared orchestration can be submitted for approval.")
        profile = SkillToolProfile(
            stage=record.request.stage,
            skill_ids=sorted(
                {skill_id for item in record.assignments for skill_id in item.skill_ids}
            ),
            capability_ids=sorted(
                {capability for item in record.assignments for capability in item.capability_ids}
            ),
            source_snapshot_id=record.request.snapshot.snapshot_id,
        )
        controller_id = record.controller_id
        if controller_id is None:
            controller = self._controller_runtime.create_controller(
                record.request.snapshot,
                profile,
                self._policy.routing_rules,
                record.request.gap_metadata,
                max_repair_attempts=self._policy.max_repair_attempts,
                elastic_depth_ceiling=self._policy.max_elastic_depth,
                elastic_nodes_ceiling=self._policy.max_elastic_nodes,
            )
            controller_id = controller.controller_id
            record = record.model_copy(update={"controller_id": controller_id})
            self._store.save(record)
        else:
            controller = self._controller_runtime.get_controller(controller_id)
        if controller.architecture is not record.architecture:
            self._controller_runtime.apply_advisory_architecture(
                controller_id,
                record.architecture.value,
                record.routing_advice.reason
                if record.routing_advice is not None
                else "Approved orchestration architecture selection.",
            )
        self._controller_runtime.submit_plan(controller_id, record.execution_plan)
        presented = orchestration_digest(record)
        updated = record.model_copy(
            update={
                "status": OrchestrationStatus.AWAITING_PLAN_APPROVAL,
                "plan_digest_presented": presented,
                "plan_digest_approved": None,
            }
        )
        self._store.save(updated)
        self._emit(
            updated,
            "orchestration.plan-presented",
            updated.status.value,
            {
                "controller_id": controller_id,
                "plan_id": record.execution_plan.plan_id,
                "plan_digest": presented,
            },
        )
        return updated

    @_serialized
    def approve(
        self,
        orchestration_id: str,
        approved: bool,
        reason: str | None = None,
        *,
        source: DecisionSource | None = None,
    ) -> OrchestrationRecord:
        """Forward a typed human plan decision to the underlying controller."""

        record, healed = self._align(orchestration_id)
        decided = OrchestrationStatus.APPROVED if approved else OrchestrationStatus.PREPARED
        if healed is not None and record.status is decided:
            return record
        if record.status is not OrchestrationStatus.AWAITING_PLAN_APPROVAL:
            raise ValueError("The orchestration is not awaiting a plan decision.")
        if record.controller_id is None:
            raise ValueError("Approval requires a bound controller.")
        if approved:
            self._require_plan_intact(record, record.plan_digest_presented, "approving")
        self._controller_runtime.approve_plan(record.controller_id, approved, reason, source=source)
        decided_by = source.fields() if source is not None else {}
        authority = source.authority if source is not None else TelemetryAuthority.DETERMINISTIC
        if approved:
            updated = record.model_copy(
                update={
                    "status": OrchestrationStatus.APPROVED,
                    "plan_digest_approved": record.plan_digest_presented,
                }
            )
            self._store.save(updated)
            self._emit(
                updated,
                "orchestration.plan-decision",
                "approved",
                {
                    "controller_id": updated.controller_id,
                    "reason": reason,
                    "plan_digest": updated.plan_digest_approved,
                    **decided_by,
                },
                authority=authority,
            )
            return updated
        updated = record.model_copy(update={"status": OrchestrationStatus.PREPARED})
        self._store.save(updated)
        self._emit(
            updated,
            "orchestration.plan-decision",
            "rejected",
            {"controller_id": updated.controller_id, "reason": reason, **decided_by},
            authority=authority,
        )
        return updated

    async def dispatch_and_execute(
        self,
        orchestration_id: str,
        services: AgentRuntimeServices,
        binding_factory: GraphAgentBindingFactory,
    ) -> OrchestrationRecord:
        """Dispatch an approved graph and run only host-bound, policy-checked workers."""

        dispatched, controller_id, executor = self._dispatch(
            orchestration_id, services, binding_factory
        )
        return await self._execute_dispatched(dispatched, controller_id, executor)

    @_serialized
    def _dispatch(
        self,
        orchestration_id: str,
        services: AgentRuntimeServices,
        binding_factory: GraphAgentBindingFactory,
    ) -> tuple[OrchestrationRecord, str, GraphAgentExecutor]:
        record, healed = self._align(orchestration_id)
        if healed is not None and record.status is OrchestrationStatus.DISPATCHED:
            controller_id, executor = self._executor_for(
                record, services, binding_factory, "Dispatching"
            )
            return record, controller_id, executor
        if record.status is not OrchestrationStatus.APPROVED:
            raise ValueError("Only an approved orchestration can dispatch.")
        if record.controller_id is None:
            raise ValueError("Dispatch requires a bound controller.")
        if services.run_root.resolve() != self._run_root:
            raise ValueError("AgentRuntimeServices must use the orchestrator run_root.")
        controller = self._controller_runtime.get_controller(record.controller_id)
        if controller.phase.value != "dispatch-ready":
            raise ValueError("The designer must approve the plan before dispatch.")
        bindings = self._build_bindings(record, binding_factory)
        executor = self._graph_executor(record, services, bindings, binding_factory)
        controller, run = self._controller_runtime.dispatch(record.controller_id)
        dispatched = record.model_copy(
            update={
                "status": OrchestrationStatus.DISPATCHED,
                "graph_run_id": run.run_id,
            }
        )
        self._store.save(dispatched)
        self._emit(
            dispatched,
            "orchestration.dispatched",
            dispatched.status.value,
            {"controller_id": dispatched.controller_id, "graph_run_id": dispatched.graph_run_id},
        )
        return dispatched, controller.controller_id, executor

    async def resume_execution(
        self,
        orchestration_id: str,
        services: AgentRuntimeServices,
        binding_factory: GraphAgentBindingFactory,
    ) -> OrchestrationRecord:
        record = self.get(orchestration_id)
        if record.status is not OrchestrationStatus.BLOCKED:
            raise ValueError(
                "Only a blocked orchestration can resume execution; "
                f'"{orchestration_id}" is {record.status.value}.'
            )
        controller_id, executor = self._executor_for(
            record, services, binding_factory, "Resuming execution"
        )
        return await self._execute_dispatched(record, controller_id, executor)

    async def recover_execution(
        self,
        orchestration_id: str,
        services: AgentRuntimeServices,
        binding_factory: GraphAgentBindingFactory,
    ) -> OrchestrationRecord:
        record, executor = self._begin_recovery(orchestration_id, services, binding_factory)
        if executor is None or record.controller_id is None:
            return record
        return await self._execute_dispatched(record, record.controller_id, executor)

    @_serialized
    def _begin_recovery(
        self,
        orchestration_id: str,
        services: AgentRuntimeServices,
        binding_factory: GraphAgentBindingFactory,
    ) -> tuple[OrchestrationRecord, GraphAgentExecutor | None]:
        record = self.get(orchestration_id)
        if record.controller_id is not None:
            self._controller_runtime.reconcile(record.controller_id)
        record, settled = self._align(orchestration_id, settle=True)
        if settled is not None and record.status is not OrchestrationStatus.DISPATCHED:
            return record, None
        if record.status is not OrchestrationStatus.DISPATCHED:
            raise ValueError(
                "Only a dispatched orchestration can recover execution; "
                f'"{orchestration_id}" is {record.status.value}.'
            )
        controller_id, executor = self._executor_for(
            record, services, binding_factory, "Recovering execution"
        )
        self._controller_runtime.recover_interrupted_graph(
            controller_id, executor.idempotent_node_ids(), is_replayable=executor.is_replayable
        )
        return record, executor

    def _executor_for(
        self,
        record: OrchestrationRecord,
        services: AgentRuntimeServices,
        binding_factory: GraphAgentBindingFactory,
        action: str,
    ) -> tuple[str, GraphAgentExecutor]:
        if record.controller_id is None:
            raise ValueError(f"{action} requires a bound controller.")
        if services.run_root.resolve() != self._run_root:
            raise ValueError("AgentRuntimeServices must use the orchestrator run_root.")
        bindings = self._build_bindings(record, binding_factory)
        return record.controller_id, self._graph_executor(
            record, services, bindings, binding_factory
        )

    async def _execute_dispatched(
        self,
        record: OrchestrationRecord,
        controller_id: str,
        executor: GraphAgentExecutor,
    ) -> OrchestrationRecord:
        executed = await self._controller_runtime.execute_graph(
            controller_id,
            executor.executors(),
            max_parallelism=self._policy.max_parallel_agents,
        )
        return self._conclude_execution(record.orchestration_id, executed)

    @_serialized
    def _conclude_execution(
        self, orchestration_id: str, executed: RunRecord
    ) -> OrchestrationRecord:
        current = self.get(orchestration_id)
        if current.status is OrchestrationStatus.CANCELLED:
            return current
        updated = current.model_copy(
            update={
                "status": _execution_outcome(executed.graph["statuses"]),
                "graph_run_id": executed.run_id,
            }
        )
        self._store.save(updated)
        self._emit(
            updated,
            "orchestration.executed",
            updated.status.value,
            {"controller_id": updated.controller_id, "graph_run_id": executed.run_id},
        )
        return updated

    @_serialized
    def cancel(self, orchestration_id: str, reason: str) -> OrchestrationRecord:
        """Cancel a nonterminal controller and retain the decision record."""

        record, healed = self._align(orchestration_id)
        if healed is not None and record.status is OrchestrationStatus.CANCELLED:
            return record
        if record.controller_id is not None:
            self._controller_runtime.cancel(record.controller_id, reason)
        updated = record.model_copy(update={"status": OrchestrationStatus.CANCELLED})
        self._store.save(updated)
        self._emit(
            updated,
            "orchestration.cancelled",
            updated.status.value,
            {"reason": reason, "controller_id": updated.controller_id},
        )
        return updated

    @_serialized
    def reconcile(self, orchestration_id: str) -> ReconcileReport:
        record = self.get(orchestration_id)
        actions: list[ReconcileAction] = []
        if record.controller_id is not None:
            actions.extend(self._controller_runtime.reconcile(record.controller_id).actions)
        _aligned, action = self._align(orchestration_id, settle=True)
        if action is not None:
            actions.append(action)
        return ReconcileReport(subject=orchestration_id, actions=actions)

    def _align(
        self, orchestration_id: str, *, settle: bool = False
    ) -> tuple[OrchestrationRecord, ReconcileAction | None]:
        record = self.get(orchestration_id)
        if record.controller_id is None:
            return record, None
        controller = self._controller_runtime.get_controller(record.controller_id)
        run = None
        if settle and record.status is OrchestrationStatus.DISPATCHED:
            run = self._controller_runtime.get_run(record.controller_id)
        implied = _implied_by_controller(record, controller, run)
        if implied is None:
            return record, None
        fields, reason = implied
        updated = record.model_copy(update=fields)
        self._store.save(updated)
        self._emit(
            updated,
            "orchestration.reconciled",
            updated.status.value,
            {
                "controller_id": record.controller_id,
                "from": record.status.value,
                "reason": reason,
            },
        )
        action = ReconcileAction(
            store="orchestration",
            record_id=orchestration_id,
            change=f'status "{record.status.value}" -> "{updated.status.value}": {reason}',
        )
        return updated, action

    def get(self, orchestration_id: str) -> OrchestrationRecord:
        return self._store.load(orchestration_id)

    def controller_runtime(self) -> ControllerRuntime:
        """Expose the controller facade for explicit gate/repair/completion actions."""

        return self._controller_runtime

    def _validate_request_selection(self, request: OrchestrationRequest) -> None:
        available_skills = {skill.id for skill in self._policy.skills}
        unknown_skills = set(request.selected_skill_ids) - available_skills
        if unknown_skills:
            raise ValueError(f"Request selected unknown skills: {sorted(unknown_skills)}")
        PlanValidator().assert_valid(request.plan)

    def _validate_policy_tool_authority(self) -> None:
        """Require every declared worker tool to map to a granted registry capability."""

        for profile in self._policy.profiles:
            grant = set(profile.capability_grant.capabilities)
            for tool_name in profile.allowed_tool_names:
                registered = self._tool_registry.resolve(tool_name)
                if registered is None:
                    raise ValueError(
                        f'Profile "{profile.profile_id}" names unregistered tool "{tool_name}".'
                    )
                if registered.capability not in grant:
                    raise ValueError(
                        f'Profile "{profile.profile_id}" lacks capability '
                        f'"{registered.capability}" for tool "{tool_name}".'
                    )

    def _assign_workers(
        self,
        request: OrchestrationRequest,
        execution_plan: Plan,
    ) -> list[WorkerAssignment]:
        original_tasks = {task.task_id: task for task in request.plan.tasks}
        assignments: list[WorkerAssignment] = []
        counts: dict[str, int] = {}
        for task in execution_plan.tasks:
            source_task_ids = task.locked_interface.get("orchestrated_task_ids", [task.task_id])
            if not isinstance(source_task_ids, list) or not all(
                isinstance(value, str) for value in source_task_ids
            ):
                raise ValueError("Execution task lacks valid orchestrated task IDs.")
            profile = self._profile_for(task, source_task_ids, request)
            model = self._model_for(task.model_tier, profile)
            selected_skills = _profile_skills(profile, request.selected_skill_ids)
            identity = _worker_identity(task, source_task_ids, profile)
            counts[profile.profile_id] = counts.get(profile.profile_id, 0) + 1
            if counts[profile.profile_id] > profile.max_instances:
                raise ValueError(
                    f'Profile "{profile.profile_id}" exceeds its max_instances allocation.'
                )
            assignments.append(
                WorkerAssignment(
                    node_id=f"node:{task.task_id}",
                    task_id=task.task_id,
                    profile_id=profile.profile_id,
                    model_key=model.model_key,
                    skill_ids=selected_skills,
                    allowed_tool_names=sorted(profile.allowed_tool_names),
                    capability_ids=sorted(profile.capability_grant.capabilities),
                    delegation_expansion=self._expansion_for(profile.profile_id),
                    agent_identity=identity,
                )
            )
            for source_task_id in source_task_ids:
                if source_task_id not in original_tasks:
                    raise ValueError(
                        "Execution task references a task absent from the original plan."
                    )
        return assignments

    def _expansion_for(self, profile_id: str) -> GrantExpansion | None:
        return next(
            (item for item in self._policy.grant_expansions if item.profile_id == profile_id),
            None,
        )

    def _emit_delegations(self, record: OrchestrationRecord) -> None:
        grant = self._policy.delegator_grant
        if grant is None:
            return
        for assignment in record.assignments:
            expansion = assignment.delegation_expansion
            self._emit(
                record,
                "orchestration.delegated",
                record.status.value,
                {
                    "delegator_role": grant.role,
                    "agent_identity": assignment.agent_identity,
                    "profile_id": assignment.profile_id,
                    "capability_ids": assignment.capability_ids,
                    "expanded_capability_ids": sorted(expansion.capabilities) if expansion else [],
                    "expanded_paths": sorted(expansion.allowed_paths) if expansion else [],
                    "authorized_by": expansion.authorized_by if expansion else None,
                },
            )

    def _profile_for(
        self,
        task: PlanTask,
        source_task_ids: list[str],
        request: OrchestrationRequest,
    ) -> AgentExecutionProfile:
        overrides = {request.profile_id_by_task_id.get(task_id) for task_id in source_task_ids}
        overrides.discard(None)
        if len(overrides) > 1:
            raise ValueError(
                "A collapsed single-agent task cannot combine different profile overrides."
            )
        if overrides:
            profile_id = next(iter(overrides))
            profile = next(
                (item for item in self._policy.profiles if item.profile_id == profile_id), None
            )
            if profile is None:
                raise ValueError(f'Unknown requested profile "{profile_id}".')
            if profile.stage != request.stage:
                raise ValueError("A requested profile does not match the orchestration stage.")
            if not set(profile.required_skill_ids).issubset(request.selected_skill_ids):
                raise ValueError("A requested profile requires skills not selected for this run.")
            return profile
        candidates = sorted(
            (item for item in self._policy.profiles if item.stage == request.stage),
            key=lambda item: item.profile_id,
        )
        if not candidates:
            raise ValueError(f'No user profile is available for stage "{request.stage}".')
        for profile in candidates:
            try:
                self._model_for(task.model_tier, profile)
            except ValueError:
                continue
            if set(profile.required_skill_ids).issubset(request.selected_skill_ids):
                return profile
        raise ValueError("No stage profile satisfies the selected skills and model tier.")

    def _model_for(
        self,
        tier: ModelTier,
        profile: AgentExecutionProfile,
    ) -> UserModelSelection:
        for model in sorted(self._policy.models, key=lambda item: item.model_key):
            if model.model_key in profile.allowed_model_keys and tier in model.allowed_tiers:
                return model
        raise ValueError(
            f'Profile "{profile.profile_id}" has no user-selected model for tier "{tier.value}".'
        )

    def _require_plan_intact(
        self, record: OrchestrationRecord, expected: str | None, action: str
    ) -> None:
        if expected is None:
            return
        problems: list[str] = []
        current = orchestration_digest(record)
        if current != expected:
            problems.append(
                f"the plan and its assignments now hash to {current[:12]}, not the "
                f"{expected[:12]} that was presented"
            )
        held = (
            None
            if record.controller_id is None
            else self._controller_runtime.get_controller(record.controller_id).plan
        )
        if held is not None and plan_digest(held) != plan_digest(record.execution_plan):
            problems.append(
                f"the controller holds a plan that hashes to {plan_digest(held)[:12]}, not the "
                f"{plan_digest(record.execution_plan)[:12]} of the orchestration record"
            )
        if not problems:
            return
        self._emit(
            record,
            "orchestration.plan-changed",
            "refused",
            {"action": action, "expected": expected, "found": current, "problems": problems},
        )
        raise ValueError(
            f'Refusing {action} orchestration "{record.orchestration_id}": '
            + "; ".join(problems)
            + "."
        )

    def _build_bindings(
        self,
        record: OrchestrationRecord,
        factory: GraphAgentBindingFactory,
    ) -> dict[str, GraphAgentBinding]:
        self._require_plan_intact(record, record.plan_digest_approved, "running")
        profiles = {profile.profile_id: profile for profile in self._policy.profiles}
        models = {model.model_key: model for model in self._policy.models}
        skills = {skill.id: skill for skill in self._policy.skills}
        tasks = {task.task_id: task for task in record.execution_plan.tasks}
        bindings: dict[str, GraphAgentBinding] = {}
        for assignment in record.assignments:
            profile = profiles[assignment.profile_id]
            model = models[assignment.model_key]
            task = tasks[assignment.task_id]
            selected_skills = tuple(skills[skill_id] for skill_id in assignment.skill_ids)
            context = GraphAgentBindingContext(
                assignment=assignment,
                execution_task=task,
                selected_skills=selected_skills,
                model=model,
                profile=profile,
                snapshot=record.request.snapshot,
            )
            binding = factory(context)
            self._validate_binding(binding, context)
            bindings[assignment.node_id] = _with_selected_skills(binding, selected_skills)
        return bindings

    def _graph_executor(
        self,
        record: OrchestrationRecord,
        services: AgentRuntimeServices,
        bindings: dict[str, GraphAgentBinding],
        factory: GraphAgentBindingFactory,
    ) -> GraphAgentExecutor:
        return GraphAgentExecutor(
            services,
            bindings,
            elastic_binding_factory=lambda node, context: self._elastic_binding(
                record, factory, node
            ),
        )

    def _elastic_binding(
        self,
        record: OrchestrationRecord,
        factory: GraphAgentBindingFactory,
        node: GraphNode,
    ) -> GraphAgentBinding:
        spec = node.elastic
        if spec is None:
            raise ValueError(
                f'Node "{node.node_id}" is not an elastic node, so no elastic binding can be '
                "derived for it."
            )
        root = next(
            (item for item in record.assignments if item.node_id == spec.root_node_id), None
        )
        if root is None:
            raise ValueError(
                f'Elastic node "{node.node_id}" descends from "{spec.root_node_id}", which has no '
                f'worker assignment in orchestration "{record.orchestration_id}".'
            )
        profile = next(item for item in self._policy.profiles if item.profile_id == root.profile_id)
        model = next(item for item in self._policy.models if item.model_key == root.model_key)
        skills = tuple(item for item in self._policy.skills if item.id in root.skill_ids)
        root_task = next(
            item for item in record.execution_plan.tasks if item.task_id == root.task_id
        )
        task = _elastic_plan_task(node, root_task)
        identity = (
            root.agent_identity
            if spec.role is ElasticNodeRole.JOIN
            else f"{root.agent_identity}:elastic:{spec.request.request_id}"
        )
        assignment = root.model_copy(
            update={"node_id": node.node_id, "task_id": task.task_id, "agent_identity": identity}
        )
        context = GraphAgentBindingContext(
            assignment=assignment,
            execution_task=task,
            selected_skills=skills,
            model=model,
            profile=profile,
            snapshot=record.request.snapshot,
            elastic=spec,
        )
        binding = factory(context)
        self._validate_binding(binding, context)
        if spec.role is ElasticNodeRole.CHILD and spec.request is not None:
            self._emit(
                record,
                "orchestration.delegated",
                record.status.value,
                {
                    "delegator_identity": root.agent_identity,
                    "agent_identity": identity,
                    "profile_id": root.profile_id,
                    "capability_ids": root.capability_ids,
                    "elastic": True,
                    "parent_node_id": spec.parent_node_id,
                    "request_id": spec.request.request_id,
                    "scope": spec.request.scope,
                    "max_elastic_depth": record.execution_plan.max_elastic_depth,
                    "max_elastic_nodes": record.execution_plan.max_elastic_nodes,
                },
            )
        return _with_selected_skills(binding, skills)

    def _validate_elastic_caps(self, plan: Plan) -> None:
        for name, ceiling in (
            ("max_elastic_depth", self._policy.max_elastic_depth),
            ("max_elastic_nodes", self._policy.max_elastic_nodes),
        ):
            declared = getattr(plan, name)
            if declared > ceiling:
                raise ValueError(
                    f'Plan "{plan.plan_id}" declares {name} {declared}, above the policy '
                    f"ceiling {name} {ceiling}."
                )

    @staticmethod
    def _validate_binding(binding: GraphAgentBinding, context: GraphAgentBindingContext) -> None:
        if binding.node_id != context.assignment.node_id:
            raise ValueError("A host binding must target the assignment's declared graph node.")
        definition: AgentDefinition = binding.definition
        if definition.identity != context.assignment.agent_identity:
            raise ValueError("Host binding identity does not equal the assigned worker identity.")
        if definition.model_binding != context.model.binding:
            raise ValueError("Host binding model does not equal the user-selected model binding.")
        undeclared = {tool.name for tool in definition.tools} - set(
            context.assignment.allowed_tool_names
        )
        if undeclared:
            raise ValueError(
                f"Host binding declares tools outside the user profile: {sorted(undeclared)}"
            )

    def _next_id(self) -> str:
        orchestration_id, self._counter = self._store.reserve_orchestration_id(start=self._counter)
        return orchestration_id

    def _emit(
        self,
        record: OrchestrationRecord,
        event_type: str,
        status: str,
        payload: dict[str, Any],
        *,
        authority: TelemetryAuthority = TelemetryAuthority.DETERMINISTIC,
    ) -> None:
        self._telemetry.emit(
            event_type,
            TelemetryContext(
                run_id=record.orchestration_id,
                controller_id=record.controller_id,
                stage=record.request.stage,
                trace_id=graph_run_trace_id(record.graph_run_id) if record.graph_run_id else None,
            ),
            actor=TelemetryActor(
                kind="system",
                identifier="agent-sdk-orchestrator",
                role="orchestrator",
            ),
            authority=authority,
            status=status,
            payload=payload,
        )


_UNFINISHED_STATUSES = frozenset(
    {
        GraphNodeStatus.PENDING.value,
        GraphNodeStatus.RUNNABLE.value,
        GraphNodeStatus.RUNNING.value,
    }
)
_RUNNING_PHASES = frozenset(
    {ControllerPhase.EXECUTING, ControllerPhase.REPAIR_REQUIRED, ControllerPhase.ESCALATED}
)


def _implied_by_controller(
    record: OrchestrationRecord, controller: ControllerRecord, run: RunRecord | None = None
) -> tuple[dict[str, Any], str] | None:
    phase = controller.phase
    if phase is ControllerPhase.CANCELLED and record.status is not OrchestrationStatus.CANCELLED:
        return (
            {"status": OrchestrationStatus.CANCELLED},
            f'controller "{controller.controller_id}" is cancelled',
        )
    if (
        record.status is OrchestrationStatus.PREPARED
        and phase is ControllerPhase.AWAITING_PLAN_APPROVAL
        and controller.plan == record.execution_plan
    ):
        return (
            {"status": OrchestrationStatus.AWAITING_PLAN_APPROVAL},
            f'controller "{controller.controller_id}" holds the compiled plan for approval',
        )
    if record.status is OrchestrationStatus.AWAITING_PLAN_APPROVAL:
        if phase is ControllerPhase.DISPATCH_READY:
            return (
                {"status": OrchestrationStatus.APPROVED},
                f'controller "{controller.controller_id}" approved the plan',
            )
        if phase is ControllerPhase.PLANNING and controller.plan_approved is False:
            return (
                {"status": OrchestrationStatus.PREPARED},
                f'controller "{controller.controller_id}" rejected the plan',
            )
    if (
        record.status is OrchestrationStatus.APPROVED
        and phase in _RUNNING_PHASES
        and controller.run_id is not None
    ):
        return (
            {"status": OrchestrationStatus.DISPATCHED, "graph_run_id": controller.run_id},
            f'controller "{controller.controller_id}" dispatched graph run "{controller.run_id}"',
        )
    if record.status is OrchestrationStatus.DISPATCHED and run is not None:
        statuses = run.graph["statuses"]
        failed = GraphNodeStatus.FAILED.value in statuses.values()
        if _UNFINISHED_STATUSES.isdisjoint(statuses.values()) and (
            not failed or phase in {ControllerPhase.REPAIR_REQUIRED, ControllerPhase.ESCALATED}
        ):
            return (
                {"status": _execution_outcome(statuses), "graph_run_id": run.run_id},
                f'graph run "{run.run_id}" has finished',
            )
    return None


def _execution_outcome(statuses: Mapping[str, str]) -> OrchestrationStatus:
    observed = set(statuses.values())
    if GraphNodeStatus.FAILED.value in observed:
        return OrchestrationStatus.FAILED
    if GraphNodeStatus.BLOCKED.value in observed:
        return OrchestrationStatus.BLOCKED
    if GraphNodeStatus.CANCELLED.value in observed:
        return OrchestrationStatus.CANCELLED
    return OrchestrationStatus.EXECUTED


def _profile_skills(profile: AgentExecutionProfile, selected_skill_ids: list[str]) -> list[str]:
    return sorted(set(profile.allowed_skill_ids) & set(selected_skill_ids))


def _worker_identity(
    task: PlanTask,
    source_task_ids: list[str],
    profile: AgentExecutionProfile,
) -> str:
    """Derive the binding identity without allowing a host to improvise authority."""

    if len(source_task_ids) == 1:
        return f"{profile.role}:{source_task_ids[0]}"
    return f"{profile.role}:orchestrated:{task.task_id}"


def _elastic_plan_task(node: GraphNode, root_task: PlanTask) -> PlanTask:
    request = node.elastic.request if node.elastic is not None else None
    return PlanTask(
        task_id=node.node_id,
        scope=root_task.scope,
        locked_interface=root_task.locked_interface,
        instructions=request.instructions if request is not None else root_task.instructions,
        acceptance_criteria=(
            f"Report findings for the declared scope: {request.scope}"
            if request is not None
            else root_task.acceptance_criteria
        ),
        model_tier=root_task.model_tier,
        generality_rank=root_task.generality_rank,
        authorized_artifact_ids=list(root_task.authorized_artifact_ids),
        routing_refs=node.routing_refs,
    )


def _routing_state(request: OrchestrationRequest) -> dict[str, Any]:
    """Build bounded non-secret routing metadata for an optional Jev advisory."""

    return {
        "stage": request.stage,
        "gap_metadata": request.gap_metadata.model_dump(mode="json"),
        "plan": {
            "task_count": len(request.plan.tasks),
            "dependency_count": sum(len(task.dependencies) for task in request.plan.tasks),
            "model_tiers": sorted({task.model_tier.value for task in request.plan.tasks}),
            "elastic_limits": {
                "max_depth": request.plan.max_elastic_depth,
                "max_nodes": request.plan.max_elastic_nodes,
            },
        },
    }


def _execution_plan(plan: Plan, architecture: WorkflowArchitecture) -> Plan:
    if architecture is WorkflowArchitecture.MULTI_AGENT:
        return plan
    ordered = sorted(plan.tasks, key=lambda task: task.task_id)
    tiers = {task.model_tier for task in ordered}
    tier = (
        ModelTier.STRONG
        if ModelTier.STRONG in tiers
        else ModelTier.STANDARD
        if ModelTier.STANDARD in tiers
        else ModelTier.CHEAP
    )
    source_ids = [task.task_id for task in ordered]
    return Plan(
        plan_id=f"{plan.plan_id}:single-agent",
        tasks=[
            PlanTask(
                task_id=f"single-{plan.plan_id}",
                scope=f"orchestrated:{plan.plan_id}",
                locked_interface={
                    "orchestrated_task_ids": source_ids,
                    "original_plan_id": plan.plan_id,
                },
                instructions="\n\n".join(
                    f"[{task.task_id}] {task.instructions}" for task in ordered
                ),
                acceptance_criteria="\n".join(
                    f"[{task.task_id}] {task.acceptance_criteria}" for task in ordered
                ),
                model_tier=tier,
                authorized_artifact_ids=sorted(
                    {artifact for task in ordered for artifact in task.authorized_artifact_ids}
                ),
            )
        ],
        max_elastic_depth=plan.max_elastic_depth,
        max_elastic_nodes=plan.max_elastic_nodes,
    )


def _with_selected_skills(
    binding: GraphAgentBinding,
    selected_skills: tuple[SkillContext, ...],
) -> GraphAgentBinding:
    """Wrap a host task adapter so the approved skill selection is exact and visible."""

    adapter = binding.task_adapter

    def scoped_task(node, context):
        task = adapter(node, context)
        return task.model_copy(update={"skills": list(selected_skills)})

    return dataclass_replace(binding, task_adapter=scoped_task)
