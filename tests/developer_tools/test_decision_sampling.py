import json

import pytest
from pydantic import TypeAdapter

from nailong_agent_sdk.agent.model import ModelTurnResponse
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskRunOptions
from nailong_agent_sdk.developer_tools import sample_decision
from nailong_agent_sdk.foundations.contracts import AgentTurn
from tests.agent.test_task_preapprovals import BUILTIN, ENDPOINT
from tests.support.agents import arun, definition, task, tool_call
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat
from tests.support.developer_tool_runs import cli

TURN = TypeAdapter(AgentTurn)
AGENT = definition(tools=[BUILTIN["write_draft"]], max_iterations=6)


def recorded(tmp_path):
    services = AgentRuntimeServices.open(tmp_path / "service")
    options = TaskRunOptions.model_validate(
        {
            "model_endpoint": ENDPOINT,
            "permissions": {
                "capabilities": ["draft.write"],
                "approved_capabilities": ["draft.write"],
            },
            "declared_output_paths": ["out.txt"],
            "record_model_turns": True,
        }
    )
    body = tool_chat("c1", "write_draft", {"path": "out.txt", "content": "Dear customer,"})
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport([body, final_chat()]))
    arun(runner.run(AGENT, task(), options))
    return services


class Cycling:
    def __init__(self, contents, path="out.txt"):
        self.contents, self.path, self.count = contents, path, 0

    async def next_turn(self, context):
        value = self.contents[self.count % len(self.contents)]
        self.count += 1
        return TURN.validate_python(
            tool_call("x", "write_draft", {"path": self.path, "content": value})
        )


def test_an_argument_that_changes_between_samples_is_a_choice_the_context_did_not_fix(tmp_path):
    services = recorded(tmp_path)
    model = Cycling(["Dear customer,", "Hello,", "Hi there,", "Dear customer,"])
    found = arun(sample_decision(services.run_root, "t1", 1, model, samples=8))
    assert found.samples == 8 and found.failed == 0 and found.recorded_action == ["write_draft"]
    assert found.action_agreement == 1.0
    (spread,) = found.spreads
    assert spread.path == "write_draft#0/content" and spread.distinct == 3
    assert spread.values['"Dear customer,"'] == 4 and spread.agrees_with_recorded == 0.5
    assert spread.recorded == '"Dear customer,"' and spread.variability == 0.5
    assert found.arguments_seen == 2 and found.variance == 0.25
    assert "most is write_draft#0/content with 3 values" in found.summary


def test_samples_that_all_agree_report_no_spread(tmp_path):
    services = recorded(tmp_path)
    found = arun(
        sample_decision(services.run_root, "t1", 1, Cycling(["Dear customer,"]), samples=4)
    )
    assert found.spreads == [] and found.variance == 0.0
    assert "agreed on all 2 argument(s)" in found.summary


def test_a_sample_that_calls_another_tool_or_answers_instead_is_counted_as_a_different_action(
    tmp_path,
):
    services = recorded(tmp_path)

    class Final:
        async def next_turn(self, context):
            return TURN.validate_python({"type": "final", "output": {"status": "complete"}})

    found = arun(sample_decision(services.run_root, "t1", 1, Final(), samples=3))
    assert found.action_agreement == 0.0 and found.samples == 3
    assert found.spreads == [] and found.variance == 0.0


def test_a_response_wrapper_is_accepted_and_a_failing_model_is_counted_with_its_error(tmp_path):
    services = recorded(tmp_path)

    class Wrapped:
        def __init__(self):
            self.count = 0

        async def next_turn(self, context):
            self.count += 1
            if self.count == 2:
                raise RuntimeError("provider timed out")
            turn = TURN.validate_python(
                tool_call("x", "write_draft", {"path": "out.txt", "content": "Hi"})
            )
            return ModelTurnResponse(turn=turn)

    found = arun(sample_decision(services.run_root, "t1", 1, Wrapped(), samples=3))
    assert found.samples == 2 and found.failed == 1
    assert found.errors == ["RuntimeError: provider timed out"]


def test_an_unknown_turn_and_a_silly_sample_count_are_refused_by_name(tmp_path):
    services = recorded(tmp_path)
    with pytest.raises(ValueError, match="has no recorded turn 9; it recorded \\[1, 2\\]"):
        arun(sample_decision(services.run_root, "t1", 9, Cycling(["x"])))
    with pytest.raises(ValueError, match="samples must be between 1 and 100"):
        arun(sample_decision(services.run_root, "t1", 1, Cycling(["x"]), samples=0))


def make_cycler():
    return Cycling(["A", "B"])


def test_the_command_line_loads_a_model_and_prints_the_spread(tmp_path):
    services = recorded(tmp_path)
    done = cli(
        "sample-decision",
        services.run_root,
        "t1",
        "--turn",
        "1",
        "--model",
        "tests.developer_tools.test_decision_sampling:make_cycler",
        "-k",
        "4",
    )
    assert done.returncode == 0, done.stderr
    body = json.loads(done.stdout)
    assert body["samples"] == 4 and body["spreads"][0]["path"] == "write_draft#0/content"
    bad = cli("sample-decision", services.run_root, "t1", "--turn", "1", "--model", "nocolon")
    assert bad.returncode != 0 and "must be MODULE:ATTRIBUTE" in bad.stderr
