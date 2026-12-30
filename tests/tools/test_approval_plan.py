import json
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskOptionError, TaskRunOptions
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from nailong_agent_sdk.observability.telemetry_models import TelemetryAuthority
from nailong_agent_sdk.tools.approval_plan import (
    PLAN_APPROVED_EVENT,
    PLAN_DEVIATION_EVENT,
    ApprovalPlan,
    PlanDecision,
    PlanEnforcer,
    PlanStep,
    approve_plan,
    plan_decision_message,
    render_plan,
    rendered_sha256,
)
from nailong_agent_sdk.tools.approvals import ApprovalEventKind, ApprovalRegistry
from nailong_agent_sdk.tools.authorization_policy import AuthorizationPolicy, DeciderClass
from nailong_agent_sdk.tools.decision_signatures import ApproverKeys
from tests.agent.test_task_preapprovals import BUILTIN, ENDPOINT
from tests.support.agents import arun, definition, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat

AGENT = definition(tools=[BUILTIN["write_draft"]], max_iterations=10)
NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


def step(**fields):
    base = {"id": "drafts", "tool": "write_draft", "targets": ["out/*.txt"], "max_calls": 2}
    return PlanStep(**{**base, **fields})


def plan(*steps, **fields):
    base = {"plan_id": "p1", "created_by": "agent-x", "steps": list(steps) or [step()]}
    return ApprovalPlan(**{**base, **fields})


def write(call_id, path, content="x"):
    return tool_chat(call_id, "write_draft", {"path": path, "content": content})


def test_a_plan_has_a_stable_digest_and_a_rendering_a_person_can_read():
    first = plan(
        step(note="drafts only"),
        step(id="logs", tool="append_log", targets=["logs/*"], max_calls=5),
    )
    assert (
        first.digest
        == plan(
            step(note="drafts only"),
            step(id="logs", tool="append_log", targets=["logs/*"], max_calls=5),
        ).digest
    )
    text = render_plan(first)
    assert "Plan p1 by agent-x" in text and "At most 7 call(s) in all." in text
    assert "[drafts] up to 2 call(s) on out/*.txt (drafts only)" in text
    assert rendered_sha256(first) == rendered_sha256(first)
    assert plan(step(max_calls=3)).digest != first.digest


def test_the_total_is_the_smaller_of_the_steps_and_the_cap():
    assert plan(step(max_calls=5), max_total_calls=3).total_calls == 3
    assert plan(step(max_calls=5), max_total_calls=9).total_calls == 5


def test_a_bad_plan_is_refused_with_the_field_named():
    with pytest.raises(ValidationError, match="distinct"):
        plan(step(), step())
    with pytest.raises(ValidationError, match="climbs out of the workspace"):
        step(targets=["../etc/*"])
    with pytest.raises(ValidationError, match="timestamp with a UTC offset"):
        plan(expires_at_utc="tomorrow")
    with pytest.raises(ValidationError):
        plan(max_total_calls=0)


def enforcer(approved_plan=None, **fields):
    chosen = approved_plan or plan()
    return PlanEnforcer(chosen, approve_plan(chosen, "lead", now=NOW), clock=lambda: NOW, **fields)


def admit(subject, registry, tool="write_draft", path="out/a.txt", **fields):
    arguments = {"path": path, "content": "x"}
    return subject.admit(
        registry,
        run_id=fields.get("run_id", "r1"),
        node_id="n1",
        tool=tool,
        capability="draft.write",
        arguments=arguments,
        paths=[path] if path else [],
        paths_known=True,
        digest="d" * 64,
        required_class=fields.get("required_class"),
        required_rule=None,
        required_approvers=None,
    )


def test_a_call_inside_the_plan_gets_a_single_use_approval_decided_by_the_approver():
    registry, subject = ApprovalRegistry(), enforcer()
    granted = admit(subject, registry)
    assert granted.status.value == "approved" and granted.single_use
    assert granted.decided_by == "lead" and granted.plan_sha256 == subject.digest
    assert granted.plan_step == "drafts" and subject.used() == {"drafts": 1}


def test_calls_that_do_not_fit_are_deviations_recorded_with_their_reason():
    registry, subject = ApprovalRegistry(), enforcer()
    assert admit(subject, registry, path="elsewhere/a.txt") is None
    assert admit(subject, registry, tool="delete_file") is None
    assert admit(subject, registry, path="out/../../secret.txt") is None
    reasons = [item["reason"] for item in subject.deviations]
    assert all("no step of plan" in item for item in reasons) and len(reasons) == 3
    assert subject.used() == {}


def test_a_step_runs_out_and_so_does_the_plan():
    registry = ApprovalRegistry()
    subject = enforcer(plan(step(max_calls=1), max_total_calls=5))
    assert admit(subject, registry) is not None
    assert admit(subject, registry) is None
    assert "used up (1 call(s))" in subject.deviations[-1]["reason"]
    capped = enforcer(plan(step(max_calls=5), max_total_calls=2))
    for _ in range(2):
        assert admit(capped, registry) is not None
    assert admit(capped, registry) is None
    assert "plan's 2 call(s) are used up" in capped.deviations[-1]["reason"]


