import pytest

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskRunOptions
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from nailong_agent_sdk.observability.telemetry_models import DecisionSource, TelemetryAuthority
from nailong_agent_sdk.tools.approvals import ApprovalEventKind
from nailong_agent_sdk.tools.authorization_policy import (
    AuthorizationPolicy,
    DeciderClass,
    EffectivePolicy,
    PolicyRule,
)
from nailong_agent_sdk.tools.core import core_tool_definitions
from tests.agent.test_task_preapprovals import CALL, ENDPOINT, HUMAN, WRITE
from tests.support.agents import arun, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat
from tests.support.tools import call, run
from tests.tools.test_tiered_binding import blocked, world

D, M, H = DeciderClass.D, DeciderClass.M, DeciderClass.H
HUMAN_SOURCE = DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="alice", rule="R1")
MODEL_SOURCE = DecisionSource(authority=TelemetryAuthority.MODEL_MEDIATED, identifier="judge-1")
CHECK_SOURCE = DecisionSource(authority=TelemetryAuthority.DETERMINISTIC, identifier="validator")
assert core_tool_definitions()


def policy(*rules, default=H, policy_id="ops"):
    return AuthorizationPolicy(
        policy_id=policy_id, version="1", rules=list(rules), default_required=default
    )


def rule(identifier, required, **when):
    return PolicyRule(id=identifier, required=required, when=when)


DECLARED = ("work/a.txt", "constraints/top.sdc", "notes/a.txt")
CONSTRAINTS_NEED_A_PERSON = policy(
    rule("R1", H, path="constraints/*"), rule("R2", D, path="work/*"), default=M
)


def scoped_world(tmp_path, *policies, **fields):
    return world(
        tmp_path,
        authorization_policy=EffectivePolicy.of(*policies),
        declared_output_paths=DECLARED,
        **fields,
    )


def test_a_new_request_records_the_class_and_rule_that_the_policy_requires(tmp_path):
    executor, context, _sink = scoped_world(tmp_path, CONSTRAINTS_NEED_A_PERSON)
    result = run(call(executor, "write_draft", path="constraints/top.sdc", content="a"))
    assert blocked(result)
    request = context.approvals.get(result.output["approval_id"])
    assert (request.required_class, request.required_rule) == ("H", "R1")


def test_the_reason_names_nothing_when_no_approval_exists_yet_but_the_request_does(tmp_path):
    executor, context, _sink = scoped_world(tmp_path, CONSTRAINTS_NEED_A_PERSON)
    result = run(call(executor, "write_draft", path="work/a.txt", content="a"))
    request = context.approvals.get(result.output["approval_id"])
    assert (request.required_class, request.required_rule) == ("D", "R2")


def test_a_model_cannot_approve_what_the_policy_gives_to_a_person(tmp_path):
    executor, context, _sink = scoped_world(tmp_path, CONSTRAINTS_NEED_A_PERSON)
    result = run(call(executor, "write_draft", path="constraints/top.sdc", content="a"))
    with pytest.raises(ValueError) as excinfo:
        context.approvals.submit(
            result.output["approval_id"], True, "looks fine", source=MODEL_SOURCE
        )
    message = str(excinfo.value)
    assert 'needs a H decision under rule "R1"; judge-1 decides as M' in message


def test_a_decision_that_names_no_authority_cannot_approve_a_request_with_a_requirement(tmp_path):
    executor, context, _sink = scoped_world(tmp_path, CONSTRAINTS_NEED_A_PERSON)
    result = run(call(executor, "write_draft", path="constraints/top.sdc", content="a"))
    with pytest.raises(ValueError, match="the decision names no authority class"):
        context.approvals.submit(result.output["approval_id"], True, "ok")


def test_anyone_may_reject_a_request_whatever_it_requires(tmp_path):
    executor, context, _sink = scoped_world(tmp_path, CONSTRAINTS_NEED_A_PERSON)
    result = run(call(executor, "write_draft", path="constraints/top.sdc", content="a"))
    rejected = context.approvals.submit(
        result.output["approval_id"], False, "no", source=CHECK_SOURCE
    )
    assert rejected.status.value == "rejected"


