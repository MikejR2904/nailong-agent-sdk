# Copyright (c) 2026 David Michael Indraputra

"""User-owned orchestration policy, request, and persisted-decision contracts.

The design follows the framework's planning-stage instruction to bind a
read-only source snapshot, a selected skill bundle, and a tool subset before the
agentic workflow starts (systems design, p. 41), and implements the framework's
deterministic complexity route between single- and multi-agent workflows (p. 42).
"""

from __future__ import annotations

import posixpath
from enum import StrEnum
from pathlib import PurePosixPath

from pydantic import Field, model_validator

from ...foundations.contracts import ModelBinding, SkillContext, StrictModel
from ...foundations.hashing import canonical_hash
from ...foundations.identifiers import require_unique
from ...integrations.jev.architecture import JevArchitectureAdvice
from ...state.elastic import (
    DEFAULT_MAX_ELASTIC_DEPTH,
    DEFAULT_MAX_ELASTIC_NODES,
    MAX_ELASTIC_DEPTH_LIMIT,
    MAX_ELASTIC_NODES_LIMIT,
)
from ...state.orchestration_models import ComplexityRoutingRules, GapMetadata, WorkflowArchitecture
from ...state.planning import ModelTier, Plan
from ...state.shared_state import SharedSubstrateSnapshot
from ...tools.policy import CapabilityGrant

MAX_AUTHORIZER_CHARS = 128


class OrchestrationStatus(StrEnum):
    PREPARED = "prepared"
    AWAITING_PLAN_APPROVAL = "awaiting-plan-approval"
    APPROVED = "approved"
    DISPATCHED = "dispatched"
    EXECUTED = "executed"
    FAILED = "failed"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"


class UserModelSelection(StrictModel):
    """A named, user-approved provider/model binding usable for listed tiers."""

    model_key: str = Field(min_length=1)
    binding: ModelBinding
    allowed_tiers: list[ModelTier] = Field(min_length=1)

    @model_validator(mode="after")
    def tiers_are_unique(self) -> UserModelSelection:
        if len(self.allowed_tiers) != len(set(self.allowed_tiers)):
            raise ValueError("A model selection may list each model tier only once.")
        return self


class AgentExecutionProfile(StrictModel):
    """One user-defined worker envelope for a stage and role.

    It names only identifiers.  Executable models, tool callbacks, credentials,
    and verification gates stay in the embedding host and are supplied through
    ``GraphAgentBindingFactory`` after approval.
    """

    profile_id: str = Field(min_length=1)
    stage: str = Field(min_length=1)
    role: str = Field(min_length=1)
    allowed_skill_ids: list[str] = Field(default_factory=list)
    required_skill_ids: list[str] = Field(default_factory=list)
    allowed_model_keys: list[str] = Field(min_length=1)
    allowed_tool_names: list[str] = Field(default_factory=list)
    capability_grant: CapabilityGrant
    max_instances: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def profile_authority_is_consistent(self) -> AgentExecutionProfile:
        if self.capability_grant.role != self.role:
            raise ValueError("Agent profile role must equal its capability grant role.")
        require_unique(self.allowed_skill_ids, "Agent profile allowed_skill_ids")
        require_unique(self.required_skill_ids, "Agent profile required_skill_ids")
        unpermitted = sorted(set(self.required_skill_ids) - set(self.allowed_skill_ids))
        if unpermitted:
            raise ValueError(
                f"Agent profile required skills {unpermitted} must be permitted skills."
            )
        require_unique(self.allowed_model_keys, "Agent profile allowed_model_keys")
        require_unique(self.allowed_tool_names, "Agent profile allowed_tool_names")
        return self


class GrantExpansion(StrictModel):
    """Authority a named person gave one worker profile beyond what the delegator holds."""

    profile_id: str = Field(min_length=1)
    capabilities: list[str] = Field(default_factory=list)
    allowed_paths: list[str] = Field(default_factory=list)
    authorized_by: str = Field(min_length=1, max_length=MAX_AUTHORIZER_CHARS)

    @model_validator(mode="after")
    def expansion_grants_something(self) -> GrantExpansion:
        if not self.capabilities and not self.allowed_paths:
            raise ValueError(
                f'Grant expansion for profile "{self.profile_id}" must list at least one '
                "capability or allowed path."
            )
        require_unique(self.capabilities, "Grant expansion capabilities")
        require_unique(self.allowed_paths, "Grant expansion allowed_paths")
        return self


