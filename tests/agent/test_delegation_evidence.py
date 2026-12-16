from nailong_agent_sdk.agent.evidence_profile import EvidenceProfile, EvidenceSettings
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner
from nailong_agent_sdk.observability.keyring import KeyRing
from nailong_agent_sdk.observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from nailong_agent_sdk.tools.delegation_receipts import DELEGATION_ACCEPTED_EVENT
from tests.support.agents import arun, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat
from tests.tools.test_delegation_receipts import (
    AGENT,
    AGENT_KEY,
    NOW,
    RING,
    ROOT_KEY,
    agent_chain,
    options,
    root,
    scope,
    write,
)


def governed(tmp_path, *, ring=RING, configured=True, chain=None, bodies=None, **extra):
    tmp_path.mkdir(parents=True, exist_ok=True)
    key = tmp_path / "writer.key"
    key.write_text(AGENT_KEY.private_key_hex(), encoding="utf-8")
    keyring = tmp_path / "delegation-ring.json"
    ring.write(keyring)
    evidence = EvidenceProfile(
        EvidenceSettings(
            signing_key_file=key,
            signer_id="audit-agent",
            checkpoint_directory=tmp_path / "anchors",
            require_recorder=False,
            delegation_keyring_file=keyring if configured else None,
        )
    )
    services = AgentRuntimeServices.open(tmp_path / "run", evidence=evidence)
    runner = AgentTaskRunner(
        services,
        transport=ScriptedChatTransport(bodies or [write("c1", "out/a.txt"), final_chat()]),
        delegation_keys=RING,
    )
    arun(runner.run(AGENT, task(), options(chain or agent_chain(), **extra)))
    return evidence, services


def verify(evidence, services):
    services.audit_logs.close()
    reopened = AgentRuntimeServices.open(services.run_root, evidence=evidence)
    try:
        report = evidence.verify(reopened, "t1")
    finally:
        reopened.telemetry.close()
        reopened.audit_logs.close()
    return {item.check: item for item in report.findings}


def test_a_run_under_a_valid_delegation_passes_and_counts_the_calls_it_checked(tmp_path):
    evidence, services = governed(tmp_path)
    finding = verify(evidence, services)["delegation-chain"]
    assert finding.ok, finding.detail
    assert "1 chain(s) verify; 1 journaled call(s) within the last receipt" in finding.detail


def test_without_the_keys_of_the_organisations_the_chain_cannot_be_trusted(tmp_path):
    evidence, services = governed(tmp_path, configured=False)
    finding = verify(evidence, services)["delegation-chain"]
    assert not finding.ok and "delegation_keyring_file is not set" in finding.detail


def test_a_verifier_that_does_not_trust_the_issuer_finds_the_chain_unsigned_by_anyone_it_knows(
    tmp_path,
):
    evidence, services = governed(tmp_path, ring=KeyRing.of(AGENT_KEY))
    finding = verify(evidence, services)["delegation-chain"]
    assert not finding.ok and "untrusted-key" in finding.detail


def test_a_call_outside_the_last_receipt_is_found_from_the_journal_alone(tmp_path):
    evidence, services = governed(tmp_path, chain=[root(scope=scope(paths=["out/*"]))])
    narrow = root(scope=scope(paths=["docs/*"]), nonce="00000009")
    services.telemetry.emit(
        DELEGATION_ACCEPTED_EVENT,
        TelemetryContext(run_id="t1", node_id="t1", task_id="t1"),
        actor=TelemetryActor(kind="test", identifier="test"),
        authority=TelemetryAuthority.SYSTEM,
        status="accepted",
        payload={
            "chain": [narrow.model_dump(mode="json")],
            "leaf_sha256": narrow.digest,
            "cross_org_hops": 1,
        },
    )
    finding = verify(evidence, services)["delegation-chain"]
    assert not finding.ok and 'path "out/a.txt" is outside' in finding.detail
    assert ROOT_KEY.signer_id == "org-a-root" and NOW.year == 2026


def test_a_run_with_no_delegation_has_no_delegation_finding(tmp_path):
    from nailong_agent_sdk.agent.task_runner import TaskRunOptions
    from tests.agent.test_verifier_calibration import ENDPOINT

    tmp_path.mkdir(parents=True, exist_ok=True)
    key = tmp_path / "writer.key"
    key.write_text(AGENT_KEY.private_key_hex(), encoding="utf-8")
    evidence = EvidenceProfile(
        EvidenceSettings(
            signing_key_file=key,
            signer_id="audit-agent",
            checkpoint_directory=tmp_path / "anchors",
            require_recorder=False,
        )
    )
    services = AgentRuntimeServices.open(tmp_path / "run", evidence=evidence)
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport([final_chat()]))
    arun(runner.run(AGENT, task(), TaskRunOptions.model_validate({"model_endpoint": ENDPOINT})))
    assert "delegation-chain" not in verify(evidence, services)


def test_checks_that_read_the_journal_share_one_read_of_it(tmp_path, monkeypatch):
    from nailong_agent_sdk.memory.context_projection import FileToolResultJournal

    evidence, services = governed(tmp_path, record_model_turns=False)
    reads = []
    original = FileToolResultJournal.read
    monkeypatch.setattr(
        FileToolResultJournal,
        "read",
        lambda self, handle: reads.append(handle) or original(self, handle),
    )
    found = verify(evidence, services)
    assert found["delegation-chain"].ok and found["write-ahead-calls"].ok
    assert "1 journaled call(s)" in found["delegation-chain"].detail
    assert len(reads) == 1
