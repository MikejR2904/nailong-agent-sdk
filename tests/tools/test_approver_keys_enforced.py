import asyncio
import json
from dataclasses import replace

import pytest

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskOptionError, TaskRunOptions
from nailong_agent_sdk.observability.telemetry_models import DecisionSource, TelemetryAuthority
from nailong_agent_sdk.starter import Decision, Toolbox, tool
from nailong_agent_sdk.state.harness_coordinator import HarnessCoordinator
from nailong_agent_sdk.tools.approvals import ApprovalRegistry, ApprovalStatus
from nailong_agent_sdk.tools.decision_signatures import (
    call_decision_message,
    request_decision_message,
    signed_source,
)
from tests.agent.test_task_preapprovals import BUILTIN, CALL, ENDPOINT
from tests.support.agents import arun, definition, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat
from tests.support.plans import simple_plan
from tests.support.tools import build, call, invocation, run
from tests.tools.test_signed_decisions import KEYS, LEAD

UNSIGNED = DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="lead")


def runner(tmp_path):
    return AgentTaskRunner(
        AgentRuntimeServices.open(tmp_path / "service"),
        transport=ScriptedChatTransport([CALL, final_chat()]),
        approver_keys=KEYS,
    )


def options(**permissions):
    return TaskRunOptions.model_validate(
        {
            "model_endpoint": ENDPOINT,
            "permissions": {"capabilities": ["draft.write"], **permissions},
            "declared_output_paths": ["out.txt"],
        }
    )


WRITER = definition(tools=[BUILTIN["write_draft"]], max_iterations=6)


def test_a_runner_with_keys_refuses_an_unsigned_person_and_accepts_a_signed_one(tmp_path):
    subject = runner(tmp_path)

    async def scenario():
        running = asyncio.create_task(
            subject.run(WRITER, task(), options(approval_mode="wait", approval_timeout_seconds=20))
        )
        waiting = []
        while not waiting and not running.done():
            await asyncio.sleep(0.02)
            try:
                waiting = subject.approvals("t1")
            except ValueError:
                continue
        request = waiting[0]
        with pytest.raises(ValueError, match='the decision by "lead" is not signed'):
            subject.decide_approval("t1", request.approval_id, True, source=UNSIGNED)
        signed = signed_source(request_decision_message(request, True, "lead"), LEAD)
        subject.decide_approval("t1", request.approval_id, True, source=signed)
        return await running

    assert arun(scenario()).status.value == "completed"


def test_an_unsigned_person_cannot_approve_in_advance_either(tmp_path):
    ahead = options(approved_capabilities=["draft.write"])
    with pytest.raises(TaskOptionError, match='lists "draft.write", but .* is not signed'):
        arun(runner(tmp_path).run(WRITER, task(), ahead, approved_by=UNSIGNED))


def test_the_coordinator_passes_its_keys_to_every_run(tmp_path):
    coordinator = HarnessCoordinator(tmp_path, approver_keys=KEYS)
    run_id = coordinator.start_run(simple_plan()).run_id
    request = coordinator.approvals(run_id).request(run_id, "node:t1", "files.erase", "why")
    with pytest.raises(ValueError, match="is not signed"):
        coordinator.submit_approval(run_id, request.approval_id, True, source=UNSIGNED)


@pytest.mark.parametrize("claimed", [None, "human"])
def test_an_approval_edited_into_the_file_is_not_used(tmp_path, claimed):
    path = tmp_path / "approvals.json"
    request = ApprovalRegistry(path, approver_keys=KEYS).request("r", "n", "cap", "why")
    stored = json.loads(path.read_text("utf-8"))
    stored["requests"][0].update(status="approved", decision_authority=claimed, decided_by="lead")
    path.write_text(json.dumps(stored), "utf-8")
    fresh = ApprovalRegistry(path, approver_keys=KEYS)
    assert fresh.unproven(fresh.get(request.approval_id)) is not None
    assert fresh.consume(request.approval_id) is False


def test_a_signed_approval_survives_a_restart(tmp_path):
    path = tmp_path / "approvals.json"
    registry = ApprovalRegistry(path, approver_keys=KEYS)
    request = registry.request("r", "n", "cap", "why")
    signed = signed_source(request_decision_message(request, True, "lead"), LEAD)
    registry.submit(request.approval_id, True, source=signed)
    assert ApprovalRegistry(path, approver_keys=KEYS).consume(request.approval_id) is True


def test_a_tool_call_is_refused_when_its_stored_approval_is_not_proven(tmp_path):
    approvals = ApprovalRegistry(tmp_path / "approvals.json")
    executor, ctx = build(tmp_path, approvals=approvals, declared=("a.txt",), approve=())
    blocked = run(call(executor, "write_draft", path="a.txt", content="x"))
    approvals.submit(blocked.output["approval_id"], True, source=UNSIGNED)
    approvals._approver_keys = KEYS
    refused = run(call(executor, "write_draft", path="a.txt", content="x"))
    assert refused.status == "blocked" and "is stored as approved, but" in refused.error
    assert not (ctx.run_root / "a.txt").exists()


def save(path: str) -> str:
    return path


def answered(approve, run_id="t1"):
    box = Toolbox(
        [tool(save, description="Save.", needs_approval=True)], approve=approve, approver_keys=KEYS
    )
    context = invocation("save", {"path": "a.sdc"}, "call-3")
    context = replace(context, task=context.task.model_copy(update={"id": run_id}))
    return run(box.execute(box.definitions[0], context))


def test_a_signed_call_decision_holds_for_one_run_only():
    kept = []

    def sign(request):
        message = call_decision_message(
            request.tool, request.arguments, request.call_id, True, "lead", run_id=request.run_id
        )
        kept.append(Decision(True, signed_source(message, LEAD)))
        return kept[-1]

    assert answered(sign, "run-1").status == "succeeded"
    again = answered(lambda _request: kept[0], "run-2")
    assert again.status == "blocked" and "does not match this decision" in again.error


def test_a_bare_yes_is_refused_when_deciders_must_sign():
    refused = answered(lambda _request: True)
    assert refused.status == "blocked" and "does not say who made it" in refused.error


def test_without_keys_a_stored_approval_works_as_before(tmp_path):
    registry = ApprovalRegistry(tmp_path / "approvals.json")
    request = registry.request("r", "n", "cap", "why")
    approved = registry.submit(request.approval_id, True)
    assert approved.status is ApprovalStatus.APPROVED and registry.unproven(approved) is None
