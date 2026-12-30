import json
import sqlite3

import pytest

from nailong_agent_sdk.agent.evidence_profile import verify_local_run
from nailong_agent_sdk.agent.model import ScriptedModel
from nailong_agent_sdk.agent.retention import TERMINAL_EVENT_TYPE
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.starter import Agent, ModelSetup
from tests.support.agents import arun, final

KILLED = """
import os, time
from pathlib import Path
from pydantic import TypeAdapter
from nailong_agent_sdk.agent.model import ScriptedModel
from nailong_agent_sdk.foundations.contracts import AgentTurn
from nailong_agent_sdk.starter import Agent, ModelSetup, tool

root = Path(os.environ["KILLED_RUN_ROOT"])

@tool
def die() -> str:
    "Wait until a checkpoint exists, then end the process at once."
    anchors = Path(os.environ["NAILONG_ANCHOR_HOME"])
    limit = time.monotonic() + 20
    while time.monotonic() < limit and not list(anchors.rglob("agent-*.checkpoints.jsonl")):
        time.sleep(0.05)
    time.sleep(0.3)
    os._exit(7)

turn = {"type": "tool-call", "call": {"id": "c1", "name": "die", "arguments": {}}}
model = ScriptedModel([TypeAdapter(AgentTurn).validate_python(turn)])
Agent(
    model=ModelSetup(model, "scripted", "scripted-1"),
    tools=[die],
    instructions="x",
    workspace=root,
    checkpoint_interval_seconds=60,
).run_sync("go")
"""


@pytest.fixture
def killed(tmp_path, run_py):
    root = tmp_path / "run"
    outcome = run_py(KILLED, env_extra={"KILLED_RUN_ROOT": str(root)})
    assert outcome.returncode == 7, outcome.stderr
    services = AgentRuntimeServices.open(root)
    [activity] = services.telemetry.run_activity(terminal_event_types={TERMINAL_EVENT_TYPE})
    assert not activity.terminal
    yield services, activity.run_id
    services.audit_logs.close()
    services.telemetry.close()


def failed(services, run_id):
    report = verify_local_run(services, run_id)
    return {item.check: item.detail for item in report.findings if not item.ok}


def test_a_killed_run_leaves_a_checkpoint_taken_when_it_started(killed):
    services, run_id = killed
    assert services.checkpointer.sink.read_all(run_id)
    problems = failed(services, run_id)
    assert "run-heads" not in problems
    assert "has no outcome: it may have had an effect" in problems["write-ahead-calls"]


def test_cutting_a_killed_run_back_past_its_first_checkpoint_is_found(killed):
    services, run_id = killed
    database = sqlite3.connect(services.telemetry.database_path)
    [first, *_] = services.checkpointer.sink.read_all(run_id)
    database.execute(
        "DELETE FROM events WHERE sequence >= ?", (json.loads(first)["telemetry_sequence"],)
    )
    database.commit()
    database.close()
    assert "was truncated after it was checkpointed" in failed(services, run_id)["run-heads"]


def agent(tmp_path, **options):
    turns = [final({"status": "complete", "answer": "done"})]
    return Agent(
        model=ModelSetup(ScriptedModel(turns), "scripted", "scripted-1"),
        instructions="x",
        workspace=tmp_path / "run",
        **options,
    )


def test_a_run_with_an_interval_still_verifies_when_it_ends(tmp_path):
    with agent(tmp_path, checkpoint_interval_seconds=0.05) as subject:
        answer = arun(subject.run("go"))
        assert answer.ok, answer.reason
        assert failed(subject.services, answer.result.task_id) == {}


def test_an_interval_that_is_not_positive_is_refused_by_name(tmp_path):
    with pytest.raises(ValueError, match="checkpoint_interval_seconds must be above 0.*got 0"):
        agent(tmp_path, checkpoint_interval_seconds=0)