def test_a_person_can_approve_and_the_call_then_runs_with_the_requirement_on_its_record(tmp_path):
    executor, context, sink = scoped_world(tmp_path, CONSTRAINTS_NEED_A_PERSON)
    first = run(call(executor, "write_draft", path="constraints/top.sdc", content="a"))
    context.approvals.submit(first.output["approval_id"], True, "reviewed", source=HUMAN_SOURCE)
    done = run(call(executor, "write_draft", path="constraints/top.sdc", content="a"))
    assert done.status == "succeeded"
    (used,) = sink.of(ApprovalEventKind.USED)
    assert (used.required_class, used.required_rule, used.rule_id) == ("H", "R1", "R1")


def test_a_deterministic_check_can_approve_what_the_policy_leaves_to_one(tmp_path):
    executor, context, _sink = scoped_world(tmp_path, CONSTRAINTS_NEED_A_PERSON)
    first = run(call(executor, "write_draft", path="work/a.txt", content="a"))
    context.approvals.submit(first.output["approval_id"], True, "valid", source=CHECK_SOURCE)
    assert run(call(executor, "write_draft", path="work/a.txt", content="a")).status == "succeeded"


def test_a_higher_class_than_required_is_fine(tmp_path):
    executor, context, _sink = scoped_world(tmp_path, CONSTRAINTS_NEED_A_PERSON)
    first = run(call(executor, "write_draft", path="work/a.txt", content="a"))
    context.approvals.submit(first.output["approval_id"], True, "reviewed", source=HUMAN_SOURCE)
    assert run(call(executor, "write_draft", path="work/a.txt", content="a")).status == "succeeded"


def test_a_call_no_rule_matches_needs_the_policys_default_class(tmp_path):
    executor, context, _sink = scoped_world(tmp_path, CONSTRAINTS_NEED_A_PERSON)
    first = run(call(executor, "write_draft", path="notes/a.txt", content="a"))
    request = context.approvals.get(first.output["approval_id"])
    assert (request.required_class, request.required_rule) == ("M", "default")


def test_an_approval_granted_earlier_by_a_lower_class_is_not_honored_at_use(tmp_path):
    executor, context, _sink = scoped_world(tmp_path, CONSTRAINTS_NEED_A_PERSON)
    standing = context.approvals.request("run-1", "node-1", "draft.write", "pre-approved")
    context.approvals.submit(standing.approval_id, True, "host", source=CHECK_SOURCE)
    other = type(context)(
        **{**context.__dict__, "approval_ids_by_capability": {"draft.write": standing.approval_id}}
    )
    pinned = type(executor)(executor._registry, other)
    result = run(call(pinned, "write_draft", path="constraints/top.sdc", content="a"))
    assert blocked(result) and "needs a H decision; validator decided as D" in result.error
    assert result.output["approval_id"] != standing.approval_id


def test_a_pinned_approval_that_falls_short_gives_way_to_a_later_sufficient_one(tmp_path):
    executor, context, _sink = scoped_world(tmp_path, CONSTRAINTS_NEED_A_PERSON)
    standing = context.approvals.request("run-1", "node-1", "draft.write", "pre-approved")
    context.approvals.submit(standing.approval_id, True, "host", source=CHECK_SOURCE)
    other = type(context)(
        **{**context.__dict__, "approval_ids_by_capability": {"draft.write": standing.approval_id}}
    )
    pinned = type(executor)(executor._registry, other)
    first = run(call(pinned, "write_draft", path="constraints/top.sdc", content="a"))
    context.approvals.submit(first.output["approval_id"], True, "reviewed", source=HUMAN_SOURCE)
    assert (
        run(call(pinned, "write_draft", path="constraints/top.sdc", content="a")).status
        == "succeeded"
    )


