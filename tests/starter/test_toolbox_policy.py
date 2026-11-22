import asyncio

from nailong_agent_sdk.observability.signers import HmacSha256Signer
from nailong_agent_sdk.observability.telemetry_models import DecisionSource, TelemetryAuthority
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore
from nailong_agent_sdk.starter import Decision, Toolbox, tool
from nailong_agent_sdk.tools.approval_audit import (
    TelemetryApprovalSink,
    verify_approval_signatures,
)
from nailong_agent_sdk.tools.approvals import ApprovalEventKind
from nailong_agent_sdk.tools.authorization_policy import (
    AuthorizationPolicy,
    DeciderClass,
    EffectivePolicy,
    PolicyRule,
)
from nailong_agent_sdk.tools.policy import SideEffectClass
from tests.support.tools import invocation

PERSON = DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="lead")
RULE = DecisionSource(
    authority=TelemetryAuthority.DETERMINISTIC, identifier="settings", rule="allow edits"
)
KEY = "k" * 32


def policy(*rules, default=DeciderClass.D):
    return EffectivePolicy.of(
        AuthorizationPolicy(policy_id="p", version="1", rules=list(rules), default_required=default)
    )


PROTECTED = policy(
    PolicyRule(id="constraints", required=DeciderClass.H, when={"path": "constraints/*"})
)


def save(path: str, content: str) -> str:
    return path


def remote(query: str) -> str:
    return query


class Sink:
    def __init__(self):
        self.events = []

    def record(self, event):
        self.events.append(event)


def toolbox(answer, effective, sink, needs_approval=True):
    return Toolbox(
        [
            tool(
                save,
                description="Save a file.",
                needs_approval=needs_approval,
                side_effect=SideEffectClass.MUTATING,
                target_arguments=("path",),
            ),
            tool(remote, description="Call a remote tool.", needs_approval=needs_approval),
        ],
        approve=None if answer is None else (lambda request: answer),
        approvals=sink,
        authorization_policy=effective,
    )


def call(box, name, **arguments):
    definition = next(item for item in box.definitions if item.name == name)
    return asyncio.run(box.execute(definition, invocation(name, arguments, "c1")))


def test_a_protected_path_needs_a_person_and_a_rule_is_not_enough():
    sink = Sink()
    refused = call(
        toolbox(Decision(True, RULE), PROTECTED, sink),
        "save",
        path="constraints/top.sdc",
        content="",
    )
    assert refused.status == "blocked"
    assert 'Rule "constraints" of policy "p" needs a H decision; settings decided as D.' in (
        refused.error
    )
    [event] = sink.events
    assert event.kind is ApprovalEventKind.DENIED
    assert (event.required_class, event.required_rule) == ("H", "constraints")


def test_a_person_satisfies_it_and_the_grant_records_the_requirement():
    sink = Sink()
    box = toolbox(Decision(True, PERSON), PROTECTED, sink)
    assert call(box, "save", path="constraints/top.sdc", content="").status == "succeeded"
    [event] = sink.events
    assert event.kind is ApprovalEventKind.GRANTED and event.required_class == "H"


def test_an_unattributed_yes_satisfies_no_requirement():
    sink = Sink()
    refused = call(toolbox(True, PROTECTED, sink), "save", path="constraints/top.sdc", content="")
    assert refused.status == "blocked" and "did not say who decided" in refused.error


def test_a_call_the_policy_leaves_to_a_check_runs_without_asking_and_is_recorded():
    sink = Sink()
    box = toolbox(None, PROTECTED, sink, needs_approval=False)
    assert call(box, "save", path="work/a.txt", content="").status == "succeeded"
    [event] = sink.events
    assert event.kind is ApprovalEventKind.GRANTED
    assert (event.decided_by, event.required_class) == ("tool registration", "D")


def test_a_call_that_needs_more_than_a_check_is_asked_even_if_the_tool_needs_no_approval():
    sink = Sink()
    box = toolbox(None, PROTECTED, sink, needs_approval=False)
    refused = call(box, "save", path="constraints/top.sdc", content="")
    assert refused.status == "blocked" and "has no approve= callback" in refused.error


def test_a_tool_with_unknown_paths_and_side_effect_cannot_slip_past_the_rules():
    strict = policy(
        PolicyRule(id="constraints", required=DeciderClass.H, when={"path": "constraints/*"}),
        PolicyRule(id="processes", required=DeciderClass.M, when={"side_effect": "process"}),
    )
    sink = Sink()
    refused = call(toolbox(Decision(True, RULE), strict, sink), "remote", query="x")
    assert refused.status == "blocked" and 'Rule "constraints"' in refused.error


def test_signed_approvals_verify_and_an_edited_or_unsigned_one_does_not(tmp_path):
    signer = HmacSha256Signer(KEY, signer_id="local-anchor")
    telemetry = TelemetryStore(tmp_path)
    try:
        signed = TelemetryApprovalSink(telemetry, signer=signer)
        call(toolbox(Decision(True, PERSON), PROTECTED, signed), "save", path="a.txt", content="")
        unsigned = TelemetryApprovalSink(telemetry)
        call(toolbox(Decision(True, PERSON), PROTECTED, unsigned), "save", path="b.txt", content="")
        checks = verify_approval_signatures(telemetry, "T1", signer)
        assert [check.ok for check in checks] == [True, False]
        assert checks[1].detail == "The event is not signed."
        other = HmacSha256Signer("o" * 32, signer_id="other")
        assert "not by" in verify_approval_signatures(telemetry, "T1", other)[0].detail
    finally:
        telemetry.close()


def test_a_field_changed_after_signing_breaks_the_signature():
    from nailong_agent_sdk.tools.approval_audit import _check, sign_approval_event

    sink = Sink()
    call(toolbox(Decision(True, PERSON), PROTECTED, sink), "save", path="a.txt", content="")
    signer = HmacSha256Signer(KEY, signer_id="local-anchor")
    event = sign_approval_event(sink.events[0], signer)
    forged = event.model_copy(update={"decided_by": "someone else"}).model_dump(mode="json")
    result = _check(1, forged, signer)
    assert not result.ok and "changed after it was signed" in result.detail
    assert _check(1, event.model_dump(mode="json"), signer).ok
