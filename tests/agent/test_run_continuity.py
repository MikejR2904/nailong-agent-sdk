import time
from datetime import UTC, datetime, timedelta

import pytest

from nailong_agent_sdk.agent.continuity import (
    COMPLETED_EVENT,
    HEARTBEAT_EVENT,
    INTENT_EVENT,
    Heartbeat,
)
from nailong_agent_sdk.agent.evidence_profile import EvidenceProfile, EvidenceSettings
from nailong_agent_sdk.agent.retention import RetentionPolicy
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner
from nailong_agent_sdk.foundations.errors import AgentSdkError
from nailong_agent_sdk.observability.cosigning import CosigningWitness, cosign_run
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from nailong_agent_sdk.observability.keyring import KeyRing
from nailong_agent_sdk.observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from nailong_agent_sdk.tools.sandbox_models import DockerSandboxOptions, EnvironmentPolicy
from nailong_agent_sdk.tools.sandbox_profile import SandboxProfile
from tests.agent.test_task_requirements import AGENT, FACTS, options
from tests.support.agents import arun, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat

WRITER = Ed25519Signer.generate("audit-agent")
LOG = Ed25519Signer.generate("log")
WITNESSES = [Ed25519Signer.generate(f"witness-{n}") for n in (1, 2, 3)]
PROFILE = SandboxProfile.docker(
    DockerSandboxOptions(image="python:3.12-slim", memory_bytes=512 * 2**20),
    EnvironmentPolicy(allowed_variable_names=["PATH"]),
)


def evidence(tmp_path, **settings):
    tmp_path.mkdir(parents=True, exist_ok=True)
    key = tmp_path / "writer.key"
    key.write_text(WRITER.private_key_hex(), encoding="utf-8")
    return EvidenceProfile(
        EvidenceSettings(
            signing_key_file=key,
            signer_id="audit-agent",
            checkpoint_directory=tmp_path / "anchors",
            require_recorder=False,
            **settings,
        )
    )


def run(tmp_path, *, profile=None, tasks=("t1",), **fields):
    tmp_path.mkdir(parents=True, exist_ok=True)
    profile = profile or evidence(tmp_path)
    services = AgentRuntimeServices.open(tmp_path / "run", evidence=profile)
    for name in tasks:
        turns = [
            tool_chat("c1", "write_draft", {"path": "facts.json", "content": FACTS}),
            final_chat(),
        ]
        runner = AgentTaskRunner(services, transport=ScriptedChatTransport(turns))
        result = arun(runner.run(AGENT, task(name), options(**fields)))
        assert result.status.value == "completed", result.reason
    return profile, services


def verified(profile, services, run_id="t1"):
    services.audit_logs.close()
    reopened = AgentRuntimeServices.open(services.run_root, evidence=profile)
    try:
        report = profile.verify(reopened, run_id)
    finally:
        reopened.telemetry.close()
        reopened.audit_logs.close()
    return {item.check: item for item in report.findings}


def emit(services, event_type, payload, run_id="t1"):
    services.telemetry.emit(
        event_type,
        TelemetryContext(run_id=run_id, node_id=run_id, task_id=run_id),
        actor=TelemetryActor(kind="test", identifier="test"),
        authority=TelemetryAuthority.SYSTEM,
        status="test",
        payload=payload,
    )


def test_a_call_is_written_down_before_it_runs_and_its_outcome_after(tmp_path):
    profile, services = run(tmp_path, write_ahead_calls=True)
    events = list(services.telemetry.iter_events("t1"))
    kinds = [item.event_type for item in events]
    assert kinds.index(INTENT_EVENT) < kinds.index(COMPLETED_EVENT)
    intent = next(item for item in events if item.event_type == INTENT_EVENT)
    assert intent.payload["tool"] == "write_draft" and intent.payload["argument_names"] == [
        "content",
        "path",
    ]
    assert "content" not in str(intent.payload["arguments_sha256"])
    finding = verified(profile, services)["write-ahead-calls"]
    assert finding.ok and "1 call(s) written ahead, 1 matched" in finding.detail


