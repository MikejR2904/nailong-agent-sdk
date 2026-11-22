import asyncio

import pytest

from nailong_agent_sdk.observability.telemetry_models import DecisionSource, TelemetryAuthority
from nailong_agent_sdk.starter import Decision, Refusal, Toolbox, tool, writer_manifest
from nailong_agent_sdk.tools.approvals import ApprovalEventKind
from tests.support.tools import invocation

PERSON = DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="lead", rule="sign-off")
RULE = DecisionSource(
    authority=TelemetryAuthority.DETERMINISTIC, identifier="settings", rule="allow write"
)


def risky(path: str) -> str:
    return f"ran on {path}"


class Sink:
    def __init__(self, fail=False):
        self.events = []
        self.fail = fail

    def record(self, event):
        if self.fail:
            raise OSError("ledger is read-only")
        self.events.append(event)


def run(verdict, sink, arguments=None):
    box = Toolbox(
        [tool(risky, description="Do something risky.", needs_approval=True)],
        approve=None if verdict is None else (lambda request: verdict),
        approvals=sink,
    )
    arguments = arguments or {"path": "top.sdc"}
    context = invocation("risky", arguments, call_id="call-7")
    return asyncio.run(box.execute(box.definitions[0], context))


def test_a_decision_is_truthy_only_when_it_approves():
    assert Decision(True, PERSON)
    assert not Decision(False, PERSON, "no")


def test_a_grant_is_recorded_with_who_decided_and_bound_to_the_call():
    sink = Sink()
    result = run(Decision(True, PERSON), sink)
    assert result.status == "succeeded"
    [event] = sink.events
    assert event.kind is ApprovalEventKind.GRANTED
    assert (event.decided_by, event.decision_authority, event.rule_id) == (
        "lead",
        TelemetryAuthority.HUMAN,
        "sign-off",
    )
    assert (event.run_id, event.node_id, event.tool_call_id) == ("T1", "a", "call-7")
    assert event.single_use and event.binding == "arguments" and event.arguments_digest


def test_the_digest_follows_the_arguments():
    first, second = Sink(), Sink()
    run(Decision(True, RULE), first, {"path": "a.sdc"})
    run(Decision(True, RULE), second, {"path": "b.sdc"})
    assert first.events[0].arguments_digest != second.events[0].arguments_digest


def test_a_rejection_by_a_rule_is_recorded_with_the_rule_and_its_reason():
    sink = Sink()
    result = run(Decision(False, RULE, "protected file"), sink)
    assert result.status == "blocked" and "protected file" in result.error
    [event] = sink.events
    assert event.kind is ApprovalEventKind.REJECTED and event.rule_id == "allow write"


@pytest.mark.parametrize("verdict", [True, False, Refusal("no terminal")])
def test_a_bare_answer_is_recorded_as_unattributed(verdict):
    sink = Sink()
    run(verdict, sink)
    [event] = sink.events
    assert event.decided_by is None and event.decision_authority is None


def test_no_approver_records_a_denial():
    sink = Sink()
    result = run(None, sink)
    assert result.status == "blocked"
    assert [event.kind for event in sink.events] == [ApprovalEventKind.DENIED]


def test_a_grant_that_cannot_be_recorded_refuses_the_call():
    result = run(Decision(True, PERSON), Sink(fail=True))
    assert result.status == "blocked"
    assert "approval could not be recorded (OSError: ledger is read-only)" in result.error


def test_a_rejection_that_cannot_be_recorded_still_rejects():
    result = run(Decision(False, PERSON, "no"), Sink(fail=True))
    assert result.status == "blocked"


def test_the_running_call_names_the_writer_and_outside_a_call_only_the_tool_is_known():
    seen = {}

    def save(path: str) -> str:
        seen.update(writer_manifest("save"))
        return path

    box = Toolbox([tool(save, description="Save.")])
    asyncio.run(box.execute(box.definitions[0], invocation("save", {"path": "x"}, "call-9")))
    assert seen == {
        "agent_identity": "a",
        "agent_run_id": "T1",
        "tool": "save",
        "tool_call_id": "call-9",
        "iteration": 1,
    }
    assert writer_manifest("save") == {"tool": "save"}
