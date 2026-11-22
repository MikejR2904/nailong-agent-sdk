from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from nailong_agent_sdk.agent.task_runner import PermissionOptions
from nailong_agent_sdk.observability.telemetry_models import DecisionSource, TelemetryAuthority
from nailong_agent_sdk.tools.approvals import (
    ApprovalEventKind,
    ApprovalRegistry,
    ApprovalStatus,
)
from nailong_agent_sdk.tools.authorization import (
    DEFAULT_APPROVAL_BINDING,
    ApprovalBinding,
    binding_digest,
)
from nailong_agent_sdk.tools.policy import CapabilityGrant, SideEffectClass
from nailong_agent_sdk.tools.registry import (
    HarnessExecutionContext,
    HarnessToolExecutor,
    HarnessToolRegistry,
    RegisteredTool,
)
from tests.support.tools import all_capabilities, build, call, run


class ListSink:
    def __init__(self):
        self.events = []

    def record(self, event):
        self.events.append(event)

    def of(self, kind):
        return [event for event in self.events if event.kind is kind]


async def erase(context, arguments):
    return {"erased": arguments.get("path")}


def destructive_registry():
    return HarnessToolRegistry.with_extensions(
        [RegisteredTool("erase", "files.erase", SideEffectClass.DESTRUCTIVE)],
        handlers={"erase": erase},
    )


def world(tmp_path, **fields):
    sink = ListSink()
    grants = [
        CapabilityGrant(
            role="worker", capabilities=[*all_capabilities(), "files.erase"], allowed_paths=["."]
        )
    ]
    executor, context = build(
        tmp_path,
        grants=grants,
        declared=("out.txt", "other.txt"),
        approve=(),
        approvals=ApprovalRegistry(sink=sink),
        registry=destructive_registry(),
    )
    context = HarnessExecutionContext(**{**context.__dict__, **fields})
    return HarnessToolExecutor(destructive_registry(), context), context, sink


def approve_pending(context, result, who="human"):
    context.approvals.submit(result.output["approval_id"], True, who)


def blocked(result):
    return result.status == "blocked" and result.failure.code == "TOOL_APPROVAL_REQUIRED"


def test_the_defaults_bind_by_how_much_harm_a_call_can_do():
    assert DEFAULT_APPROVAL_BINDING[SideEffectClass.READ_ONLY] is ApprovalBinding.CAPABILITY
    assert DEFAULT_APPROVAL_BINDING[SideEffectClass.MUTATING] is ApprovalBinding.TARGET
    assert DEFAULT_APPROVAL_BINDING[SideEffectClass.PROCESS] is ApprovalBinding.ARGUMENTS
    assert DEFAULT_APPROVAL_BINDING[SideEffectClass.DESTRUCTIVE] is ApprovalBinding.ARGUMENTS


def test_a_capability_binding_has_no_digest():
    assert binding_digest(ApprovalBinding.CAPABILITY, "write_draft", {"path": "a"}) is None


def test_a_target_digest_ignores_the_content_and_follows_the_path():
    def digest(arguments):
        return binding_digest(ApprovalBinding.TARGET, "write_draft", arguments, ("path",))

    one = digest({"path": "a", "content": "x"})
    same = digest({"path": "a", "content": "y"})
    other = digest({"path": "b", "content": "x"})
    assert one == same and one != other


def test_a_target_binding_reads_the_arguments_the_tool_declares_not_its_name():
    arguments = {"file": "a.sdc", "content": "x"}
    undeclared = binding_digest(ApprovalBinding.TARGET, "write_draft", arguments)
    assert undeclared == binding_digest(ApprovalBinding.ARGUMENTS, "write_draft", arguments)
    declared = binding_digest(ApprovalBinding.TARGET, "save_sdc", arguments, ("file",))
    changed = {"file": "a.sdc", "content": "y"}
    assert declared == binding_digest(ApprovalBinding.TARGET, "save_sdc", changed, ("file",))