def test_a_read_only_call_is_not_subject_to_the_policy(tmp_path):
    executor, _context, _sink = scoped_world(tmp_path, policy(default=H))
    assert run(call(executor, "brief", message="hello")).status != "blocked"


def test_without_a_policy_nothing_changes(tmp_path):
    executor, context, _sink = world(tmp_path)
    first = run(call(executor, "write_draft", path="constraints/top.sdc", content="a"))
    request = context.approvals.get(first.output["approval_id"])
    assert request.required_class is None and request.required_rule is None
    context.approvals.submit(first.output["approval_id"], True, "ok", source=MODEL_SOURCE)


def test_two_policies_combine_so_the_stricter_one_decides(tmp_path):
    config = policy(rule("C1", H, tool="write_draft"), policy_id="config")
    per_run = policy(rule("U1", D, tool="write_draft"), policy_id="run")
    executor, context, _sink = scoped_world(tmp_path, config, per_run)
    first = run(call(executor, "write_draft", path="work/a.txt", content="a"))
    request = context.approvals.get(first.output["approval_id"])
    assert (request.required_class, request.required_rule) == ("H", "C1")


def options(**fields):
    return TaskRunOptions.model_validate(
        {
            "model_endpoint": ENDPOINT,
            "permissions": {
                "capabilities": ["draft.write"],
                "approved_capabilities": ["draft.write"],
            },
            "declared_output_paths": ["out.txt"],
            **fields,
        }
    )


def run_task(tmp_path, run_options, **runner_options):
    services = AgentRuntimeServices.open(tmp_path / "service")
    transport = ScriptedChatTransport([CALL, final_chat()])
    runner = AgentTaskRunner(services, transport=transport, **runner_options)
    return arun(runner.run(WRITE, task(), run_options)), services


def applied(services):
    return [
        e
        for e in services.telemetry.iter_events("t1")
        if e.event_type == "authorization.policy-applied"
    ]


def test_a_run_policy_stops_a_pre_approval_from_the_run_options_from_covering_a_consequential_write(
    tmp_path,
):
    needs_person = policy(rule("R1", H, tool="write_draft"))
    result, _services = run_task(
        tmp_path, options(authorization_policy=needs_person.model_dump(mode="json"))
    )
    assert result.status is not AgentRunStatus.COMPLETED


def test_a_caller_who_pre_approves_as_a_person_satisfies_the_run_policy(tmp_path):
    needs_person = policy(rule("R1", H, tool="write_draft"))
    services = AgentRuntimeServices.open(tmp_path / "service")
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport([CALL, final_chat()]))
    result = arun(
        runner.run(
            WRITE,
            task(),
            options(authorization_policy=needs_person.model_dump(mode="json")),
            approved_by=HUMAN,
        )
    )
    assert result.status is AgentRunStatus.COMPLETED, result.reason


def test_the_service_policy_applies_to_every_run_and_a_run_policy_cannot_lower_it(tmp_path):
    service = policy(rule("S1", H, tool="write_draft"), policy_id="service")
    lenient = policy(default=D, policy_id="run")
    result, _services = run_task(
        tmp_path,
        options(authorization_policy=lenient.model_dump(mode="json")),
        authorization_policy=service,
    )
    assert result.status is not AgentRunStatus.COMPLETED


def test_the_policies_in_force_are_recorded_in_the_ledger_with_their_digests(tmp_path):
    service = policy(rule("S1", D, tool="write_draft"), policy_id="service", default=D)
    per_run = policy(default=D, policy_id="run")
    _result, services = run_task(
        tmp_path,
        options(authorization_policy=per_run.model_dump(mode="json")),
        authorization_policy=service,
    )
    (event,) = applied(services)
    sources = {item["source"]: item for item in event.payload["policies"]}
    assert (
        sources["service"]["policy_id"] == "service"
        and sources["service"]["sha256"] == service.digest
    )
    assert sources["run"]["rules"] == 0 and sources["run"]["default_required"] == "D"


def test_a_run_without_any_policy_records_none(tmp_path):
    _result, services = run_task(tmp_path, options())
    assert applied(services) == []
