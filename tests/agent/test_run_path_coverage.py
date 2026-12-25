import shutil
from collections import Counter

import pytest
from pydantic import TypeAdapter

pytest.importorskip("cryptography")

from nailong_agent_sdk.agent.evidence_profile import EvidenceProfile, EvidenceSettings  # noqa: E402
from nailong_agent_sdk.agent.graph_agent_executor import GraphAgentExecutor  # noqa: E402
from nailong_agent_sdk.agent.model import ScriptedModel  # noqa: E402
from nailong_agent_sdk.agent.run_recording import RunRecording  # noqa: E402
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices  # noqa: E402
from nailong_agent_sdk.developer_tools.model_record import verify_model_record  # noqa: E402
from nailong_agent_sdk.foundations.contracts import AgentTurn  # noqa: E402
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer  # noqa: E402
from nailong_agent_sdk.starter import Agent, ModelSetup, tool  # noqa: E402
from nailong_agent_sdk.state.graph import StateGraph  # noqa: E402
from nailong_agent_sdk.tools.artifacts import ArtifactStore  # noqa: E402
from tests.support.agents import FnExecutor, arun, call, definition, final, ok, task  # noqa: E402
from tests.support.agents import tool as tool_definition  # noqa: E402
from tests.support.elastic_agents import binding  # noqa: E402
from tests.support.plans import n  # noqa: E402

TURN = TypeAdapter(AgentTurn)
WRITE = tool_definition("write_thing")


def script():
    return [
        {"type": "tool-call", "call": call("c1", "write_thing")},
        final({"status": "complete", "answer": "done"}),
    ]


def scripted():
    return ScriptedModel([TURN.validate_python(turn) for turn in script()])


def profile(tmp_path):
    key = tmp_path / "writer.key"
    key.write_text(Ed25519Signer.generate("audit-agent").private_key_hex(), encoding="utf-8")
    return EvidenceProfile(
        EvidenceSettings(
            signing_key_file=key,
            signer_id="audit-agent",
            checkpoint_directory=tmp_path / "anchors",
            require_recorder=False,
        )
    )


def writer(root, project):
    def handler(tool_value, context):
        ArtifactStore(root, files_root=project).write_text("main.v", "module main; endmodule")
        return ok({"wrote": True})

    return FnExecutor(handler)


def through_create_agent(services, executor):
    agent = services.create_agent(
        definition(tools=[WRITE]),
        scripted(),
        tool_executor=executor,
        require_tool_authorization=False,
    )

    async def go():
        result = await agent.run(task("t1"))
        await services.checkpoint_after_run("t1")
        return result

    assert arun(go()).status.value == "completed"
    return "t1"


def through_graph_executor(services, executor):
    base = binding("root", script(), tool=False)
    from dataclasses import replace

    bound = replace(
        base,
        definition=definition(tools=[WRITE]),
        tool_executor_factory=lambda node, context: executor,
        require_tool_authorization=False,
    )
    graph = StateGraph([n("root")])
    runner = GraphAgentExecutor(services, {"root": bound})
    arun(graph.execute(runner.executors(), run_id="run-9"))
    return "task-root"


def through_starter(services, executor):
    root, project = executor.roots

    @tool
    def write_thing() -> str:
        """Write the thing."""
        ArtifactStore(root, files_root=project).write_text("main.v", "module main; endmodule")
        return "written"

    agent = Agent(
        model=ModelSetup(scripted(), "scripted", "scripted-1"),
        tools=[write_thing],
        services=services,
        instructions="Do the task.",
    )
    answer = arun(agent.run("write it"))
    assert answer.status == "completed", answer.reason
    return answer.result.task_id


PATHS = {
    "create_agent": through_create_agent,
    "graph-executor": through_graph_executor,
    "starter": through_starter,
}


def build(tmp_path, path):
    evidence = profile(tmp_path)
    services = AgentRuntimeServices.open(tmp_path / "run", evidence=evidence)
    project = tmp_path / "project"
    project.mkdir()
    executor = writer(services.run_root, project)
    executor.roots = (services.run_root, project)
    run_id = PATHS[path](services, executor)
    return evidence, services, project, run_id