def test_a_target_binding_falls_back_to_the_exact_arguments_when_no_target_is_named():
    target = binding_digest(ApprovalBinding.TARGET, "erase", {"mode": "all"})
    exact = binding_digest(ApprovalBinding.ARGUMENTS, "erase", {"mode": "all"})
    assert target == exact
    assert target != binding_digest(ApprovalBinding.ARGUMENTS, "erase", {"mode": "some"})


def test_a_target_digest_and_an_arguments_digest_never_collide():
    args = {"path": "a"}
    target = binding_digest(ApprovalBinding.TARGET, "write_draft", args, ("path",))
    assert target != binding_digest(ApprovalBinding.ARGUMENTS, "write_draft", args)


def test_a_write_approval_covers_the_same_target_with_other_content_but_not_another_file(tmp_path):
    executor, context, _sink = world(tmp_path)
    first = run(call(executor, "write_draft", path="out.txt", content="v1"))
    assert blocked(first)
    approve_pending(context, first)
    assert run(call(executor, "write_draft", path="out.txt", content="v1")).status == "succeeded"
    assert run(call(executor, "write_draft", path="out.txt", content="v2")).status == "succeeded"
    elsewhere = run(call(executor, "write_draft", path="other.txt", content="v1"))
    assert blocked(elsewhere)
    assert elsewhere.output["approval_id"] != first.output["approval_id"]


def test_a_destructive_call_needs_its_own_approval_after_a_benign_one(tmp_path):
    executor, context, _sink = world(tmp_path)
    benign = run(call(executor, "write_draft", path="out.txt", content="note"))
    approve_pending(context, benign)
    assert run(call(executor, "write_draft", path="out.txt", content="note")).status == "succeeded"
    first = run(call(executor, "erase", path="out.txt"))
    assert blocked(first)
    assert first.output["capability"] == "files.erase"


def test_a_destructive_approval_covers_only_the_exact_arguments(tmp_path):
    executor, context, _sink = world(tmp_path)
    first = run(call(executor, "erase", path="out.txt"))
    approve_pending(context, first)
    assert run(call(executor, "erase", path="out.txt")).status == "succeeded"
    assert blocked(run(call(executor, "erase", path="other.txt")))


def test_a_host_can_restore_capability_scoping_for_a_class(tmp_path):
    scoping = {**DEFAULT_APPROVAL_BINDING, SideEffectClass.MUTATING: ApprovalBinding.CAPABILITY}
    executor, context, _sink = world(tmp_path, approval_binding=scoping)
    first = run(call(executor, "write_draft", path="out.txt", content="a"))
    approve_pending(context, first)
    assert run(call(executor, "write_draft", path="other.txt", content="b")).status == "succeeded"


def test_the_older_flag_still_binds_every_class_to_the_exact_arguments(tmp_path):
    executor, context, _sink = world(tmp_path, bind_approvals_to_arguments=True)
    first = run(call(executor, "write_draft", path="out.txt", content="a"))
    approve_pending(context, first)
    assert run(call(executor, "write_draft", path="out.txt", content="a")).status == "succeeded"
    assert blocked(run(call(executor, "write_draft", path="out.txt", content="b")))


def test_a_read_only_call_needs_no_approval_under_any_binding(tmp_path):
    executor, _context, _sink = world(tmp_path)
    assert run(call(executor, "brief", message="hello")).status != "blocked"


def test_an_approval_a_host_granted_for_the_whole_capability_still_covers_it(tmp_path):
    executor, context, _sink = world(tmp_path)
    standing = context.approvals.request("run-1", "node-1", "draft.write", "pre-approved")
    context.approvals.submit(standing.approval_id, True, "host")
    context = HarnessExecutionContext(
        **{**context.__dict__, "approval_ids_by_capability": {"draft.write": standing.approval_id}}
    )
    executor = HarnessToolExecutor(destructive_registry(), context)
    assert run(call(executor, "write_draft", path="out.txt", content="a")).status == "succeeded"
    assert run(call(executor, "write_draft", path="other.txt", content="b")).status == "succeeded"


