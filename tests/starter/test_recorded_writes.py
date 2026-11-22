import asyncio

from nailong_agent_sdk import ScriptedModel
from nailong_agent_sdk.developer_tools.trace_artifacts import trace_artifact
from nailong_agent_sdk.observability.telemetry_models import DecisionSource, TelemetryAuthority
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore
from nailong_agent_sdk.starter import Agent, Decision, ModelSetup, dev_tools
from nailong_agent_sdk.starter.tools import FunctionTool
from nailong_agent_sdk.tools.artifacts import ArtifactStore

PERSON = DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="lead")


def call(call_id, name, **arguments):
    return {"type": "tool-call", "call": {"id": call_id, "name": name, "arguments": arguments}}


def final():
    return {"type": "final", "output": {"status": "complete", "answer": "done"}}


def agent(project, workspace, turns, approve=None):
    return Agent(
        model=ModelSetup(ScriptedModel(turns), "scripted", "scripted-1"),
        instructions="x",
        tools=dev_tools(project, allow_commands=False, record_writes=workspace),
        approve=approve or (lambda request: Decision(True, PERSON)),
        workspace=workspace,
    )


def test_a_starter_write_is_a_version_with_its_writer_and_no_store_in_the_project(tmp_path):
    project, workspace = tmp_path / "project", tmp_path / "ws"
    project.mkdir()
    turns = [
        call("w1", "write_file", path="a.txt", content="one\n"),
        call("e1", "edit_file", path="a.txt", old_text="one", new_text="two"),
        final(),
    ]
    with agent(project, workspace, turns) as running:
        assert running.run_sync("Write it.").ok
    history = ArtifactStore(workspace, read_only=True).history("a.txt")
    assert [item.manifest["tool_call_id"] for item in history] == ["w1", "e1"]
    assert [item.manifest["tool"] for item in history] == ["write_file", "edit_file"]
    assert (project / "a.txt").read_text(encoding="utf-8") == "two\n"
    assert not (project / ".agent-artifacts").exists()


def test_a_file_read_and_then_written_traces_back_to_the_write_it_read(tmp_path):
    project, workspace = tmp_path / "project", tmp_path / "ws"
    project.mkdir()
    turns = [
        call("w1", "write_file", path="facts.txt", content="East 120\n"),
        call("r1", "read_file", path="facts.txt"),
        call("w2", "write_file", path="summary.txt", content="TOP=East\n"),
        final(),
    ]
    with agent(project, workspace, turns) as running:
        assert running.run_sync("Summarize.").ok
    trace = trace_artifact(workspace, workspace, "summary.txt")
    assert trace.problems == []
    producers = [
        read.producer.tool_call_id
        for level in trace.levels
        for read in level.inputs
        if read.producer is not None
    ]
    assert producers == ["w1"]


def test_the_typed_approval_reaches_the_telemetry_ledger(tmp_path):
    project, workspace = tmp_path / "project", tmp_path / "ws"
    project.mkdir()
    turns = [call("w1", "write_file", path="a.txt", content="x"), final()]
    with agent(project, workspace, turns) as running:
        answer = running.run_sync("Write it.")
    assert answer.ok
    telemetry = TelemetryStore(workspace, read_only=True)
    try:
        granted = telemetry.list_events(answer.result.task_id, event_types={"approval.granted"})
    finally:
        telemetry.close()
    [event] = granted
    assert event.payload["decided_by"] == "lead" and event.payload["tool_call_id"] == "w1"


def test_without_record_writes_nothing_is_recorded(tmp_path):
    tools = dev_tools(tmp_path, allow_commands=False)
    write = next(item for item in tools if isinstance(item, FunctionTool))
    assert asyncio.run(write.run({"path": "a.txt", "content": "x"})).status == "succeeded"
    assert not (tmp_path / ".agent-artifacts").exists()