def test_an_expired_plan_and_another_run_are_refused():
    registry = ApprovalRegistry()
    expiring = plan(expires_at_utc=(NOW + timedelta(hours=1)).isoformat(), run_id="r1")
    subject = enforcer(expiring)
    assert admit(subject, registry) is not None
    assert admit(subject, registry, run_id="r2") is None
    assert 'the plan is for run "r1"' in subject.deviations[-1]["reason"]
    late = PlanEnforcer(
        expiring,
        approve_plan(expiring, "lead", now=NOW),
        clock=lambda: NOW + timedelta(hours=2),
    )
    assert admit(late, registry) is None and "expired at" in late.deviations[-1]["reason"]


def test_a_step_can_require_argument_values_and_no_path():
    registry = ApprovalRegistry()
    pinned = enforcer(plan(step(arguments={"content": "x"}, id="pinned")))
    assert admit(pinned, registry) is not None
    odd = pinned.admit(
        registry,
        run_id="r1",
        node_id="n1",
        tool="write_draft",
        capability="draft.write",
        arguments={"path": "out/a.txt", "content": "other"},
        paths=["out/a.txt"],
        paths_known=True,
        digest="e" * 64,
        required_class=None,
        required_rule=None,
        required_approvers=None,
    )
    assert odd is None
    free = enforcer(plan(step(targets=[], tool="run_command", id="cmd")))
    assert (
        free.admit(
            registry,
            run_id="r1",
            node_id="n1",
            tool="run_command",
            capability="c",
            arguments={},
            paths=[],
            paths_known=True,
            digest=None,
            required_class=None,
            required_rule=None,
            required_approvers=None,
        )
        is not None
    )
    assert (
        free.admit(
            registry,
            run_id="r1",
            node_id="n1",
            tool="run_command",
            capability="c",
            arguments={},
            paths=["x"],
            paths_known=True,
            digest=None,
            required_class=None,
            required_rule=None,
            required_approvers=None,
        )
        is None
    )


def test_the_class_the_policy_requires_still_decides_who_may_approve():
    registry = ApprovalRegistry()
    chosen = plan()
    model = PlanEnforcer(
        chosen,
        approve_plan(chosen, "bot", authority=TelemetryAuthority.MODEL_MEDIATED, now=NOW),
        clock=lambda: NOW,
    )
    assert admit(model, registry, required_class="H") is None
    assert "needs a H decision" in model.deviations[-1]["reason"]
    pending = registry.list()
    assert len(pending) == 1 and pending[0].status.value == "pending"
    person = enforcer(chosen)
    assert admit(person, registry, required_class="H") is not None


def test_what_the_approver_saw_must_be_what_is_enforced():
    chosen = plan()
    decision = approve_plan(chosen, "lead", now=NOW)
    other = plan(step(max_calls=9))
    with pytest.raises(ValueError, match="not plan"):
        PlanEnforcer(other, decision)
    stale = decision.model_copy(update={"rendered_sha256": "0" * 64})
    with pytest.raises(ValueError, match="not what is enforced"):
        PlanEnforcer(chosen, stale)


def test_with_registered_keys_the_approval_must_carry_the_approvers_own_signature():
    chosen = plan()
    lead = Ed25519Signer.generate("lead")
    keys = ApproverKeys({"lead": lead})
    signed = approve_plan(chosen, "lead", signer=lead, now=NOW)
    assert PlanEnforcer(chosen, signed, approver_keys=keys).digest == chosen.digest
    unsigned = approve_plan(chosen, "lead", now=NOW)
    with pytest.raises(ValueError, match='the decision by "lead" is not signed'):
        PlanEnforcer(chosen, unsigned, approver_keys=keys)
    forged = approve_plan(chosen, "lead", signer=Ed25519Signer.generate("lead"), now=NOW)
    with pytest.raises(ValueError, match="does not match this decision"):
        PlanEnforcer(chosen, forged, approver_keys=keys)
    assert plan_decision_message(chosen.digest, rendered_sha256(chosen), "lead")


def options(chosen=None, decision=None, **extra):
    fields = {
        "model_endpoint": ENDPOINT,
        "permissions": {"capabilities": ["draft.write"]},
        "declared_output_paths": ["out/a.txt", "out/b.txt", "out/c.txt", "elsewhere.txt"],
        "approval_plan": None if chosen is None else chosen.model_dump(mode="json"),
        "plan_approval": None if decision is None else decision.model_dump(mode="json"),
        **extra,
    }
    return TaskRunOptions.model_validate(
        {key: value for key, value in fields.items() if value is not None}
    )


def events_text(result):
    return json.dumps([item.model_dump(mode="json") for item in result.events])


def run(tmp_path, bodies, run_options, **runner_options):
    services = AgentRuntimeServices.open(tmp_path / "service")
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport(bodies), **runner_options)
    result = arun(runner.run(AGENT, task(), run_options))
    return result, services


