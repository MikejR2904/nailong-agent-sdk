import pytest

from nailong_agent_sdk.agent.orchestrator import OrchestrationStatus, Orchestrator
from nailong_agent_sdk.agent.orchestrator.models import orchestration_digest, plan_digest
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from tests.support.agents import arun
from tests.support.orchestration import (
    close_all,
    make_factory,
    make_policy,
    make_request,
    plan_of,
)


def presented(tmp_path):
    orchestrator = Orchestrator(tmp_path, make_policy())
    record = arun(orchestrator.prepare(make_request(blast=5)))
    submitted = orchestrator.submit_for_approval(record.orchestration_id)
    return orchestrator, submitted


def events(orchestrator, record, event_type):
    return [
        item
        for item in orchestrator._telemetry.list_events(record.orchestration_id, limit=200)
        if item.event_type == event_type
    ]


def run(orchestrator, record, tmp_path):
    services = AgentRuntimeServices.open(tmp_path)
    try:
        return arun(
            orchestrator.dispatch_and_execute(record.orchestration_id, services, make_factory()),
            timeout=300,
        )
    finally:
        close_all(orchestrator, services)


def tamper(orchestrator, record, **changes):
    orchestrator._store.save(orchestrator.get(record.orchestration_id).model_copy(update=changes))


def test_presenting_a_plan_records_its_digest_on_the_record_and_in_the_event(tmp_path):
    orchestrator, record = presented(tmp_path)
    (event,) = events(orchestrator, record, "orchestration.plan-presented")
    assert record.plan_digest_presented == orchestration_digest(record)
    assert event.payload["plan_digest"] == record.plan_digest_presented
    assert record.plan_digest_approved is None
    orchestrator._telemetry.close()


def test_approving_records_the_digest_that_was_approved(tmp_path):
    orchestrator, record = presented(tmp_path)
    approved = orchestrator.approve(record.orchestration_id, True, "ok")
    assert approved.plan_digest_approved == record.plan_digest_presented
    (event,) = events(orchestrator, record, "orchestration.plan-decision")
    assert event.payload["plan_digest"] == record.plan_digest_presented
    orchestrator._telemetry.close()


def test_a_plan_changed_after_it_was_presented_cannot_be_approved(tmp_path):
    orchestrator, record = presented(tmp_path)
    changed = record.assignments[0].model_copy(update={"capability_ids": ["filesystem.delete"]})
    tamper(orchestrator, record, assignments=[changed, *record.assignments[1:]])
    with pytest.raises(ValueError, match="Refusing approving orchestration.*now hash to"):
        orchestrator.approve(record.orchestration_id, True, "ok")
    assert (
        orchestrator.get(record.orchestration_id).status
        is OrchestrationStatus.AWAITING_PLAN_APPROVAL
    )
    (event,) = events(orchestrator, record, "orchestration.plan-changed")
    assert (
        event.payload["action"] == "approving"
        and event.payload["expected"] != event.payload["found"]
    )
    orchestrator._telemetry.close()


def test_a_plan_changed_after_approval_cannot_be_dispatched(tmp_path):
    orchestrator, record = presented(tmp_path)
    orchestrator.approve(record.orchestration_id, True, "ok")
    changed = record.assignments[0].model_copy(update={"capability_ids": ["filesystem.delete"]})
    tamper(orchestrator, record, assignments=[changed, *record.assignments[1:]])
    with pytest.raises(
        ValueError, match='Refusing running orchestration ".*": the plan and its assignments'
    ):
        run(orchestrator, record, tmp_path)


def test_a_plan_the_record_and_its_digest_were_both_changed_is_caught_by_the_controller(tmp_path):
    orchestrator, record = presented(tmp_path)
    orchestrator.approve(record.orchestration_id, True, "ok")
    current = orchestrator.get(record.orchestration_id)
    other = current.execution_plan.model_copy(update={"plan_id": "swapped"})
    swapped = current.model_copy(update={"execution_plan": other})
    tamper(
        orchestrator,
        record,
        execution_plan=other,
        plan_digest_presented=orchestration_digest(swapped),
        plan_digest_approved=orchestration_digest(swapped),
    )
    with pytest.raises(ValueError, match="the controller holds a plan that hashes to"):
        run(orchestrator, record, tmp_path)


def test_an_unchanged_plan_runs(tmp_path):
    orchestrator, record = presented(tmp_path)
    orchestrator.approve(record.orchestration_id, True, "ok")
    executed = run(orchestrator, record, tmp_path)
    assert executed.status is OrchestrationStatus.EXECUTED


def test_a_record_from_before_the_digest_existed_is_not_refused(tmp_path):
    orchestrator, record = presented(tmp_path)
    orchestrator.approve(record.orchestration_id, True, "ok")
    tamper(orchestrator, record, plan_digest_presented=None, plan_digest_approved=None)
    assert run(orchestrator, record, tmp_path).status is OrchestrationStatus.EXECUTED


def test_rejecting_a_plan_clears_the_approved_digest_and_representing_sets_a_new_one(tmp_path):
    orchestrator, record = presented(tmp_path)
    rejected = orchestrator.approve(record.orchestration_id, False, "not yet")
    assert rejected.plan_digest_approved is None
    again = orchestrator.submit_for_approval(record.orchestration_id)
    assert again.plan_digest_presented == record.plan_digest_presented
    orchestrator._telemetry.close()


def test_a_rejection_is_not_blocked_by_a_changed_plan(tmp_path):
    orchestrator, record = presented(tmp_path)
    changed = record.assignments[0].model_copy(update={"capability_ids": ["filesystem.delete"]})
    tamper(orchestrator, record, assignments=[changed, *record.assignments[1:]])
    rejected = orchestrator.approve(record.orchestration_id, False, "no")
    assert rejected.status is OrchestrationStatus.PREPARED
    orchestrator._telemetry.close()


def test_the_digest_follows_the_assignments_and_the_plan(tmp_path):
    orchestrator, record = presented(tmp_path)
    changed = record.assignments[0].model_copy(update={"allowed_tool_names": ["extra"]})
    altered = record.model_copy(update={"assignments": [changed, *record.assignments[1:]]})
    assert orchestration_digest(altered) != orchestration_digest(record)
    assert plan_digest(plan_of(2)) != plan_digest(plan_of(3))
    assert plan_digest(plan_of(3)) == plan_digest(plan_of(3))
    orchestrator._telemetry.close()
