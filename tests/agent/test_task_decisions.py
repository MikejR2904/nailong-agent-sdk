import json

import pytest
from pydantic import ValidationError

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskRunOptions
from nailong_agent_sdk.agent.verification import VerificationStatus
from nailong_agent_sdk.developer_tools.decision_trace import DecisionProblemKind, verify_decisions
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from tests.agent.test_task_preapprovals import BUILTIN, ENDPOINT
from tests.support.agents import arun, definition, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat

AGENT = definition(tools=[BUILTIN["write_draft"]], max_iterations=8)
DECLARE = tool_chat(
    "d1",
    "declare_decision",
    {
        "id": "w1",
        "goal": "save the draft",
        "conclusion": {"subject": "draft", "value": "ready"},
        "action": {"tool": "write_draft", "arguments": {"path": "out.txt"}},
    },
)
WRITE = tool_chat("c1", "write_draft", {"path": "out.txt", "content": "drafted"})


def options(**fields):
    base = {
        "model_endpoint": ENDPOINT,
        "permissions": {
            "capabilities": ["draft.write", "decisions.declare"],
            "approved_capabilities": ["draft.write"],
        },
        "builtin_tools": ["declare_decision"],
        "declared_output_paths": ["out.txt"],
        "decision_requirement": "mutating",
    }
    return TaskRunOptions.model_validate({**base, **fields})


def run_once(tmp_path, bodies, run_options=None):
    services = AgentRuntimeServices.open(tmp_path / "service")
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport(bodies))
    result = arun(runner.run(AGENT, task(), run_options or options()))
    return result, services


def test_a_declared_write_runs_and_the_checker_finds_it_paired(tmp_path):
    result, services = run_once(tmp_path, [DECLARE, WRITE, final_chat()])
    assert result.status is AgentRunStatus.COMPLETED, result.reason
    report = verify_decisions(services.run_root, "t1")
    assert report.required_from == "mutating" and report.required_from_source == "ledger"
    assert report.declared == 1 and report.calls_examined == 1 and report.undeclared == 0
    assert [item.kind for item in report.problems] == [DecisionProblemKind.NO_BASIS]
    assert report.verdict is VerificationStatus.UNKNOWN


def test_a_write_without_a_declaration_is_returned_to_the_model_and_nothing_is_written(tmp_path):
    result, services = run_once(tmp_path, [WRITE, final_chat()])
    workspace = services.run_root / "workspaces" / "t1"
    assert not (workspace / "out.txt").exists()
    assert "DECISION_NOT_DECLARED" in json.dumps([e.model_dump(mode="json") for e in result.events])


def test_after_a_refusal_the_agent_can_declare_and_repeat_the_call(tmp_path):
    result, services = run_once(tmp_path, [WRITE, DECLARE, WRITE, final_chat()])
    assert result.status is AgentRunStatus.COMPLETED, result.reason
    assert (services.run_root / "workspaces" / "t1" / "out.txt").read_text() == "drafted"
    report = verify_decisions(services.run_root, "t1")
    assert report.undeclared == 0 and report.declared == 1


def test_the_requirement_is_recorded_in_the_ledger(tmp_path):
    _result, services = run_once(tmp_path, [DECLARE, WRITE, final_chat()])
    (event,) = [
        e for e in services.telemetry.iter_events("t1") if e.event_type == "decisions.required"
    ]
    assert event.payload == {"required_from": "mutating"}


def test_without_a_requirement_the_ledger_has_no_such_event_and_writes_are_unchecked(tmp_path):
    run_options = options(decision_requirement=None)
    result, services = run_once(tmp_path, [WRITE, final_chat()], run_options)
    assert result.status is AgentRunStatus.COMPLETED
    assert [
        e for e in services.telemetry.iter_events("t1") if e.event_type == "decisions.required"
    ] == []


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"builtin_tools": []}, 'builtin_tools must list "declare_decision"'),
        (
            {"permissions": {"capabilities": ["draft.write"]}},
            'permissions.capabilities must grant "decisions.declare"',
        ),
    ],
)
def test_a_requirement_needs_the_tool_and_the_capability(fields, message):
    with pytest.raises(ValidationError, match=message):
        options(**fields)


def test_a_requirement_needs_permissions_at_all():
    with pytest.raises(ValidationError, match="decision_requirement"):
        TaskRunOptions.model_validate(
            {"model_endpoint": ENDPOINT, "decision_requirement": "mutating"}
        )
