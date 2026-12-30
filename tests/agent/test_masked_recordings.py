from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskRunOptions
from nailong_agent_sdk.developer_tools.model_record import verify_model_record
from tests.agent.test_task_preapprovals import BUILTIN, ENDPOINT
from tests.support.agents import arun, definition, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat

KEY = "sk-ant-api03-" + "a1B2c3D4" * 6


def run_that_reads(tmp_path, text):
    services = AgentRuntimeServices.open(tmp_path / "s")
    workspace = services.run_root / "workspaces" / "t1"
    workspace.mkdir(parents=True)
    (workspace / "conf.txt").write_text(text, encoding="utf-8")
    transport = ScriptedChatTransport(
        [tool_chat("c1", "read_file", {"path": "conf.txt"}), final_chat()]
    )
    options = TaskRunOptions.model_validate(
        {
            "model_endpoint": ENDPOINT,
            "permissions": {"capabilities": ["filesystem.read"]},
            "record_model_turns": True,
        }
    )
    runner = AgentTaskRunner(services, transport=transport)
    agent = definition(tools=[BUILTIN["read_file"]], max_iterations=4)
    result = arun(runner.run(agent, task(), options))
    assert result.status.value == "completed", result.reason
    services.audit_logs.close()
    services.telemetry.close()
    return services.run_root


def test_a_key_an_agent_reads_is_in_no_stored_record_and_the_record_still_verifies(tmp_path):
    root = run_that_reads(tmp_path, f"api_key = {KEY}\n")
    holding = [
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and "workspaces" not in path.parts and KEY.encode() in path.read_bytes()
    ]
    assert holding == []
    assert verify_model_record(root, "t1").problems == []
