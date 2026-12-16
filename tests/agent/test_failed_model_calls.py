import json
import shutil

import pytest

pytest.importorskip("cryptography")

from nailong_agent_sdk.agent.evidence_profile import EvidenceProfile, EvidenceSettings  # noqa: E402
from nailong_agent_sdk.agent.model_recording import (  # noqa: E402
    MODEL_CALL_FAILED_EVENT,
    ModelTurnStore,
)
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices  # noqa: E402
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner  # noqa: E402
from nailong_agent_sdk.developer_tools.model_record import verify_model_record  # noqa: E402
from nailong_agent_sdk.foundations.errors import (  # noqa: E402
    AgentSdkError,
    InvalidModelOutputError,
    TransientProviderError,
)
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer  # noqa: E402
from tests.agent.test_task_requirements import AGENT, options  # noqa: E402
from tests.support.agents import arun, task  # noqa: E402
from tests.support.chat_provider import ScriptedChatTransport, final_chat  # noqa: E402

REFUSED = AgentSdkError(
    "OPENAI_COMPATIBLE_PROVIDER_ERROR",
    'The provider ended the turn with finish_reason "error": Network connection lost.',
    {"response_id": "gen-42", "response_model": "vendor/model-a", "finish_reason": "error"},
)


def run(tmp_path, bodies, **fields):
    tmp_path.mkdir(parents=True, exist_ok=True)
    key = tmp_path / "writer.key"
    key.write_text(Ed25519Signer.generate("audit-agent").private_key_hex(), encoding="utf-8")
    evidence = EvidenceProfile(
        EvidenceSettings(
            signing_key_file=key,
            signer_id="audit-agent",
            checkpoint_directory=tmp_path / "anchors",
            require_recorder=False,
        )
    )
    services = AgentRuntimeServices.open(tmp_path / "run", evidence=evidence)
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport(bodies))
    result = arun(runner.run(AGENT, task("t1"), options(**fields)))
    return result, evidence, services


def failures(services):
    return [
        item
        for item in services.telemetry.iter_events("t1")
        if item.event_type == MODEL_CALL_FAILED_EVENT
    ]


def verified(evidence, services):
    services.audit_logs.close()
    reopened = AgentRuntimeServices.open(services.run_root, evidence=evidence)
    try:
        report = evidence.verify(reopened, "t1")
    finally:
        reopened.telemetry.close()
        reopened.audit_logs.close()
    return {item.check: item for item in report.findings}


def test_a_call_the_provider_failed_leaves_its_request_error_and_timing_in_the_ledger(tmp_path):
    result, _evidence, services = run(tmp_path, [REFUSED])
    assert result.status.value == "failed"
    (event,) = failures(services)
    payload = event.payload
    assert payload["turn"] == 1 and payload["error_type"] == "AgentSdkError"
    assert payload["error_code"] == "OPENAI_COMPATIBLE_PROVIDER_ERROR"
    assert "Network connection lost" in payload["message"]
    assert payload["details"]["response_id"] == "gen-42" and payload["retryable"] is False
    assert payload["provider"] == "fake" and payload["elapsed_seconds"] >= 0
    store = ModelTurnStore(services.run_root, read_only=True)
    assert store.get_request(payload["request_manifest_sha256"])


def test_a_run_whose_only_call_failed_is_checked_and_passes_with_its_request_intact(tmp_path):
    _result, evidence, services = run(tmp_path, [REFUSED])
    report = verify_model_record(services.run_root, "t1")
    assert report.ok and report.turns == 0 and report.failed_calls == 1
    assert "1 failed call(s) recorded with their request" in report.summary
    found = verified(evidence, services)["model-record"]
    assert found.ok and "1 failed call(s)" in found.detail


def test_a_failed_call_whose_request_was_removed_is_found(tmp_path):
    _result, evidence, services = run(tmp_path, [REFUSED])
    shutil.rmtree(services.run_root / ".agent-model-turns")
    found = verified(evidence, services)["model-record"]
    assert not found.ok and "request of the failed call at turn 1 cannot be read" in found.detail


def test_a_transient_failure_is_marked_retryable_with_the_wait_the_provider_asked_for(tmp_path):
    slow = TransientProviderError(
        "OPENAI_COMPATIBLE_HTTP_ERROR", "HTTP 429 from the provider.", None, 7.5
    )
    _result, _evidence, services = run(tmp_path, [slow, slow, slow, slow, slow, slow])
    first = failures(services)[0].payload
    assert first["retryable"] is True and first["retry_after_seconds"] == 7.5
    assert first["error_type"] == "TransientProviderError"


def test_a_rejected_reply_and_the_turn_that_follows_it_are_both_kept_in_order(tmp_path):
    bad = InvalidModelOutputError("OPENAI_COMPATIBLE_RESPONSE_INVALID", "the reply was not JSON")
    result, evidence, services = run(tmp_path, [bad, final_chat()])
    kinds = [
        item.event_type
        for item in services.telemetry.iter_events("t1")
        if item.event_type in {MODEL_CALL_FAILED_EVENT, "model.turn-recorded"}
    ]
    assert result.status.value == "completed", result.reason
    assert kinds == [MODEL_CALL_FAILED_EVENT, "model.turn-recorded"]
    found = verified(evidence, services)["model-record"]
    assert found.ok and "1 failed call(s)" in found.detail


def test_the_failure_record_is_valid_json_in_the_ledger(tmp_path):
    _result, _evidence, services = run(tmp_path, [REFUSED])
    (event,) = failures(services)
    json.dumps(event.payload)
    assert event.payload["schema_version"] == "agent-sdk-model-call-failed-v1"
