import json

from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner
from nailong_agent_sdk.developer_tools import ValueBasis, attribute_root_cause, decision_origin
from nailong_agent_sdk.developer_tools.cli import main
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from tests.agent import test_task_decisions as decisions
from tests.support.agents import arun, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat

GOOD, BAD = "period_20", "period_02"
NOTES = [f"note{number}.txt" for number in range(1, 5)]


def write(call_id, path, content, reasoning=None):
    body = json.loads(
        json.dumps(tool_chat(call_id, "write_draft", {"path": path, "content": content}))
    )
    if reasoning is not None:
        body["choices"][0]["message"]["reasoning_content"] = reasoning
    return body


def recorded(tmp_path, reasons, content=f"create_clock {BAD}"):
    """One note per turn and then the bad write, each turn with its own reasoning (or none)."""
    *earlier, last = reasons
    bodies = [
        write(f"n{number}", NOTES[number - 1], "a note", text)
        for number, text in enumerate(earlier, 1)
    ]
    bodies += [write("bad", "out.txt", content, last), final_chat()]
    options = decisions.options(
        decision_requirement=None,
        builtin_tools=["write_draft"],
        declared_output_paths=["out.txt", *NOTES],
    )
    services = AgentRuntimeServices.open(tmp_path / "service")
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport(bodies))
    result = arun(runner.run(decisions.AGENT, task(), options))
    assert result.status is AgentRunStatus.COMPLETED, result.reason
    return services


def value(origin, wanted):
    return next(item for item in origin.values if item.value == wanted)


def analysed(services):
    return attribute_root_cause(
        services.run_root,
        "t1",
        workspace=services.run_root / "workspaces" / "t1",
        artifact_checks={"out.txt": lambda data, version: BAD.encode() in data},
        assume_fault=True,
    )


def test_a_value_settled_before_the_write_is_found_at_the_turn_that_settled_it(tmp_path):
    services = recorded(
        tmp_path,
        ["Look around.", f"Converting {GOOD} gives {BAD}.", "Carry on.", "Write the file."],
    )
    origin = decision_origin(services.run_root, "t1", "bad")
    assert (origin.call_turn, origin.turn, origin.settled) == (4, 2, True)
    assert value(origin, BAD).basis is ValueBasis.STATED_EARLIER
    assert BAD in origin.reasoning.excerpt and origin.reasoning.turn == 2


def test_the_root_cause_names_the_turn_of_the_bad_write_and_the_earlier_turn(tmp_path):
    services = recorded(tmp_path, ["Look.", f"I will use {BAD}.", "Write the file."])
    primary = analysed(services).primary
    assert primary.writer.tool_call_id == "bad"
    assert (primary.decision.relation, primary.decision.iteration) == ("issued-the-call", 3)
    assert primary.decision.reasoning.turn == 3
    assert primary.decision_origin.turn == 2 and BAD in primary.decision_origin.reasoning.excerpt


def test_reasoning_that_says_something_else_is_not_taken_for_the_reason(tmp_path):
    services = recorded(tmp_path, [f"The spec gives {GOOD}.", f"I write {GOOD} as planned."])
    origin = decision_origin(services.run_root, "t1", "bad")
    assert value(origin, BAD).basis is ValueBasis.NOT_IN_REASONING
    assert "no recorded reasoning up to the call mentions" in origin.summary


def test_a_turn_without_reasoning_leaves_the_origin_unsettled(tmp_path):
    services = recorded(tmp_path, ["Look.", None, "Write the file."])
    origin = decision_origin(services.run_root, "t1", "bad")
    assert not origin.settled and origin.turns_without_reasoning == [2]
    assert value(origin, BAD).basis is ValueBasis.UNKNOWN
    assert "[2]" in origin.summary


def test_a_call_whose_values_were_all_shown_points_at_the_choice(tmp_path):
    services = recorded(tmp_path, ["Look.", "Write the file."], content="see note1.txt")
    origin = decision_origin(services.run_root, "t1", "bad")
    note = value(origin, "note1.txt")
    assert note.basis in {ValueBasis.GIVEN, ValueBasis.STATED_EARLIER} and note.turn < 2


def test_a_call_no_recorded_turn_issued_has_no_origin(tmp_path, capsys):
    services = recorded(tmp_path, ["Write the file."])
    assert decision_origin(services.run_root, "t1", "ghost") is None
    assert decision_origin(tmp_path / "nowhere", "t1", "bad") is None
    assert main(["decision-origin", str(services.run_root), "t1", "bad"]) == 0
    assert json.loads(capsys.readouterr().out)["call_turn"] == 1
    assert main(["decision-origin", str(services.run_root), "t1", "ghost"]) != 0