def test_a_call_with_no_outcome_and_one_with_other_arguments_are_found(tmp_path):
    profile, services = run(tmp_path, write_ahead_calls=True)
    emit(
        services,
        INTENT_EVENT,
        {"tool_call_id": "c9", "tool": "write_draft", "arguments_sha256": "0" * 64},
    )
    finding = verified(profile, services)["write-ahead-calls"]
    assert (
        not finding.ok
        and 'call "c9" (write_draft)' in finding.detail
        and "no outcome" in finding.detail
    )
    swapped = run(tmp_path / "b", write_ahead_calls=True)
    emit(
        swapped[1],
        INTENT_EVENT,
        {"tool_call_id": "c1", "tool": "write_draft", "arguments_sha256": "1" * 64},
    )
    emit(swapped[1], COMPLETED_EVENT, {"tool_call_id": "c1", "result_sha256": "2" * 64})
    other = verified(*swapped)["write-ahead-calls"]
    assert not other.ok and "arguments other than those written ahead" in other.detail


def test_a_run_without_intents_is_failed_only_when_they_are_required(tmp_path):
    profile, services = run(tmp_path, write_ahead_calls=False)
    assert "write-ahead-calls" not in verified(profile, services)
    strict = run(
        tmp_path / "s",
        profile=evidence(tmp_path / "s", require_write_ahead_calls=True),
        write_ahead_calls=False,
    )
    finding = verified(*strict)["write-ahead-calls"]
    assert not finding.ok and "none was written down before it ran" in finding.detail


def test_beats_are_recorded_while_a_run_is_alive_and_end_with_a_final_one(tmp_path):
    profile, services = run(tmp_path, heartbeat_seconds=0.05)
    beats = [e for e in services.telemetry.iter_events("t1") if e.event_type == HEARTBEAT_EVENT]
    assert [b.payload["beat"] for b in beats] == list(range(1, len(beats) + 1))
    assert beats[0].payload["final"] is False and beats[-1].payload["final"] is True
    finding = verified(profile, services)["heartbeat"]
    assert finding.ok and "beat(s)" in finding.detail


def test_a_gap_a_renumbered_beat_and_a_missing_final_beat_are_found(tmp_path):
    profile, services = run(tmp_path, heartbeat_seconds=0.05)
    for beat in (1, 2):
        emit(services, HEARTBEAT_EVENT, {"beat": beat, "interval_seconds": 0.05, "final": False})
        time.sleep(0.05)
    tight = evidence(tmp_path / "t", heartbeat_max_gap_seconds=1e-9)
    gap = verified(tight, services)["heartbeat"]
    assert not gap.ok and "no beat for" in gap.detail
    emit(services, HEARTBEAT_EVENT, {"beat": 99, "interval_seconds": 0.05, "final": False})
    broken = verified(profile, services)["heartbeat"]
    assert not broken.ok and "numbered" in broken.detail
    assert "did not end with a final beat" in broken.detail


def test_a_run_with_no_beats_fails_only_when_beats_are_required(tmp_path):
    profile, services = run(tmp_path, heartbeat_seconds=None)
    assert "heartbeat" not in verified(profile, services)
    strict = evidence(tmp_path / "s", require_heartbeat=True)
    assert not verified(strict, services)["heartbeat"].ok


def test_the_heartbeat_thread_beats_and_stops_and_rejects_a_bad_interval():
    seen = []
    with Heartbeat(lambda kind, status, payload: seen.append((status, payload["beat"])), 0.01):
        pass
    assert seen[0] == ("beat", 1) and seen[-1][0] == "final"
    with pytest.raises(ValueError, match="above 0"):
        Heartbeat(lambda *a: None, 0)


def test_the_declared_sandbox_profile_is_recorded_and_held_to_the_allowed_ones(tmp_path):
    profile, services = run(tmp_path, sandbox_profile=PROFILE)
    allowed = evidence(tmp_path / "a", allowed_sandbox_profile_sha256=[PROFILE.digest])
    assert verified(allowed, services)["sandbox-profile"].ok
    stranger = SandboxProfile.native()
    refused = evidence(tmp_path / "b", allowed_sandbox_profile_sha256=[stranger.digest])
    finding = verified(refused, services)["sandbox-profile"]
    assert not finding.ok and "is not one of the 1 allowed" in finding.detail
    assert PROFILE.digest != stranger.digest and PROFILE.docker is not None


def test_a_run_that_declared_no_profile_fails_when_one_is_required(tmp_path):
    profile, services = run(tmp_path)
    strict = evidence(tmp_path / "s", require_sandbox_profile=True)
    finding = verified(strict, services)["sandbox-profile"]
    assert not finding.ok and "declared no sandbox profile" in finding.detail


def test_the_profile_digest_changes_with_any_setting_but_not_with_secret_values():
    loose = SandboxProfile.docker(DockerSandboxOptions(image="x", network_disabled=False))
    assert loose.digest != SandboxProfile.docker(DockerSandboxOptions(image="x")).digest
    one = EnvironmentPolicy(literal_variables={"TOKEN": "a"})
    two = EnvironmentPolicy(literal_variables={"TOKEN": "b"})
    assert SandboxProfile.native(one).digest == SandboxProfile.native(two).digest