def test_every_authorized_call_is_recorded_with_its_binding_and_side_effect(tmp_path):
    executor, context, sink = world(tmp_path)
    first = run(call(executor, "write_draft", path="out.txt", content="a"))
    approve_pending(context, first)
    run(call(executor, "write_draft", path="out.txt", content="a"))
    (used,) = sink.of(ApprovalEventKind.USED)
    assert used.tool == "write_draft" and used.tool_call_id == "c1"
    assert used.binding == "target" and used.side_effect == "mutating"
    assert used.arguments_digest is not None and used.single_use is False


def test_a_destructive_use_is_recorded_as_bound_to_its_arguments(tmp_path):
    executor, context, sink = world(tmp_path)
    first = run(call(executor, "erase", path="out.txt"))
    approve_pending(context, first)
    run(call(executor, "erase", path="out.txt"))
    (used,) = sink.of(ApprovalEventKind.USED)
    assert used.binding == "arguments" and used.side_effect == "destructive"


def test_a_single_use_approval_is_still_recorded_as_consumed_not_used(tmp_path):
    executor, context, sink = world(tmp_path, single_use_capabilities=frozenset({"draft.write"}))
    first = run(call(executor, "write_draft", path="out.txt", content="a"))
    approve_pending(context, first)
    run(call(executor, "write_draft", path="out.txt", content="a"))
    assert len(sink.of(ApprovalEventKind.CONSUMED)) == 1
    assert sink.of(ApprovalEventKind.USED) == []
    assert sink.of(ApprovalEventKind.CONSUMED)[0].binding == "arguments"


def stale(context, approval_id, seconds):
    request = context.approvals.get(approval_id)
    when = (datetime.now(UTC) - timedelta(seconds=seconds)).isoformat()
    context.approvals._requests[approval_id] = request.model_copy(update={"decided_at": when})


def test_an_approval_older_than_the_limit_is_not_honored_and_a_new_one_is_requested(tmp_path):
    executor, context, sink = world(tmp_path, approval_max_age_seconds=60.0)
    first = run(call(executor, "write_draft", path="out.txt", content="a"))
    approve_pending(context, first)
    assert run(call(executor, "write_draft", path="out.txt", content="a")).status == "succeeded"
    stale(context, first.output["approval_id"], 600)
    later = run(call(executor, "write_draft", path="out.txt", content="a"))
    assert blocked(later) and later.output["approval_id"] != first.output["approval_id"]
    (expired,) = sink.of(ApprovalEventKind.EXPIRED)
    assert expired.approval_id == first.output["approval_id"] and expired.tool_call_id == "c1"
    assert "beyond the 60 second limit" in expired.reason


def test_a_fresh_approval_within_the_limit_is_honored(tmp_path):
    executor, context, sink = world(tmp_path, approval_max_age_seconds=3600.0)
    first = run(call(executor, "write_draft", path="out.txt", content="a"))
    approve_pending(context, first)
    assert run(call(executor, "write_draft", path="out.txt", content="a")).status == "succeeded"
    assert sink.of(ApprovalEventKind.EXPIRED) == []


def test_an_approval_with_no_readable_decision_time_fails_closed_under_a_limit(tmp_path):
    executor, context, sink = world(tmp_path, approval_max_age_seconds=60.0)
    first = run(call(executor, "write_draft", path="out.txt", content="a"))
    approve_pending(context, first)
    approval_id = first.output["approval_id"]
    request = context.approvals.get(approval_id)
    context.approvals._requests[approval_id] = request.model_copy(update={"decided_at": "garbage"})
    assert blocked(run(call(executor, "write_draft", path="out.txt", content="a")))
    assert "no readable decision time" in sink.of(ApprovalEventKind.EXPIRED)[0].reason


