import json

import pytest

from nailong_agent_sdk.agent.references import ApprovedInputsGate
from nailong_agent_sdk.agent.verification import VerificationDecision, VerificationGateRegistry
from nailong_agent_sdk.developer_tools.attribute_root_cause import (
    CauseBasis,
    CauseKind,
    FaultClass,
    attribute_root_cause,
)
from nailong_agent_sdk.foundations.hashing import sha256_hex
from nailong_agent_sdk.memory.context_projection import FileToolResultJournal
from nailong_agent_sdk.observability.telemetry_models import TelemetryAuthority
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore
from nailong_agent_sdk.tools.approval_audit import TelemetryApprovalSink
from nailong_agent_sdk.tools.approvals import ApprovalEvent, ApprovalEventKind
from nailong_agent_sdk.tools.artifacts import ArtifactStore
from tests.developer_tools.test_attribute_root_cause import (
    bad_result,
    failed_run,
    journal_call,
    writer,
)
from tests.support.agents import definition, final
from tests.support.developer_tool_runs import cli
from tests.support.diagnosis_runs import record

SDC = b"create_clock -period 10 [get_ports clk]\n"


def gated(tmp_path, run_id, check):
    registry = VerificationGateRegistry()
    registry.register_callable("g", check)
    return record(
        tmp_path, run_id, [final()], definition_=definition(gate="g"), verification_gates=registry
    )


def rejecting(reason="totals differ"):
    decision = VerificationDecision(False, reason, verifier_id="sum-check")
    return lambda context: decision


def undecided():
    decision = VerificationDecision.undetermined("golden reference is missing", verifier_id="ref")
    return lambda context: decision


def approval(kind, run_id="r1", call_id="c9", **fields):
    return ApprovalEvent(
        kind=kind,
        run_id=run_id,
        node_id="n1",
        capability="utility.write",
        approval_id="a1",
        tool="ghost",
        tool_call_id=call_id,
        **fields,
    )


def record_approvals(root, *events):
    telemetry = TelemetryStore(root)
    try:
        sink = TelemetryApprovalSink(telemetry)
        for event in events:
            sink.record(event)
    finally:
        telemetry.close()


def kinds(analysis):
    return [item.kind for item in analysis.candidates]


def test_a_rejecting_gate_is_a_recorded_candidate_only_when_verdicts_are_included(tmp_path):
    gated(tmp_path, "g1", rejecting())
    plain = attribute_root_cause(tmp_path, "g1")
    assert CauseKind.VERIFICATION_REJECTED not in kinds(plain)
    analysis = attribute_root_cause(tmp_path, "g1", include_verdicts=True)
    item = next(c for c in analysis.candidates if c.kind is CauseKind.VERIFICATION_REJECTED)
    assert item.subject == "g" and item.basis is CauseBasis.RECORDED and item.run_id == "g1"
    assert "rejected the output (VERIFICATION_GATE_REJECTED): totals differ" in item.summary
    assert "verdict: fail" in item.evidence


def test_a_gate_that_could_not_decide_is_named_as_such(tmp_path):
    gated(tmp_path, "g2", undecided())
    analysis = attribute_root_cause(tmp_path, "g2", include_verdicts=True)
    item = next(c for c in analysis.candidates if c.kind is CauseKind.VERIFICATION_REJECTED)
    assert "could not decide (VERIFICATION_GATE_UNDETERMINED)" in item.summary
    assert "golden reference is missing" in item.summary and "verdict: unknown" in item.evidence


def test_a_passing_gate_adds_no_candidate(tmp_path):
    registry = VerificationGateRegistry()
    registry.register_callable("ok", lambda context: True)
    record(
        tmp_path, "ok1", [final()], definition_=definition(gate="ok"), verification_gates=registry
    )
    analysis = attribute_root_cause(tmp_path, "ok1", include_verdicts=True, assume_fault=True)
    assert CauseKind.VERIFICATION_REJECTED not in kinds(analysis)


