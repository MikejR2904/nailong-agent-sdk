# Copyright (c) 2026 David Michael Indraputra

"""Let an agent ask for exploration beyond its plan and resume with what the explorers found.

The models are scripted. The plan's elastic caps are the approved limits, and the join that
resumes the requester counts against the node cap, so a cap of 2 admits one exploration
request. The policy's ceilings bound what any plan may declare and what a controller may grant.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from nailong_agent_sdk import (
    ELASTIC_REQUEST_TOOL_NAME,
    AgentDefinition,
    AgentExecutionProfile,
    AgentRuntimeServices,
    CapabilityGrant,
    ComplexityRoutingRules,
    GapMetadata,
    GraphAgentBinding,
    GraphAgentBindingContext,
    ModelTier,
    OrchestrationPolicy,
    OrchestrationRequest,
    Orchestrator,
    Plan,
    PlanTask,
    RunStateStore,
    ScopedAgentTask,
    ScriptedModel,
    SharedSubstrateSnapshot,
    TaskScope,
    TerminationPolicy,
    UserModelSelection,
    VersionedInstructions,
    core_tool_definitions,
)

SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {"status": {"const": "complete"}, "summary": {"type": "string"}},
    "required": ["status", "summary"],
    "additionalProperties": False,
}


def final(summary: str) -> dict:
    return {"type": "final", "output": {"status": "complete", "summary": summary}}


def binding_factory(context: GraphAgentBindingContext) -> GraphAgentBinding:
    role = "planned" if context.elastic is None else context.elastic.role.value
    turns = {
        "planned": [
            {
                "type": "tool-call",
                "call": {
                    "id": "ask",
                    "name": ELASTIC_REQUEST_TOOL_NAME,
                    "arguments": {
                        "request_id": "reset-paths",
                        "scope": "REQ-RESET",
                        "instructions": "List every path that drives reset_n.",
                        "reason": "The reset section names paths without listing them.",
                    },
                },
            },
            final("Asked for a survey of the reset paths."),
        ],
        "child": [final("reset_n drives three paths.")],
        "join": [final("Reset review finished using the survey.")],
    }[role]
    tools = [tool for tool in core_tool_definitions() if tool.name == ELASTIC_REQUEST_TOOL_NAME]
    definition = AgentDefinition(
        identity=context.assignment.agent_identity,
        instructions=VersionedInstructions(version="example-v1", text="Review the bounded task."),
        input_schema={"type": "object", "additionalProperties": False},
        tools=tools if role == "planned" else [],
        model_binding=context.model.binding,
        output_schema=SUMMARY_SCHEMA,
        termination_policy=TerminationPolicy(max_iterations=3, status_field="status"),
    )

    def task_adapter(node, _graph_context) -> ScopedAgentTask:
        return ScopedAgentTask(
            id=node.task_id or node.node_id,
            input={},
            scope=TaskScope(label=context.execution_task.scope),
            locked_interface=context.execution_task.locked_interface,
            instructions=context.execution_task.instructions,
            acceptance_criteria=[context.execution_task.acceptance_criteria],
        )

    return GraphAgentBinding(
        node_id=context.assignment.node_id,
        definition=definition,
        task_adapter=task_adapter,
        model_factory=lambda _node, _graph_context: ScriptedModel(turns),
    )


async def main() -> None:
    run_root = Path(".agent-runs/elastic-example")
    policy = OrchestrationPolicy(
        policy_id="elastic-review-policy-v1",
        routing_rules=ComplexityRoutingRules(
            multi_agent_min_categories=2,
            multi_agent_min_blast_radius=3,
        ),
        models=[
            UserModelSelection(
                model_key="selected-host-model",
                binding={"provider": "host", "model": "replace-with-selected-provider"},
                allowed_tiers=[ModelTier.STANDARD],
            )
        ],
        profiles=[
            AgentExecutionProfile(
                profile_id="rtl-reviewer",
                stage="rtl-development",
                role="rtl-reviewer",
                allowed_model_keys=["selected-host-model"],
                allowed_tool_names=[ELASTIC_REQUEST_TOOL_NAME],
                capability_grant=CapabilityGrant(
                    role="rtl-reviewer", capabilities=["graph.elastic.request"]
                ),
            )
        ],
        max_elastic_depth=1,
        max_elastic_nodes=2,
    )
    request = OrchestrationRequest(
        request_id="elastic-review-request-v1",
        stage="rtl-development",
        snapshot=SharedSubstrateSnapshot(
            snapshot_id="locked-rtl-spec-v1",
            version="1.0.0",
            content_hash="example-locked-specification-hash",
        ),
        gap_metadata=GapMetadata(categories_touched=["rtl"], blast_radius=1),
        plan=Plan(
            plan_id="elastic-review-plan-v1",
            tasks=[
                PlanTask(
                    task_id="review-reset",
                    scope="REQ-RESET",
                    locked_interface={"signals": [{"id": "reset_n"}]},
                    instructions="Review reset requirements.",
                    acceptance_criteria="Return source-backed reset findings.",
                    model_tier=ModelTier.STANDARD,
                )
            ],
            max_elastic_depth=1,
            max_elastic_nodes=2,
        ),
    )

    orchestrator = Orchestrator(run_root, policy)
    prepared = await orchestrator.prepare(request)
    presented = orchestrator.submit_for_approval(prepared.orchestration_id)
    approved = orchestrator.approve(presented.orchestration_id, True, "Example designer approval.")
    completed = await orchestrator.dispatch_and_execute(
        approved.orchestration_id,
        AgentRuntimeServices.open(run_root),
        binding_factory,
    )
    graph = RunStateStore(run_root).load(completed.graph_run_id).graph
    print(
        {
            "status": completed.status.value,
            "nodes": sorted(graph["statuses"]),
            "spawn_records": [
                (item["request"]["request_id"], item["status"]) for item in graph["spawn_records"]
            ],
        }
    )


if __name__ == "__main__":
    asyncio.run(main())
