import pytest

from nailong_agent_sdk.agent.base_agent import AgentWatchdogPolicy
from nailong_agent_sdk.agent.verification import (
    AllOfVerificationGate,
    CallableVerificationGate,
    VerificationContext,
    VerificationDecision,
    VerificationGateRegistry,
    VerificationStatus,
)
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from nailong_agent_sdk.observability.telemetry_models import TelemetryAuthority
from tests.support.agents import agent, arun, definition, final, task


def run_gate(registry, gate_id):
    subject, _ = agent(
        [final()],
        definition_=definition(gate=gate_id),
        verification_gates=registry,
        watchdog_policy=AgentWatchdogPolicy(verification_corrections=0),
    )
    return arun(subject.run(task("status-run")))


def completed(result):
    (event,) = [e for e in result.events if e.type == "verification-completed"]
    return event.details


def passing():
    return VerificationDecision(True, verifier_id="p")


def failing():
    return VerificationDecision(False, "totals differ", verifier_id="f")


def undecided():
    return VerificationDecision.undetermined("reference missing", verifier_id="u")


def combined(*members, **options):
    context = VerificationContext(output={}, definition=None, task=None)
    gate = AllOfVerificationGate(
        [CallableVerificationGate(lambda _context, member=member: member()) for member in members],
        **options,
    )
    return arun(gate.verify(context))


def test_the_status_follows_the_decision():
    assert VerificationDecision(True).status is VerificationStatus.PASS
    assert VerificationDecision(False).status is VerificationStatus.FAIL
    assert VerificationDecision.undetermined("no reference").status is VerificationStatus.UNKNOWN


def test_an_undetermined_decision_keeps_its_reason_and_is_not_accepted():
    decision = VerificationDecision.undetermined(
        "reference file is absent",
        verifier_id="held-out",
        authority=TelemetryAuthority.DETERMINISTIC,
        evidence={"reference": "golden.v"},
    )
    assert decision.passed is False and decision.unknown is True
    assert decision.reason == "reference file is absent"
    assert decision.verifier_id == "held-out" and decision.evidence == {"reference": "golden.v"}


def test_a_decision_cannot_be_passed_and_unknown_together():
    with pytest.raises(ValueError, match="cannot be both passed and unknown"):
        VerificationDecision(True, unknown=True)


def test_a_failure_the_check_established_is_recorded_as_a_failure():
    registry = VerificationGateRegistry()
    registry.register_callable("sum", lambda context: VerificationDecision(False, "off by one"))
    result = run_gate(registry, "sum")
    details = completed(result)
    assert details["passed"] is False and details["verdict"] == "fail"
    assert result.failure.code == "VERIFICATION_GATE_REJECTED"


def test_a_check_that_could_not_decide_has_its_own_failure_code_and_verdict():
    registry = VerificationGateRegistry()
    registry.register_callable(
        "ref", lambda context: VerificationDecision.undetermined("golden reference is missing")
    )
    result = run_gate(registry, "ref")
    details = completed(result)
    assert result.status is AgentRunStatus.FAILED
    assert result.failure.code == "VERIFICATION_GATE_UNDETERMINED"
    assert result.reason == "golden reference is missing"
    assert details["passed"] is False and details["verdict"] == "unknown"
    assert details["failure_code"] == "VERIFICATION_GATE_UNDETERMINED"


def test_an_undetermined_check_without_a_reason_text_still_says_it_could_not_decide():
    registry = VerificationGateRegistry()
    registry.register_callable("blank", lambda context: VerificationDecision(False, unknown=True))
    result = run_gate(registry, "blank")
    assert result.failure.code == "VERIFICATION_GATE_UNDETERMINED"
    assert result.reason == "Verification gate could not decide whether the output is acceptable."


def test_an_accepted_output_records_a_pass_verdict():
    registry = VerificationGateRegistry()
    registry.register_callable("ok", lambda context: True)
    assert completed(run_gate(registry, "ok"))["verdict"] == "pass"


@pytest.mark.parametrize(
    ("members", "expected"),
    [
        ((passing, passing), VerificationStatus.PASS),
        ((passing, undecided), VerificationStatus.UNKNOWN),
        ((undecided, failing), VerificationStatus.FAIL),
        ((failing, undecided), VerificationStatus.FAIL),
        ((undecided, undecided), VerificationStatus.UNKNOWN),
    ],
)
def test_a_composite_is_a_failure_when_any_member_fails_and_unknown_when_only_some_are_undecided(
    members, expected
):
    decision = combined(*members, stop_at_first_failure=False)
    assert decision.status is expected
    assert decision.passed is (expected is VerificationStatus.PASS)


def test_a_composite_reports_the_violation_and_not_the_undecided_member_when_both_exist():
    decision = combined(undecided, failing, stop_at_first_failure=False)
    assert decision.reason == "f: totals differ"


def test_a_composite_that_is_only_undecided_names_each_undecided_member():
    decision = combined(undecided, undecided, stop_at_first_failure=False)
    assert decision.reason == "u: reference missing; u: reference missing"


def test_a_composite_keeps_going_past_an_undecided_member_and_stops_at_a_failure():
    decision = combined(undecided, failing, passing)
    rows = decision.evidence["members"]
    assert [row["status"] for row in rows] == ["unknown", "fail"]
    assert decision.evidence["evaluated"] == 2 and decision.evidence["total"] == 3


def test_each_member_row_keeps_its_passed_flag_next_to_its_status():
    decision = combined(passing, undecided, stop_at_first_failure=False)
    rows = decision.evidence["members"]
    assert [(row["passed"], row["status"]) for row in rows] == [(True, "pass"), (False, "unknown")]
