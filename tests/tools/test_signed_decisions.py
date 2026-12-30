import asyncio

import pytest

from nailong_agent_sdk.observability.signers import HmacSha256Signer
from nailong_agent_sdk.observability.telemetry_models import DecisionSource, TelemetryAuthority
from nailong_agent_sdk.starter import Decision, Toolbox, tool
from nailong_agent_sdk.tools.approvals import ApprovalEventKind, ApprovalRegistry, ApprovalStatus
from nailong_agent_sdk.tools.decision_signatures import (
    ApproverKeys,
    call_decision_message,
    request_decision_message,
    signed_source,
)
from tests.support.tools import invocation

LEAD = HmacSha256Signer("l" * 32, signer_id="lead")
MALLORY = HmacSha256Signer("m" * 32, signer_id="lead")
KEYS = ApproverKeys({"lead": LEAD})


def pending(registry):
    return registry.request("r1", "n1", "files.erase", "erase out.txt", arguments_digest="d" * 64)


def test_a_person_must_sign_the_exact_request_they_approve():
    registry = ApprovalRegistry(approver_keys=KEYS)
    request = pending(registry)
    source = signed_source(request_decision_message(request, True, "lead"), LEAD)
    approved = registry.submit(request.approval_id, True, "ok", source=source)
    assert approved.status is ApprovalStatus.APPROVED
    assert approved.decision_signature == source.signature


@pytest.mark.parametrize(
    ("source", "fragment"),
    [
        (DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="lead"), "is not signed"),
        (
            DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="eve"),
            "no key is registered",
        ),
        (DecisionSource(authority=TelemetryAuthority.HUMAN), "names no decider"),
    ],
)
def test_an_unsigned_or_unknown_person_cannot_approve(source, fragment):
    registry = ApprovalRegistry(approver_keys=KEYS)
    request = pending(registry)
    with pytest.raises(ValueError, match=fragment):
        registry.submit(request.approval_id, True, "ok", source=source)
    assert registry.get(request.approval_id).status is ApprovalStatus.PENDING


def test_a_signature_for_another_request_or_another_key_does_not_match():
    registry = ApprovalRegistry(approver_keys=KEYS)
    first, second = pending(registry), registry.request("r1", "n1", "files.erase", "other")
    reused = signed_source(request_decision_message(first, True, "lead"), LEAD)
    with pytest.raises(ValueError, match="does not match this decision"):
        registry.submit(second.approval_id, True, "ok", source=reused)
    forged = signed_source(request_decision_message(first, True, "lead"), MALLORY)
    with pytest.raises(ValueError, match="does not match this decision"):
        registry.submit(first.approval_id, True, "ok", source=forged)


def test_rules_and_rejections_need_no_signature():
    registry = ApprovalRegistry(approver_keys=KEYS)
    rule = DecisionSource(authority=TelemetryAuthority.DETERMINISTIC, identifier="settings")
    assert registry.submit(pending(registry).approval_id, True, source=rule).status is (
        ApprovalStatus.APPROVED
    )
    person = DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="lead")
    assert registry.submit(pending(registry).approval_id, False, source=person).status is (
        ApprovalStatus.REJECTED
    )


def save(path: str) -> str:
    return path


class Sink:
    def __init__(self):
        self.events = []

    def record(self, event):
        self.events.append(event)


def toolbox_call(answer, sink):
    box = Toolbox(
        [tool(save, description="Save.", needs_approval=True)],
        approve=lambda request: answer,
        approvals=sink,
        approver_keys=KEYS,
    )
    context = invocation("save", {"path": "a.sdc"}, "call-3")
    return asyncio.run(box.execute(box.definitions[0], context))


def test_the_toolbox_accepts_a_signed_answer_and_records_the_signature():
    sink = Sink()
    message = call_decision_message("save", {"path": "a.sdc"}, "call-3", True, "lead", run_id="T1")
    source = signed_source(message, LEAD)
    assert toolbox_call(Decision(True, source), sink).status == "succeeded"
    assert sink.events[0].kind is ApprovalEventKind.GRANTED
    assert sink.events[0].decision_signature == source.signature


def test_the_toolbox_refuses_an_unsigned_person_and_records_why():
    sink = Sink()
    unsigned = DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="lead")
    result = toolbox_call(Decision(True, unsigned), sink)
    assert result.status == "blocked" and 'the decision by "lead" is not signed' in result.error
    assert sink.events[0].kind is ApprovalEventKind.DENIED
