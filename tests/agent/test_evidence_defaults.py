import pytest

pytest.importorskip("cryptography")

from nailong_agent_sdk.agent.continuity import (  # noqa: E402
    COMPLETED_EVENT,
    DEFAULT_HEARTBEAT_SECONDS,
    HEARTBEAT_EVENT,
    INTENT_EVENT,
)
from nailong_agent_sdk.agent.evidence_profile import triage  # noqa: E402
from nailong_agent_sdk.agent.model_recording import MODEL_TURN_EVENT  # noqa: E402
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices  # noqa: E402
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskRunOptions  # noqa: E402
from nailong_agent_sdk.observability.audit_log import AuditTranscriptStore  # noqa: E402
from nailong_agent_sdk.observability.sinks import FileCheckpointSink  # noqa: E402
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore  # noqa: E402
from nailong_agent_sdk.observability.transparency import tree_head_name  # noqa: E402
from tests.agent import test_run_continuity as continuity  # noqa: E402
from tests.agent.test_task_requirements import AGENT, FACTS, options  # noqa: E402
from tests.support.agents import arun, task  # noqa: E402
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat  # noqa: E402

EVIDENCE_EVENTS = {INTENT_EVENT, COMPLETED_EVENT, HEARTBEAT_EVENT, MODEL_TURN_EVENT}


def kinds(services):
    return {e.event_type for e in services.telemetry.iter_events("t1")}


def test_the_evidence_records_are_what_a_run_does_unless_it_says_otherwise():
    defaults = TaskRunOptions()
    assert defaults.record_model_turns and defaults.write_ahead_calls
    assert defaults.heartbeat_seconds == DEFAULT_HEARTBEAT_SECONDS == 30.0
    assert defaults.sandbox_profile is None


def test_a_default_run_records_its_calls_ahead_its_beats_and_its_model_turns(tmp_path):
    _profile, services = continuity.run(tmp_path)
    assert EVIDENCE_EVENTS <= kinds(services)
    beats = [e for e in services.telemetry.iter_events("t1") if e.event_type == HEARTBEAT_EVENT]
    assert [b.payload["final"] for b in beats] == [False, True]


@pytest.mark.parametrize(
    ("opt_out", "absent"),
    [
        ({"write_ahead_calls": False}, {INTENT_EVENT, COMPLETED_EVENT}),
        ({"heartbeat_seconds": None}, {HEARTBEAT_EVENT}),
        ({"record_model_turns": False}, {MODEL_TURN_EVENT}),
    ],
    ids=["calls ahead", "heartbeat", "model turns"],
)
def test_each_record_can_be_turned_off_without_touching_the_others(tmp_path, opt_out, absent):
    _profile, services = continuity.run(tmp_path, **opt_out)
    found = kinds(services)
    assert not (absent & found) and (EVIDENCE_EVENTS - absent) <= found


def test_a_default_run_passes_the_whole_evidence_profile_with_no_incident(tmp_path):
    profile, services = continuity.run(tmp_path)
    services.audit_logs.close()
    reopened = AgentRuntimeServices.open(services.run_root, evidence=profile)
    try:
        report = profile.verify(reopened, "t1")
    finally:
        reopened.telemetry.close()
        reopened.audit_logs.close()
    assert report.ok, [item for item in report.findings if not item.ok]
    names = {item.check for item in report.findings}
    assert {"write-ahead-calls", "heartbeat", "model-record", "tree-heads:telemetry"} <= names
    result = triage(report)
    assert result.incidents == [] and result.ok


def test_the_default_local_anchor_publishes_tree_heads_and_signs_tombstones(tmp_path, monkeypatch):
    monkeypatch.setenv("NAILONG_ANCHOR_HOME", str(tmp_path / "home"))
    services = AgentRuntimeServices.open(tmp_path / "service")
    assert services.checkpointer.tree_heads and services.checkpointer.signed_tombstones
    bodies = [
        tool_chat("c1", "write_draft", {"path": "facts.json", "content": FACTS}),
        final_chat(),
    ]
    arun(
        AgentTaskRunner(services, transport=ScriptedChatTransport(bodies)).run(
            AGENT, task("t1"), options()
        )
    )
    sink = services.checkpointer.sink
    assert isinstance(sink, FileCheckpointSink)
    for store in ("telemetry", "audit"):
        assert sink.read_all(tree_head_name("t1", store))
    telemetry, audit = TelemetryStore(services.run_root), AuditTranscriptStore(services.run_root)
    report = services.checkpointer.check(services.run_root, telemetry, audit, "t1")
    assert report.ok