def test_without_a_limit_an_old_approval_keeps_working(tmp_path):
    executor, context, _sink = world(tmp_path)
    first = run(call(executor, "write_draft", path="out.txt", content="a"))
    approve_pending(context, first)
    stale(context, first.output["approval_id"], 10**6)
    assert run(call(executor, "write_draft", path="out.txt", content="a")).status == "succeeded"


def test_a_decision_records_when_it_was_made(tmp_path):
    _executor, context, _sink = world(tmp_path)
    request = context.approvals.request("run-1", "node-1", "draft.write", "r")
    assert request.decided_at is None
    decided = context.approvals.submit(request.approval_id, True, "ok")
    assert decided.status is ApprovalStatus.APPROVED
    assert datetime.fromisoformat(decided.decided_at).tzinfo is not None


def test_the_run_options_accept_a_binding_per_side_effect_class():
    options = PermissionOptions(
        approval_binding={"mutating": "capability"}, approval_max_age_seconds=120
    )
    assert options.approval_binding == {"mutating": "capability"}
    assert options.approval_max_age_seconds == 120


def test_the_run_options_refuse_an_unknown_side_effect_class_and_name_the_valid_ones():
    with pytest.raises(ValidationError, match=r"unknown side-effect classes \['deleting'\]"):
        PermissionOptions(approval_binding={"deleting": "arguments"})


def test_the_run_options_refuse_an_unknown_binding_level():
    with pytest.raises(ValidationError, match="approval_binding"):
        PermissionOptions(approval_binding={"mutating": "everything"})


def test_the_run_options_refuse_a_non_positive_age_limit():
    with pytest.raises(ValidationError, match="approval_max_age_seconds"):
        PermissionOptions(approval_max_age_seconds=0)


def test_a_decision_records_the_rule_it_was_made_under(tmp_path):
    _executor, context, sink = world(tmp_path)
    request = context.approvals.request("run-1", "node-1", "draft.write", "r")
    source = DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="alice", rule="R6")
    decided = context.approvals.submit(request.approval_id, True, "ok", source=source)
    assert decided.rule_id == "R6" and decided.decided_by == "alice"
    assert [event.rule_id for event in sink.of(ApprovalEventKind.GRANTED)] == ["R6"]


def test_a_use_of_an_approval_carries_the_rule_of_its_decision(tmp_path):
    executor, context, sink = world(tmp_path)
    first = run(call(executor, "write_draft", path="out.txt", content="a"))
    source = DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="alice", rule="R6")
    context.approvals.submit(first.output["approval_id"], True, "ok", source=source)
    run(call(executor, "write_draft", path="out.txt", content="a"))
    assert [event.rule_id for event in sink.of(ApprovalEventKind.USED)] == ["R6"]


def test_a_decision_without_a_rule_records_none(tmp_path):
    _executor, context, _sink = world(tmp_path)
    request = context.approvals.request("run-1", "node-1", "draft.write", "r")
    decided = context.approvals.submit(request.approval_id, True, "ok")
    assert decided.rule_id is None


def test_revoking_keeps_or_replaces_the_rule(tmp_path):
    _executor, context, _sink = world(tmp_path)
    request = context.approvals.request("run-1", "node-1", "draft.write", "r")
    source = DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="alice", rule="R6")
    context.approvals.submit(request.approval_id, True, "ok", source=source)
    kept = context.approvals.revoke(request.approval_id, "changed mind")
    assert kept.rule_id == "R6"


def test_the_decision_source_reports_the_rule_among_its_fields():
    source = DecisionSource(authority=TelemetryAuthority.DETERMINISTIC, identifier="v", rule="R2")
    assert source.fields() == {
        "decision_authority": "deterministic",
        "decided_by": "v",
        "decision_rule": "R2",
    }


@pytest.mark.parametrize("bad", ["", "x" * 129])
def test_a_rule_must_be_a_short_non_blank_text(bad):
    with pytest.raises(ValidationError):
        DecisionSource(authority=TelemetryAuthority.HUMAN, rule=bad)