class OrchestrationPolicy(StrictModel):
    """User-owned boundary for skills, models, tools, permissions, and scale.

    When ``delegator_grant`` is set, no worker profile may hold a capability or path that grant
    does not hold, unless a ``GrantExpansion`` names the profile and the person who authorized the
    difference. Without it the profiles' grants are taken as given, as before.
    """

    policy_id: str = Field(min_length=1)
    routing_rules: ComplexityRoutingRules
    skills: list[SkillContext] = Field(default_factory=list)
    models: list[UserModelSelection] = Field(min_length=1)
    profiles: list[AgentExecutionProfile] = Field(min_length=1)
    max_total_agents: int = Field(default=8, ge=1)
    max_parallel_agents: int = Field(default=4, ge=1)
    max_repair_attempts: int = Field(default=1, ge=0)
    multi_agent_enabled: bool = True
    max_elastic_depth: int = Field(
        default=DEFAULT_MAX_ELASTIC_DEPTH, ge=0, le=MAX_ELASTIC_DEPTH_LIMIT
    )
    max_elastic_nodes: int = Field(
        default=DEFAULT_MAX_ELASTIC_NODES, ge=0, le=MAX_ELASTIC_NODES_LIMIT
    )
    delegator_grant: CapabilityGrant | None = None
    grant_expansions: list[GrantExpansion] = Field(default_factory=list)

    @model_validator(mode="after")
    def delegation_stays_within_the_delegator(self) -> OrchestrationPolicy:
        if self.delegator_grant is None:
            if self.grant_expansions:
                raise ValueError("grant_expansions require a delegator_grant to expand.")
            return self
        require_unique(
            [item.profile_id for item in self.grant_expansions],
            "Grant expansion profile IDs",
        )
        profiles = {profile.profile_id: profile for profile in self.profiles}
        expansions = {item.profile_id: item for item in self.grant_expansions}
        unknown = sorted(set(expansions) - set(profiles))
        if unknown:
            raise ValueError(f"Grant expansions name unknown profiles: {unknown}.")
        for profile_id, profile in profiles.items():
            _check_delegation(self.delegator_grant, profile, expansions.get(profile_id))
        return self

    @model_validator(mode="after")
    def configuration_ids_are_consistent(self) -> OrchestrationPolicy:
        skill_ids = [skill.id for skill in self.skills]
        model_ids = [model.model_key for model in self.models]
        profile_ids = [profile.profile_id for profile in self.profiles]
        require_unique(skill_ids, "Orchestration skill IDs")
        require_unique(model_ids, "Orchestration model keys")
        require_unique(profile_ids, "Orchestration profile IDs")
        known_skills = set(skill_ids)
        known_models = set(model_ids)
        for profile in self.profiles:
            if not set(profile.allowed_skill_ids).issubset(known_skills):
                raise ValueError(f'Profile "{profile.profile_id}" names unknown skills.')
            if not set(profile.allowed_model_keys).issubset(known_models):
                raise ValueError(f'Profile "{profile.profile_id}" names unknown models.')
        if self.max_parallel_agents > self.max_total_agents:
            raise ValueError("max_parallel_agents cannot exceed max_total_agents.")
        return self


class OrchestrationRequest(StrictModel):
    """A proposed plan and its explicitly selected runtime envelope."""

    request_id: str = Field(min_length=1)
    stage: str = Field(min_length=1)
    snapshot: SharedSubstrateSnapshot
    gap_metadata: GapMetadata
    plan: Plan
    selected_skill_ids: list[str] = Field(default_factory=list)
    profile_id_by_task_id: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def selected_skill_ids_are_unique(self) -> OrchestrationRequest:
        require_unique(self.selected_skill_ids, "Selected skill IDs")
        task_ids = {task.task_id for task in self.plan.tasks}
        unknown_task_ids = set(self.profile_id_by_task_id) - task_ids
        if unknown_task_ids:
            raise ValueError(
                f"Profile overrides reference unknown plan tasks: {sorted(unknown_task_ids)}"
            )
        return self