def test_a_changed_input_becomes_a_reference_candidate_ranked_above_the_rejection(tmp_path):
    (tmp_path / "top.sdc").write_bytes(SDC.replace(b"10", b"12"))
    gate = ApprovedInputsGate(
        tmp_path, {"top.sdc": sha256_hex(SDC)}, origin="design-review", version="v3"
    )
    gated(tmp_path, "g3", gate.verify)
    analysis = attribute_root_cause(tmp_path, "g3", include_verdicts=True)
    order = kinds(analysis)
    assert order.index(CauseKind.REFERENCE_DEVIATION) < order.index(CauseKind.VERIFICATION_REJECTED)
    deviation = next(c for c in analysis.candidates if c.kind is CauseKind.REFERENCE_DEVIATION)
    assert deviation.subject == "top.sdc" and deviation.fault_class is FaultClass.REFERENCE
    assert "was changed against its approved version" in deviation.summary
    rejection = next(c for c in analysis.candidates if c.kind is CauseKind.VERIFICATION_REJECTED)
    assert any("design-review v3" in line for line in rejection.evidence)
    assert analysis.primary.kind is CauseKind.REFERENCE_DEVIATION


def test_an_unreadable_input_is_not_reported_as_a_deviation(tmp_path):
    (tmp_path / "top.sdc").mkdir()
    gate = ApprovedInputsGate(tmp_path, {"top.sdc": sha256_hex(SDC)}, origin="o", version="v")
    gated(tmp_path, "g4", gate.verify)
    analysis = attribute_root_cause(tmp_path, "g4", include_verdicts=True)
    assert CauseKind.REFERENCE_DEVIATION not in kinds(analysis)
    assert CauseKind.VERIFICATION_REJECTED in kinds(analysis)


def test_a_refused_approval_is_a_candidate_with_who_refused_it(tmp_path):
    failed_run(tmp_path)
    record_approvals(
        tmp_path,
        approval(
            ApprovalEventKind.DENIED,
            reason="destructive actions need a human",
            decided_by="policy-7",
            decision_authority=TelemetryAuthority.DETERMINISTIC,
        ),
    )
    analysis = attribute_root_cause(tmp_path, "r1", include_approvals=True)
    item = next(c for c in analysis.candidates if c.kind is CauseKind.ACTION_REFUSED)
    assert item.subject == "ghost call c9" and item.basis is CauseBasis.RECORDED
    assert "denied by deterministic policy-7: destructive actions need a human" in item.summary
    assert item.authorization.outcome == "denied" and item.authorization.approval_id == "a1"


def test_approval_records_are_left_out_unless_asked_for(tmp_path):
    failed_run(tmp_path)
    record_approvals(tmp_path, approval(ApprovalEventKind.DENIED))
    analysis = attribute_root_cause(tmp_path, "r1")
    assert CauseKind.ACTION_REFUSED not in kinds(analysis)
    assert all(item.authorization is None for item in analysis.candidates)


def test_a_candidate_that_names_a_call_is_tied_to_the_approval_that_governed_it(tmp_path):
    failed_run(tmp_path)
    record_approvals(
        tmp_path,
        approval(
            ApprovalEventKind.CONSUMED,
            decided_by="alice",
            decision_authority=TelemetryAuthority.HUMAN,
            arguments_digest="d" * 64,
            single_use=True,
        ),
    )
    analysis = attribute_root_cause(tmp_path, "r1", include_approvals=True)
    assert analysis.primary.kind is CauseKind.RUN_TERMINAL
    tied = analysis.primary.authorization
    assert tied.outcome == "authorized" and tied.decided_by == "alice"
    assert tied.decision_authority == "human"
    assert tied.arguments_bound is True and tied.single_use is True


def test_an_approval_that_does_not_bind_arguments_is_reported_as_such(tmp_path):
    failed_run(tmp_path)
    record_approvals(tmp_path, approval(ApprovalEventKind.CONSUMED, decided_by="bot"))
    analysis = attribute_root_cause(tmp_path, "r1", include_approvals=True)
    assert analysis.primary.authorization.arguments_bound is False


def test_a_run_with_no_approval_events_says_none_were_found(tmp_path):
    failed_run(tmp_path)
    analysis = attribute_root_cause(tmp_path, "r1", include_approvals=True)
    assert any("No approval event was recorded" in line for line in analysis.not_examined)
    assert all(item.authorization is None for item in analysis.candidates)


