import pytest

pytest.importorskip("cryptography")

from nailong_agent_sdk.agent.evidence_profile import verify_local_run
from nailong_agent_sdk.agent.run_checkpointer import run_origin
from nailong_agent_sdk.foundations.errors import AgentSdkError
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from nailong_agent_sdk.observability.recorder import RecorderClient, RecorderCore
from tests.support.agents import arun
from tests.support.recorder_cases import (
    APPEND,
    READ,
    attested_profile,
    real_entry,
    run_with_profile,
    serve,
    stop,
)


@pytest.fixture
def recorder(tmp_path, monkeypatch):
    monkeypatch.setenv("NAILONG_ANCHOR_HOME", str(tmp_path / "anchors"))
    key = Ed25519Signer.generate("recorder")
    core = RecorderCore(tmp_path / "recorder", key)
    server = serve(core)
    yield key, core, server
    stop(server)


def send(server, root, run_id, **named):
    _, entries = real_entry(root, run_id)
    client = RecorderClient("127.0.0.1", server.port, append_token=APPEND)
    for entry in entries:
        client.append(
            run_id,
            "audit",
            entry.sequence,
            entry.integrity_hash,
            entry.previous_hash,
            entry.model_dump_json(),
            **named,
        )
    client.close()


def test_runs_are_listed_by_origin_and_with_what_is_held(recorder, tmp_path):
    _, core, server = recorder
    send(server, tmp_path / "a", "r1", origin="one")
    send(server, tmp_path / "b", "r2", origin="two")
    send(server, tmp_path / "c", "r3")
    reader = RecorderClient("127.0.0.1", server.port, append_token=None, read_token=READ)
    assert [item.run_id for item in reader.runs()] == ["r1", "r2", "r3"]
    (only,) = reader.runs("one")
    assert (only.run_id, only.origin, only.audit, only.telemetry) == ("r1", "one", 2, 0)
    reader.close()


def test_listing_runs_needs_the_read_token(recorder):
    _, _, server = recorder
    client = RecorderClient("127.0.0.1", server.port, append_token=None, read_token=APPEND)
    with pytest.raises(AgentSdkError):
        client.runs()
    client.close()


def test_runs_are_listed_page_by_page_and_survive_a_restart(recorder, tmp_path):
    key, core, server = recorder
    for name in ("r1", "r2", "r3"):
        send(server, tmp_path / name, name, origin="one")
    again = RecorderCore(tmp_path / "recorder", key)
    first, after = again.runs(origin="one", limit=2)
    rest, end = again.runs(origin="one", after=after, limit=2)
    assert [item.run_id for item in first + rest] == ["r1", "r2", "r3"] and end is None


def test_a_record_without_an_origin_is_stored_as_it_was_before_origins(recorder, tmp_path):
    _, _, server = recorder
    send(server, tmp_path / "a", "r1")
    files = [path for path in (tmp_path / "recorder" / "records").rglob("*") if path.is_file()]
    assert files and all(b'"origin"' not in path.read_bytes() for path in files)


def test_local_checkpoints_are_kept_beside_a_recorder_when_asked(recorder, tmp_path, monkeypatch):
    key, core, _ = recorder
    server = serve(core, scoped_append=True)
    evidence = attested_profile(
        tmp_path, monkeypatch, key, server.port, keep_local_checkpoints=True
    )
    services = run_with_profile(tmp_path, evidence, finish=False)
    assert services.checkpointer is not None
    arun(services.checkpoint_after_run("run-a"))
    report = verify_local_run(services, "run-a", evidence)
    checks = {item.check for item in report.findings}
    assert report.ok, [item for item in report.findings if not item.ok]
    assert "recorder" in checks and report.assurance.level == "witnessed"
    assert evidence.runs_held_outside(services.run_root) == {"run-a": ["recorder"]}
    assert evidence.runs_held_outside(tmp_path / "elsewhere") == {}
    assert evidence.parts.reader.runs()[0].origin == run_origin(services.run_root)
    stop(server)
