from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner
from nailong_agent_sdk.developer_tools.trace_artifacts import shown_by_turn, trace_artifact
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from tests.agent.test_model_recording import options
from tests.agent.test_task_preapprovals import BUILTIN
from tests.support.agents import arun, definition, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat

READER = definition(tools=[BUILTIN["write_draft"], BUILTIN["read_file"]], max_iterations=6)
TURNS = [
    tool_chat("w1", "write_draft", {"path": "facts.txt", "content": "East 120\n"}),
    tool_chat("r1", "read_file", {"path": "facts.txt"}),
    tool_chat("w2", "write_draft", {"path": "summary.txt", "content": "TOP=East\n"}),
    final_chat(),
]


def traced(tmp_path, record):
    services = AgentRuntimeServices.open(tmp_path / "service")
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport(TURNS))
    run_options = options(
        record_model_turns=record,
        declared_output_paths=["facts.txt", "summary.txt"],
        permissions={
            "capabilities": ["draft.write", "filesystem.read"],
            "approved_capabilities": ["draft.write"],
        },
    )
    result = arun(runner.run(READER, task(), run_options))
    assert result.status is AgentRunStatus.COMPLETED, result.reason
    workspace = services.run_root / "workspaces" / "t1"
    return trace_artifact(services.run_root, workspace, "summary.txt"), services


def test_a_recorded_run_says_which_inputs_the_writing_turn_was_shown(tmp_path):
    trace, services = traced(tmp_path, record=True)
    level = trace.levels[0]
    read = next(item for item in level.inputs if item.tool_call_id == "r1")
    assert read.shown is True and read.causal is False
    turns = shown_by_turn(services.run_root, "t1")
    assert turns is not None and "r1" in turns[level.writer.iteration]


def test_without_recorded_turns_shown_is_unknown(tmp_path):
    trace, services = traced(tmp_path, record=False)
    assert all(item.shown is None for level in trace.levels for item in level.inputs)
    assert shown_by_turn(services.run_root, "t1") is None
