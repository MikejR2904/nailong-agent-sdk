import pytest

pytest.importorskip("cryptography")

from nailong_agent_sdk.agent.evidence_profile import EvidenceProfile, EvidenceSettings
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskRunOptions
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from nailong_agent_sdk.observability.telemetry_models import TelemetryAuthority
from nailong_agent_sdk.tools.approval_audit import TelemetryApprovalSink
from nailong_agent_sdk.tools.approvals import ApprovalEvent, ApprovalEventKind, ApprovalRequest
from nailong_agent_sdk.tools.decision_signatures import request_decision_message
from tests.agent.test_evidence_coverage import AGENT, ENDPOINT, WRITES, close
from tests.observability.test_run_checkpoints import rewrite_telemetry
from tests.support.agents import arun, task
from tests.support.chat_provider import ScriptedChatTransport

HOST = Ed25519Signer.generate("ops")
ALICE = Ed25519Signer.generate("alice")


def profile(tmp_path, **options):
    host_key = tmp_path / "writer.key"
    host_key.write_text(HOST.private_key_hex(), encoding="utf-8")
    alice = tmp_path / "alice.pub"
    alice.write_text(ALICE.public_key_hex, encoding="utf-8")
    return EvidenceProfile(
        EvidenceSettings(
            signing_key_file=host_key,
            signer_id="ops",
            checkpoint_directory=tmp_path / "elsewhere",
            require_recorder=False,
            approver_public_keys={"alice": alice},
            **options,
        )
    )


def request():
    return ApprovalRequest(
        approval_id="a1",
        run_id="t1",
        node_id="n1",
        capability="draft.write",
        reason="needed",
        arguments_digest="d" * 64,
    )


def grant(sink, signature="signed", who="alice", sign_by=ALICE):
    asked = request()
    proof = (
        sign_by.sign(request_decision_message(asked, True, who)) if signature == "signed" else None
    )
    sink.record(
        ApprovalEvent(
            kind=ApprovalEventKind.GRANTED,
            run_id="t1",
            node_id="n1",
            capability="draft.write",
            approval_id="a1",
            decided_by=who,
            decision_authority=TelemetryAuthority.HUMAN,
            arguments_digest="d" * 64,
            decision_signature=proof,
        )
    )


def check(tmp_path, record, **options):
    evidence = profile(tmp_path, **options)
    services = AgentRuntimeServices.open(tmp_path / "run", evidence=evidence)
    try:
        runner = AgentTaskRunner(services, transport=ScriptedChatTransport(list(WRITES)))
        arun(runner.run(AGENT, task(), run_options()))
        record(services)
        report = evidence.verify(services, "t1")
        return {item.check: item for item in report.findings}
    finally:
        close(services)


def run_options():
    return TaskRunOptions.model_validate(
        {
            "model_endpoint": ENDPOINT,
            "permissions": {
                "capabilities": ["draft.write"],
                "approved_capabilities": ["draft.write"],
            },
            "declared_output_paths": ["out.txt"],
        }
    )


def sink_of(services, signed=True):
    return TelemetryApprovalSink(services.telemetry, signer=HOST if signed else None)


def test_a_run_without_approvals_has_no_approval_finding(tmp_path):
    found = check(tmp_path, lambda services: None)
    assert found["approval-signatures"].ok and "2 of 2" in found["approval-signatures"].detail
    assert "approver-signatures" in found


def test_signed_approvals_with_the_deciders_own_signature_pass(tmp_path):
    found = check(tmp_path, lambda services: grant(sink_of(services)))
    assert found["approval-signatures"].ok and "3 of 3" in found["approval-signatures"].detail
    assert found["approver-signatures"].ok
    assert "1 human grant" in found["approver-signatures"].detail


def test_an_approval_event_resealed_into_the_chain_but_not_re_signed_fails(tmp_path):
    def record(services):
        grant(sink_of(services))
        granted = next(
            item.sequence
            for item in services.telemetry.list_events("t1", limit=100)
            if item.event_type == "approval.granted"
        )
        rewrite_telemetry(
            services.telemetry, granted, lambda payload: payload.update(reason="x"), "t1"
        )

    found = check(tmp_path, record)
    assert found["telemetry-chain"].ok
    assert not found["approval-signatures"].ok
    assert "bad-signature" in found["approval-signatures"].detail


def test_an_unsigned_approval_among_signed_ones_fails(tmp_path):
    def record(services):
        grant(sink_of(services))
        grant(sink_of(services, signed=False))

    found = check(tmp_path, record)
    assert not found["approval-signatures"].ok
    assert "unsigned among 3 signed" in found["approval-signatures"].detail


def test_a_missing_signature_is_refused_when_signatures_are_required(tmp_path):
    found = check(
        tmp_path,
        lambda services: grant(sink_of(services, signed=False)),
        require_signed_approvals=True,
    )
    assert not found["approval-signatures"].ok
    assert "signatures are required" in found["approval-signatures"].detail


def test_a_grant_the_decider_did_not_sign_fails(tmp_path):
    found = check(tmp_path, lambda services: grant(sink_of(services), signature="none"))
    assert not found["approver-signatures"].ok
    assert "is not signed" in found["approver-signatures"].detail


def test_a_grant_signed_with_another_key_fails(tmp_path):
    other = Ed25519Signer.generate("alice")
    found = check(tmp_path, lambda services: grant(sink_of(services), sign_by=other))
    assert not found["approver-signatures"].ok
    assert "does not match the grant" in found["approver-signatures"].detail


def test_a_grant_by_a_decider_with_no_registered_key_fails(tmp_path):
    found = check(tmp_path, lambda services: grant(sink_of(services), who="mallory"))
    assert not found["approver-signatures"].ok
    assert 'no key is registered for "mallory"' in found["approver-signatures"].detail