class WorkerAssignment(StrictModel):
    """One auditable authorization-limited worker assignment in an execution plan."""

    node_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    profile_id: str = Field(min_length=1)
    agent_identity: str = Field(min_length=1)
    model_key: str = Field(min_length=1)
    skill_ids: list[str] = Field(default_factory=list)
    allowed_tool_names: list[str] = Field(default_factory=list)
    capability_ids: list[str] = Field(default_factory=list)
    delegation_expansion: GrantExpansion | None = None


class OrchestrationRecord(StrictModel):
    """Persisted non-secret orchestration decision and dispatch record."""

    schema_version: str = "agent-sdk-orchestration-v1"
    orchestration_id: str = Field(min_length=1)
    request: OrchestrationRequest
    policy_id: str = Field(min_length=1)
    deterministic_architecture: WorkflowArchitecture
    architecture: WorkflowArchitecture
    routing_advice: JevArchitectureAdvice | None = None
    execution_plan: Plan
    assignments: list[WorkerAssignment] = Field(min_length=1)
    status: OrchestrationStatus = OrchestrationStatus.PREPARED
    controller_id: str | None = None
    graph_run_id: str | None = None
    plan_digest_presented: str | None = None
    plan_digest_approved: str | None = None


def _check_delegation(
    delegator: CapabilityGrant, profile: AgentExecutionProfile, expansion: GrantExpansion | None
) -> None:
    granted = profile.capability_grant
    extra = set(granted.capabilities) - set(delegator.capabilities)
    outside = [
        path
        for path in granted.allowed_paths
        if not any(_path_within(path, parent) for parent in delegator.allowed_paths)
    ]
    if expansion is not None:
        _check_expansion(delegator, profile, expansion, outside)
        extra -= set(expansion.capabilities)
        outside = [path for path in outside if path not in expansion.allowed_paths]
    if extra:
        raise ValueError(
            f'Profile "{profile.profile_id}" grants capabilities {sorted(extra)} that the '
            f'delegator grant for role "{delegator.role}" does not hold and no grant expansion '
            "authorizes."
        )
    if outside:
        raise ValueError(
            f'Profile "{profile.profile_id}" allows paths {outside} outside the delegator '
            f'grant for role "{delegator.role}" and no grant expansion authorizes them.'
        )


def _check_expansion(
    delegator: CapabilityGrant,
    profile: AgentExecutionProfile,
    expansion: GrantExpansion,
    outside: list[str],
) -> None:
    granted = profile.capability_grant
    for what, listed, held, beyond in (
        ("capabilities", expansion.capabilities, granted.capabilities, delegator.capabilities),
        ("allowed paths", expansion.allowed_paths, granted.allowed_paths, None),
    ):
        stray = [item for item in listed if item not in held]
        if stray:
            raise ValueError(
                f'Grant expansion for profile "{profile.profile_id}" lists {what} the profile '
                f"does not grant: {stray}."
            )
        already = (
            [item for item in listed if item in beyond]
            if beyond is not None
            else [item for item in listed if item not in outside]
        )
        if already:
            raise ValueError(
                f'Grant expansion for profile "{profile.profile_id}" lists {what} {already} that '
                f'the delegator grant for role "{delegator.role}" already covers.'
            )


def _path_within(child: str, parent: str) -> bool:
    child_parts = _path_parts(child)
    parent_parts = _path_parts(parent)
    return ".." not in child_parts and child_parts[: len(parent_parts)] == parent_parts


def _path_parts(path: str) -> tuple[str, ...]:
    return PurePosixPath(posixpath.normpath(path.replace("\\", "/"))).parts


def plan_digest(plan: Plan) -> str:
    """The canonical hash of a plan."""

    return canonical_hash(plan.model_dump(mode="json"))


def orchestration_digest(record: OrchestrationRecord) -> str:
    """The hash of what an approval covers: the execution plan, who runs it and how."""

    return canonical_hash(
        {
            "plan": record.execution_plan.model_dump(mode="json"),
            "assignments": [item.model_dump(mode="json") for item in record.assignments],
            "architecture": record.architecture.value,
            "policy_id": record.policy_id,
        }
    )