def test_an_approval_of_another_call_does_not_attach(tmp_path):
    failed_run(tmp_path)
    record_approvals(tmp_path, approval(ApprovalEventKind.CONSUMED, call_id="other"))
    analysis = attribute_root_cause(tmp_path, "r1", include_approvals=True)
    assert all(item.authorization is None for item in analysis.candidates)


def written_run(root, *, stored, sent):
    store, journal = ArtifactStore(root), FileToolResultJournal(root)
    arguments = {"path": "out.txt"} if sent is None else {"path": "out.txt", "content": sent}
    journal_call(journal, "r0", "c0", "write_draft", arguments, {"ok": True})
    store.write_text("out.txt", stored, manifest=writer("r0", "c0"))
    failed_run(root)


def bad_content(content, version):
    return b"BAD" in content


def attribute_write(root, **options):
    return attribute_root_cause(
        root,
        "r1",
        workspace=root,
        artifact_checks={"out.txt": bad_content},
        related_runs=["r0"],
        **options,
    )


def test_a_defective_write_stored_as_sent_is_an_agent_decision_once_compared(tmp_path):
    written_run(tmp_path, stored="BAD total", sent="BAD total")
    analysis = attribute_write(tmp_path, verify_records=True)
    item = next(c for c in analysis.candidates if c.kind is CauseKind.DEFECTIVE_WRITE)
    assert item.fault_class is FaultClass.AGENT_DECISION


def test_a_defective_write_that_differs_from_what_was_sent_is_a_tool_result(tmp_path):
    written_run(tmp_path, stored="BAD total", sent="good total")
    analysis = attribute_write(tmp_path, verify_records=True)
    item = next(c for c in analysis.candidates if c.kind is CauseKind.DEFECTIVE_WRITE)
    assert item.fault_class is FaultClass.TOOL_RESULT
    inconsistent = next(c for c in analysis.candidates if c.kind is CauseKind.RECORD_INCONSISTENCY)
    assert inconsistent.fault_class is FaultClass.TOOL_RESULT


def test_a_write_the_record_check_did_not_compare_stays_unclassified(tmp_path):
    written_run(tmp_path, stored="BAD total", sent=None)
    analysis = attribute_write(tmp_path, verify_records=True)
    item = next(c for c in analysis.candidates if c.kind is CauseKind.DEFECTIVE_WRITE)
    assert item.fault_class is FaultClass.UNCLASSIFIED


def test_without_the_record_check_a_write_is_not_called_an_agent_decision(tmp_path):
    written_run(tmp_path, stored="BAD total", sent="BAD total")
    analysis = attribute_write(tmp_path)
    item = next(c for c in analysis.candidates if c.kind is CauseKind.DEFECTIVE_WRITE)
    assert item.fault_class is FaultClass.UNCLASSIFIED


def test_a_defective_result_is_a_tool_result_fault(tmp_path):
    failed_run(tmp_path)
    journal = FileToolResultJournal(tmp_path)
    journal_call(journal, "r1", "c5", "read_artifact", {"artifact_id": "x"}, {"content": "BAD"})
    analysis = attribute_root_cause(tmp_path, "r1", result_check=bad_result)
    item = next(c for c in analysis.candidates if c.kind is CauseKind.DEFECTIVE_RESULT)
    assert item.fault_class is FaultClass.TOOL_RESULT


def test_a_recorded_stop_has_no_fault_class_the_records_can_settle(tmp_path):
    failed_run(tmp_path)
    analysis = attribute_root_cause(tmp_path, "r1")
    assert {item.fault_class for item in analysis.candidates} == {FaultClass.UNCLASSIFIED}


def test_no_analysis_claims_a_cause_was_confirmed_by_intervention(tmp_path):
    failed_run(tmp_path)
    assert attribute_root_cause(tmp_path, "r1").causal_confirmed is False
    record(tmp_path, "good", [final()])
    assert attribute_root_cause(tmp_path, "good").causal_confirmed is False


def test_the_command_line_accepts_both_flags(tmp_path):
    gated(tmp_path, "g5", rejecting())
    done = cli("attribute-root-cause", tmp_path, "g5", "--include-verdicts", "--include-approvals")
    assert done.returncode == 1, done.stderr
    report = json.loads(done.stdout)
    assert "verification-rejected" in [item["kind"] for item in report["candidates"]]
    assert report["causal_confirmed"] is False