def test_a_run_root_with_a_minimum_refuses_a_shorter_prune_and_finds_a_young_tombstone(tmp_path):
    profile, services = run(tmp_path, tasks=("t1", "t2"))
    guarded = AgentRuntimeServices.open(
        tmp_path / "other", minimum_retention_seconds=3600
    ).retention()
    with pytest.raises(AgentSdkError) as caught:
        guarded.prune(RetentionPolicy(older_than_seconds=60))
    assert caught.value.code == "RETENTION_BELOW_MINIMUM" and "3600" in caught.value.message
    later = datetime.now(UTC) + timedelta(seconds=30)
    report = services.retention().prune(
        RetentionPolicy(older_than_seconds=1, keep_most_recent=1), dry_run=False, now=later
    )
    assert [item.run_id for item in report.runs] == ["t1"]
    strict = evidence(tmp_path / "m", minimum_retention_seconds=3600)
    finding = verified(strict, services, "t2")["retention-minimum"]
    assert not finding.ok and 'run "t1" was pruned' in finding.detail
    lax = evidence(tmp_path / "n", minimum_retention_seconds=0.0001)
    assert verified(lax, services, "t2")["retention-minimum"].ok


def test_a_run_cosigned_by_enough_witnesses_passes_and_a_rewrite_afterwards_does_not(tmp_path):
    profile, services = run(tmp_path)
    store = tmp_path / "cosigs"
    ring = tmp_path / "ring.json"
    KeyRing.of(*WITNESSES).write(ring)
    witnesses = [CosigningWitness(w, LOG, tmp_path / w.signer_id) for w in WITNESSES]
    results = cosign_run(services.telemetry, services.audit_logs, "t1", LOG, witnesses, store)
    assert all(o.cosignature for outcomes in results.values() for o in outcomes)
    settings = {"cosignature_directory": store, "cosigner_keyring_file": ring}
    good = evidence(tmp_path / "g", required_cosignatures=3, **settings)
    found = verified(good, services)
    assert found["witness-cosignatures-telemetry"].ok and found["witness-cosignatures-audit"].ok
    greedy = evidence(tmp_path / "h", required_cosignatures=4, **settings)
    assert not verified(greedy, services)["witness-cosignatures-telemetry"].ok
    bare = evidence(tmp_path / "i", required_cosignatures=1)
    assert (
        "cosignature_directory or cosigner_keyring_file is not"
        in verified(bare, services)["witness-cosignatures"].detail
    )


def test_the_command_line_cosigns_a_run_and_verifies_the_cosignatures(tmp_path):
    from tests.support.developer_tool_runs import cli

    profile, services = run(tmp_path)
    services.audit_logs.close()
    keys = {}
    for name in ("log", "w1", "w2"):
        signer = Ed25519Signer.generate(name)
        (tmp_path / f"{name}.key").write_text(signer.private_key_hex(), encoding="utf-8")
        keys[name] = signer
    KeyRing.of(keys["w1"], keys["w2"]).write(tmp_path / "ring.json")
    common = [
        services.run_root,
        "t1",
    ]
    done = cli(
        "cosign-run",
        *common,
        "--log-key-file",
        tmp_path / "log.key",
        "--witness",
        f"w1={tmp_path / 'w1.key'}",
        "--witness",
        f"w2={tmp_path / 'w2.key'}",
        "--witness-state",
        tmp_path / "state",
        "--store",
        tmp_path / "store",
    )
    assert done.returncode == 0, done.stderr
    checked = cli(
        "verify-cosignatures",
        *common,
        "--store",
        tmp_path / "store",
        "--keyring",
        tmp_path / "ring.json",
        "--required",
        "2",
    )
    assert checked.returncode == 0, checked.stderr
    greedy = cli(
        "verify-cosignatures",
        *common,
        "--store",
        tmp_path / "store",
        "--keyring",
        tmp_path / "ring.json",
        "--required",
        "3",
    )
    assert greedy.returncode != 0 and "cosigned by 3 witness(es)" in greedy.stderr
    bad = cli(
        "cosign-run",
        *common,
        "--log-key-file",
        tmp_path / "log.key",
        "--witness",
        "nokey",
        "--witness-state",
        tmp_path / "state",
        "--store",
        tmp_path / "store",
    )
    assert bad.returncode != 0 and "is not ID=KEYFILE" in bad.stderr
