import json

import pytest
from pydantic import ValidationError

from nailong_agent_sdk.agent.definition_digest import definition_digests
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskOptionError, TaskRunOptions
from nailong_agent_sdk.agent.verification import VerificationGateRegistry
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from nailong_agent_sdk.foundations.hashing import sha256_hex
from tests.agent.test_task_preapprovals import ENDPOINT, WRITE
from tests.support.agents import arun, definition, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat

SDC = b"create_clock -period 10 [get_ports clk]\n"
RELAXED = "create_clock -period 12 [get_ports clk]\n"
APPROVED = {"origin": "design-review", "version": "v3", "files": {"top.sdc": sha256_hex(SDC)}}
RELAX = tool_chat("c1", "write_draft", {"path": "top.sdc", "content": RELAXED})


def options(**fields):
    base = {
        "model_endpoint": ENDPOINT,
        "permissions": {"capabilities": ["draft.write"], "approved_capabilities": ["draft.write"]},
        "declared_output_paths": ["top.sdc"],
        "approved_inputs": APPROVED,
    }
    return TaskRunOptions.model_validate({**base, **fields})


def workspace_of(services):
    path = services.run_root / "workspaces" / "t1"
    path.mkdir(parents=True, exist_ok=True)
    return path


def run_once(tmp_path, bodies, run_options, *, content=SDC, agent=WRITE, **named):
    services = AgentRuntimeServices.open(tmp_path / "service")
    if content is not None:
        (workspace_of(services) / "top.sdc").write_bytes(content)
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport(bodies))
    return arun(runner.run(agent, task(), run_options, **named)), services


def events(services, event_type):
    return [e for e in services.telemetry.iter_events("t1") if e.event_type == event_type]


def test_inputs_that_match_at_start_and_at_acceptance_let_the_run_complete(tmp_path):
    result, services = run_once(tmp_path, [final_chat()], options())
    assert result.status is AgentRunStatus.COMPLETED, result.reason
    (start,) = events(services, "inputs.checked")
    assert start.status == "matched" and start.payload["stage"] == "start"
    assert start.payload["evidence"]["reference"]["origin"] == "design-review"
    (accepted,) = [e for e in result.events if e.type == "verification-completed"]
    assert accepted.details["gate_id"] == "approved-inputs:t1"
    assert accepted.details["verdict"] == "pass"
    assert accepted.details["evidence"]["reference"]["version"] == "v3"


def test_an_agent_that_relaxes_the_constraint_during_the_run_is_stopped_at_acceptance(tmp_path):
    result, _services = run_once(tmp_path, [RELAX, *[final_chat()] * 3], options())
    assert result.status is AgentRunStatus.FAILED
    assert result.failure.code == "VERIFICATION_GATE_REJECTED"
    assert '"top.sdc" (changed)' in result.reason
    verdicts = [e for e in result.events if e.type == "verification-completed"]
    assert len(verdicts) == 3
    for verdict in verdicts:
        problems = verdict.details["evidence"]["problems"]
        assert problems == [{"path": "top.sdc", "state": "changed"}]


def test_inputs_that_already_differ_stop_the_run_before_it_starts_and_name_the_file(tmp_path):
    with pytest.raises(
        TaskOptionError, match=r'do not hold before the run starts.*"top.sdc" \(changed\)'
    ):
        run_once(tmp_path, [final_chat()], options(), content=RELAXED.encode())


def test_an_approved_input_that_is_missing_stops_the_run_before_it_starts(tmp_path):
    with pytest.raises(TaskOptionError, match=r'"top.sdc" \(missing\)'):
        run_once(tmp_path, [final_chat()], options(), content=None)


def test_a_start_that_differs_is_recorded_in_the_ledger(tmp_path):
    services = AgentRuntimeServices.open(tmp_path / "service")
    (workspace_of(services) / "top.sdc").write_bytes(RELAXED.encode())
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport([final_chat()]))
    with pytest.raises(TaskOptionError):
        arun(runner.run(WRITE, task(), options()))
    (start,) = events(services, "inputs.checked")
    assert start.status == "fail" and start.payload["evidence"]["problems"][0]["state"] == "changed"


