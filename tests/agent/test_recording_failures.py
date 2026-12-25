import pytest
from pydantic import TypeAdapter

pytest.importorskip("cryptography")

from nailong_agent_sdk.agent import run_recording  # noqa: E402
from nailong_agent_sdk.agent.evidence_profile import triage, verify_local_run  # noqa: E402
from nailong_agent_sdk.agent.model import ScriptedModel  # noqa: E402
from nailong_agent_sdk.agent.run_recording import (  # noqa: E402
    MAX_RECORDED_ERROR_CHARS,
    RECORDING_FAILED_EVENT,
)
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices  # noqa: E402
from nailong_agent_sdk.foundations.contracts import AgentTurn  # noqa: E402
from tests.support.agents import arun, definition, final, task  # noqa: E402

TURN = TypeAdapter(AgentTurn)


@pytest.fixture
def services(tmp_path):
    opened = AgentRuntimeServices.open(tmp_path / "run")
    yield opened
    opened.audit_logs.close()
    opened.telemetry.close()


def run(services, model=None):
    model = model or ScriptedModel([TURN.validate_python(final({"status": "complete"}))])
    result = arun(services.create_agent(definition(), model).run(task("t1")))
    arun(services.checkpoint_after_run("t1"))
    return result


def failures(services):
    events = services.telemetry.iter_events("t1", event_types={RECORDING_FAILED_EVENT})
    return [item.payload for item in events]


def full_disk(*_arguments):
    raise OSError("disk full while declaring stores" + "!" * 1_000)


def test_a_completed_result_survives_a_failure_to_close_its_records(services, monkeypatch):
    monkeypatch.setattr(run_recording, "written_store_locations", full_disk)
    assert run(services).status.value == "completed"
    [failure] = failures(services)
    assert failure["part"] == "artifact-stores" and failure["error_type"] == "OSError"
    assert failure["error"].startswith("disk full")
    assert len(failure["error"]) == MAX_RECORDED_ERROR_CHARS


def test_the_missing_part_is_a_failed_check_and_not_a_silent_gap(services, monkeypatch):
    monkeypatch.setattr(run_recording, "written_store_locations", full_disk)
    run(services)
    report = verify_local_run(services, "t1")
    failed = {item.check: item.detail for item in report.findings if not item.ok}
    assert set(failed) == {"recording-complete"}
    assert "artifact-stores (OSError: disk full" in failed["recording-complete"]
    assert triage(report).incidents[0].concern.value == "completeness"


def test_a_run_that_recorded_everything_has_no_such_finding(services):
    run(services)
    report = verify_local_run(services, "t1")
    assert report.ok and "recording-complete" not in {item.check for item in report.findings}


def test_a_failure_to_close_does_not_replace_the_error_that_ended_the_run(services, monkeypatch):
    class Stop(BaseException):
        pass

    class Interrupted(ScriptedModel):
        async def next_turn(self, *_arguments, **_keywords):
            raise Stop("interrupted")

    monkeypatch.setattr(run_recording, "written_store_locations", full_disk)
    with pytest.raises(Stop, match="interrupted"):
        run(services, Interrupted([]))


def test_beats_that_could_not_be_written_are_counted_in_the_record(services, monkeypatch):
    real = run_recording.ActiveRecording._emit

    def refuse_beats(self, event_type, *arguments):
        if event_type == "run.heartbeat":
            raise OSError("no space")
        real(self, event_type, *arguments)

    monkeypatch.setattr(run_recording.ActiveRecording, "_emit", refuse_beats)
    assert run(services).status.value == "completed"
    [failure] = failures(services)
    assert failure["part"] == "heartbeat"
    assert failure["error"] == "2 of 2 beat(s) could not be recorded"


def test_a_ledger_that_refuses_every_record_still_returns_the_result(services, monkeypatch):
    def refuse(self, *_arguments):
        raise OSError("read-only file system")

    monkeypatch.setattr(run_recording, "written_store_locations", full_disk)
    agent = services.create_agent(
        definition(),
        ScriptedModel([TURN.validate_python(final({"status": "complete"}))]),
        recording=run_recording.RunRecording(record_model_turns=False),
    )
    monkeypatch.setattr(run_recording.ActiveRecording, "_emit", refuse)
    assert arun(agent.run(task("t1"))).status.value == "completed"
    assert failures(services) == []