def kinds(services, run_id):
    return Counter(item.event_type for item in services.telemetry.iter_events(run_id))


def findings(evidence, services, run_id):
    services.audit_logs.close()
    reopened = AgentRuntimeServices.open(services.run_root, evidence=evidence)
    try:
        report = evidence.verify(reopened, run_id)
    finally:
        reopened.telemetry.close()
        reopened.audit_logs.close()
    return {item.check: item for item in report.findings}


@pytest.mark.parametrize("path", sorted(PATHS))
def test_every_run_path_records_turns_intents_beats_and_its_artifact_stores(tmp_path, path):
    evidence, services, _project, run_id = build(tmp_path, path)
    found = kinds(services, run_id)
    assert found["model.turn-recorded"] == 2, found
    assert found["tool.call-intended"] == 1 and found["tool.call-completed"] == 1, found
    assert found["run.heartbeat"] >= 2, found
    assert found["artifacts.stores-declared"] == 1, found
    assert verify_model_record(services.run_root, run_id).ok
    checks = findings(evidence, services, run_id)
    for name in ("model-record", "write-ahead-calls", "heartbeat", "deliverables"):
        assert name in checks and checks[name].ok, (name, checks.get(name))
    assert all(item.ok for item in checks.values()), [c for c in checks.values() if not c.ok]


@pytest.mark.parametrize("path", sorted(PATHS))
def test_every_run_path_catches_a_file_edited_after_the_run(tmp_path, path):
    evidence, services, project, run_id = build(tmp_path, path)
    (project / "main.v").write_text("module tampered; endmodule", encoding="utf-8")
    checks = findings(evidence, services, run_id)
    assert not checks["deliverables"].ok
    assert '"main.v" on disk hashes to' in checks["deliverables"].detail


def test_a_store_the_run_declared_and_that_is_gone_fails_instead_of_reading_as_unused(tmp_path):
    evidence, services, _project, run_id = build(tmp_path, "starter")
    shutil.rmtree(services.run_root / ".agent-artifacts")
    checks = findings(evidence, services, run_id)
    assert not checks["artifact-history"].ok
    assert "was declared by the run and is gone" in checks["artifact-history"].detail


def test_a_store_log_cut_back_after_the_run_is_found_from_the_declared_head(tmp_path):
    evidence, services, _project, run_id = build(tmp_path, "starter")
    log = services.run_root / ".agent-artifacts" / "history" / "writes.jsonl"
    log.write_text("", encoding="utf-8")
    checks = findings(evidence, services, run_id)
    assert not checks["artifact-history"].ok
    assert "no longer holds the 1 write(s) declared" in checks["artifact-history"].detail


def test_recording_can_be_switched_off_for_a_run(tmp_path):
    services = AgentRuntimeServices.open(tmp_path / "run")
    agent = services.create_agent(
        definition(tools=[WRITE]),
        scripted(),
        tool_executor=writer(services.run_root, tmp_path),
        recording=None,
        require_tool_authorization=False,
    )
    assert arun(agent.run(task("t1"))).status.value == "completed"
    found = kinds(services, "t1")
    assert not found["model.turn-recorded"] and not found["run.heartbeat"]
    assert not found["tool.call-intended"] and not found["artifacts.stores-declared"]


def test_a_task_run_twice_under_one_id_is_not_reported_as_a_broken_record(tmp_path):
    services = AgentRuntimeServices.open(tmp_path / "run")
    for _ in range(2):
        agent = services.create_agent(
            definition(tools=[WRITE]),
            scripted(),
            tool_executor=writer(services.run_root, tmp_path),
            recording=RunRecording(heartbeat_seconds=30),
            require_tool_authorization=False,
        )
        assert arun(agent.run(task("t1"))).status.value == "completed"
    report = verify_model_record(services.run_root, "t1")
    assert report.ok and report.turns == 4, report.problems