def test_a_run_writes_inside_its_plan_without_a_prompt_and_is_stopped_outside_it(tmp_path):
    chosen = plan(step(max_calls=2))
    decision = approve_plan(chosen, "lead")
    bodies = [
        write("c1", "out/a.txt"),
        write("c2", "out/b.txt"),
        write("c3", "out/c.txt"),
        final_chat(),
    ]
    result, services = run(tmp_path, bodies, options(chosen, decision))
    workspace = services.run_root / "workspaces" / "t1"
    assert (workspace / "out" / "a.txt").exists() and (workspace / "out" / "b.txt").exists()
    assert not (workspace / "out" / "c.txt").exists()
    assert "TOOL_APPROVAL_REQUIRED" in events_text(result)
    kinds = [e.event_type for e in services.telemetry.iter_events("t1")]
    assert PLAN_APPROVED_EVENT in kinds and PLAN_DEVIATION_EVENT in kinds
    used = [
        e.payload
        for e in services.telemetry.iter_events("t1")
        if e.event_type == "approval.consumed"
    ]
    assert len(used) == 2 and all(item["plan_step"] == "drafts" for item in used)
    assert result.status in {
        AgentRunStatus.COMPLETED,
        AgentRunStatus.FAILED,
        AgentRunStatus.BLOCKED,
    }


def test_without_a_plan_the_same_writes_each_wait_for_an_approval(tmp_path):
    bodies = [write("c1", "out/a.txt"), final_chat()]
    result, services = run(tmp_path, bodies, options())
    assert not (services.run_root / "workspaces" / "t1" / "out" / "a.txt").exists()
    assert "TOOL_APPROVAL_REQUIRED" in events_text(result)


def test_a_policy_that_needs_a_person_is_met_by_a_plan_a_person_approved(tmp_path):
    policy = AuthorizationPolicy(policy_id="strict", version="1", default_required=DeciderClass.H)
    chosen = plan()
    decision = approve_plan(chosen, "lead")
    result, services = run(
        tmp_path,
        [write("c1", "out/a.txt"), final_chat()],
        options(chosen, decision, authorization_policy=policy.model_dump(mode="json")),
    )
    assert (services.run_root / "workspaces" / "t1" / "out" / "a.txt").exists(), result.reason
    robot = approve_plan(chosen, "bot", authority=TelemetryAuthority.MODEL_MEDIATED)
    again, other = run(
        tmp_path / "second",
        [write("c1", "out/a.txt"), final_chat()],
        options(chosen, robot, authorization_policy=policy.model_dump(mode="json")),
    )
    assert not (other.run_root / "workspaces" / "t1" / "out" / "a.txt").exists()


def test_the_options_refuse_a_plan_without_its_approval_and_the_reverse(tmp_path):
    chosen = plan()
    with pytest.raises(TaskOptionError, match="needs plan_approval"):
        run(tmp_path, [final_chat()], options(chosen))
    with pytest.raises(TaskOptionError, match="approval_plan is not"):
        run(tmp_path / "b", [final_chat()], options(None, approve_plan(chosen, "lead")))
    with pytest.raises(TaskOptionError, match="not what is enforced"):
        stale = approve_plan(chosen, "lead").model_copy(update={"rendered_sha256": "1" * 64})
        run(tmp_path / "c", [final_chat()], options(chosen, stale))


def test_the_runner_checks_the_approvers_signature_when_it_holds_their_keys(tmp_path):
    chosen = plan()
    lead = Ed25519Signer.generate("lead")
    keys = ApproverKeys({"lead": lead})
    unsigned = approve_plan(chosen, "lead")
    with pytest.raises(TaskOptionError, match="is not signed"):
        run(tmp_path, [final_chat()], options(chosen, unsigned), approver_keys=keys)
    signed = approve_plan(chosen, "lead", signer=lead)
    result, services = run(
        tmp_path / "ok",
        [write("c1", "out/a.txt"), final_chat()],
        options(chosen, signed),
        approver_keys=keys,
    )
    assert (services.run_root / "workspaces" / "t1" / "out" / "a.txt").exists(), result.reason


def test_the_decision_model_round_trips_and_names_its_source():
    decision = approve_plan(plan(), "lead")
    assert PlanDecision.model_validate_json(decision.model_dump_json()) == decision
    assert decision.source().identifier == "lead" and decision.source().signature is None
    assert ApprovalEventKind.GRANTED.value == "granted"


def test_a_star_in_a_plan_target_does_not_reach_below_its_folder():
    one = PlanStep(id="src", tool="write_draft", targets=["src/*"], max_calls=5)
    deep = PlanStep(id="src", tool="write_draft", targets=["src/**"], max_calls=5)
    for chosen, below in ((one, False), (deep, True)):
        held = enforcer(plan(chosen))._match
        assert held("write_draft", {}, ["src/a.v"], True) is not None
        assert (held("write_draft", {}, ["src/deep/x.v"], True) is not None) is below