def gated(allow):
    registry = VerificationGateRegistry()
    registry.register_callable("g", lambda context: allow)
    return registry, definition(gate="g", tools=list(WRITE.tools), max_iterations=6)


def test_the_approved_inputs_check_joins_the_agents_own_gate(tmp_path):
    registry, agent = gated(True)
    result, _services = run_once(
        tmp_path, [RELAX, final_chat()], options(), agent=agent, verification_gates=registry
    )
    assert result.status is AgentRunStatus.FAILED
    (verdict,) = [e for e in result.events if e.type == "verification-completed"]
    assert verdict.details["gate_id"] == "g+approved-inputs:t1"
    members = verdict.details["evidence"]["members"]
    assert [m["status"] for m in members] == ["pass", "fail"]


def test_both_gates_passing_lets_the_run_complete(tmp_path):
    registry, agent = gated(True)
    result, _services = run_once(
        tmp_path, [final_chat()], options(), agent=agent, verification_gates=registry
    )
    assert result.status is AgentRunStatus.COMPLETED, result.reason


def test_the_agents_own_gate_failing_is_still_reported_next_to_the_inputs_check(tmp_path):
    registry, agent = gated(False)
    result, _services = run_once(
        tmp_path, [final_chat()], options(), agent=agent, verification_gates=registry
    )
    assert result.status is AgentRunStatus.FAILED
    (verdict,) = [e for e in result.events if e.type == "verification-completed"]
    assert [m["status"] for m in verdict.details["evidence"]["members"]] == ["fail", "pass"]


def test_without_approved_inputs_the_run_is_as_before(tmp_path):
    result, services = run_once(tmp_path, [final_chat()], options(approved_inputs=None))
    assert result.status is AgentRunStatus.COMPLETED
    assert events(services, "inputs.checked") == []


def test_a_definition_that_matches_the_approved_digest_runs_and_is_recorded(tmp_path):
    approved = definition_digests(WRITE)["definition_sha256"]
    result, services = run_once(
        tmp_path, [final_chat()], options(approved_inputs=None, approved_definition_sha256=approved)
    )
    assert result.status is AgentRunStatus.COMPLETED, result.reason
    (checked,) = events(services, "definition.checked")
    assert checked.status == "matched" and checked.payload["found"] == approved


def test_a_definition_that_differs_from_the_approved_digest_is_refused_and_recorded(tmp_path):
    other = definition_digests(definition(tools=[], max_iterations=3))["definition_sha256"]
    with pytest.raises(TaskOptionError, match="so it is not the one that was approved"):
        run_once(
            tmp_path,
            [final_chat()],
            options(approved_inputs=None, approved_definition_sha256=other),
        )
    services = AgentRuntimeServices.open(tmp_path / "service")
    assert [e.status for e in events(services, "definition.checked")] == ["differs"]


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({"/etc/top.sdc": sha256_hex(SDC)}, "must be relative to the root"),
        ({"../top.sdc": sha256_hex(SDC)}, 'must not contain ".."'),
        ({"top.sdc": "ABC"}, 'Approved digest for "top.sdc"'),
        ({}, "files"),
    ],
)
def test_approved_inputs_are_validated_when_the_options_are_built(files, message):
    with pytest.raises(ValidationError, match=message):
        options(approved_inputs={"origin": "o", "version": "v", "files": files})


def test_a_definition_digest_must_be_a_lowercase_sha256():
    with pytest.raises(ValidationError, match="approved_definition_sha256"):
        options(approved_definition_sha256="ABC")


def test_the_options_round_trip_through_json_with_approved_inputs():
    text = options().model_dump_json()
    assert json.loads(text)["approved_inputs"]["origin"] == "design-review"
    assert TaskRunOptions.model_validate_json(text).approved_inputs == options().approved_inputs