@pytest.mark.parametrize("flag", ["--include-verdicts", "--include-approvals"])
def test_the_flags_leave_a_completed_run_without_a_fault(tmp_path, flag):
    record(tmp_path, "good", [final()])
    done = cli("attribute-root-cause", tmp_path, "good", flag)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["ok"] is True


def used(**fields):
    return approval(
        ApprovalEventKind.USED,
        decided_by="alice",
        decision_authority=TelemetryAuthority.HUMAN,
        **fields,
    )


def test_a_destructive_call_authorized_by_an_unbound_approval_is_flagged(tmp_path):
    failed_run(tmp_path)
    record_approvals(tmp_path, used(binding="capability", side_effect="destructive"))
    analysis = attribute_root_cause(tmp_path, "r1", include_approvals=True)
    tied = analysis.primary.authorization
    assert tied.unscoped is True and tied.binding == "capability"
    assert tied.side_effect == "destructive"
    assert any("not bound to its exact arguments" in line for line in analysis.primary.evidence)


def test_a_destructive_call_authorized_by_an_argument_bound_approval_is_not_flagged(tmp_path):
    failed_run(tmp_path)
    record_approvals(
        tmp_path, used(binding="arguments", side_effect="destructive", arguments_digest="d" * 64)
    )
    analysis = attribute_root_cause(tmp_path, "r1", include_approvals=True)
    assert analysis.primary.authorization.unscoped is False
    assert not any("not bound" in line for line in analysis.primary.evidence)


def test_a_mutating_call_under_a_target_binding_is_not_flagged(tmp_path):
    failed_run(tmp_path)
    record_approvals(
        tmp_path, used(binding="target", side_effect="mutating", arguments_digest="d" * 64)
    )
    analysis = attribute_root_cause(tmp_path, "r1", include_approvals=True)
    assert analysis.primary.authorization.unscoped is False


def test_a_destructive_call_bound_only_to_its_target_is_flagged(tmp_path):
    failed_run(tmp_path)
    record_approvals(
        tmp_path, used(binding="target", side_effect="destructive", arguments_digest="d" * 64)
    )
    analysis = attribute_root_cause(tmp_path, "r1", include_approvals=True)
    assert analysis.primary.authorization.unscoped is True


def test_a_refusal_names_the_rule_it_was_made_under(tmp_path):
    failed_run(tmp_path)
    record_approvals(
        tmp_path,
        approval(
            ApprovalEventKind.DENIED,
            reason="needs a human",
            decided_by="policy-7",
            decision_authority=TelemetryAuthority.DETERMINISTIC,
            rule_id="R1",
        ),
    )
    analysis = attribute_root_cause(tmp_path, "r1", include_approvals=True)
    item = next(c for c in analysis.candidates if c.kind is CauseKind.ACTION_REFUSED)
    assert "denied by deterministic policy-7 under rule R1: needs a human" in item.summary
    assert item.authorization.rule_id == "R1"


def test_an_authorizing_approval_carries_its_rule_to_the_candidate(tmp_path):
    failed_run(tmp_path)
    record_approvals(tmp_path, used(binding="arguments", side_effect="destructive", rule_id="R2"))
    analysis = attribute_root_cause(tmp_path, "r1", include_approvals=True)
    assert analysis.primary.authorization.rule_id == "R2"


def test_an_authorizing_approval_shows_the_class_and_rule_the_policy_required(tmp_path):
    failed_run(tmp_path)
    record_approvals(
        tmp_path,
        used(
            binding="arguments",
            side_effect="destructive",
            required_class="H",
            required_rule="R1",
        ),
    )
    analysis = attribute_root_cause(tmp_path, "r1", include_approvals=True)
    tied = analysis.primary.authorization
    assert (tied.required_class, tied.required_rule) == ("H", "R1")


def test_an_approval_without_a_policy_requirement_records_none(tmp_path):
    failed_run(tmp_path)
    record_approvals(tmp_path, used(binding="arguments", side_effect="destructive"))
    tied = attribute_root_cause(tmp_path, "r1", include_approvals=True).primary.authorization
    assert tied.required_class is None and tied.required_rule is None
