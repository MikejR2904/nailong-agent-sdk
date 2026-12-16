import json
import sqlite3

import pytest

pytest.importorskip("cryptography")

from nailong_agent_sdk.agent.evidence_profile import EvidenceProfile, EvidenceSettings
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner, TaskRunOptions
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from nailong_agent_sdk.tools.core import core_tool_definitions
from tests.support.agents import arun, definition, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat, tool_chat

ENDPOINT = {
    "base_url": "http://127.0.0.1:9/v1",
    "api_key": "sk-live-0123456789abcdef",
    "allow_insecure_http": True,
}
BUILTIN = {item.name: item for item in core_tool_definitions()}
AGENT = definition(tools=[BUILTIN["write_draft"]], max_iterations=6)
WRITES = [
    tool_chat("c1", "write_draft", {"path": "out.txt", "content": "first"}),
    tool_chat("c2", "write_draft", {"path": "out.txt", "content": "second"}),
    final_chat(),
]


def profile(tmp_path):
    key = tmp_path / "writer.key"
    key.write_text(Ed25519Signer.generate("ops").private_key_hex(), encoding="utf-8")
    return EvidenceProfile(
        EvidenceSettings(
            signing_key_file=key,
            signer_id="ops",
            checkpoint_directory=tmp_path / "elsewhere",
            require_recorder=False,
        )
    )


def finished_run(tmp_path, record_turns=False):
    evidence = profile(tmp_path)
    services = AgentRuntimeServices.open(tmp_path / "run", evidence=evidence)
    options = TaskRunOptions.model_validate(
        {
            "model_endpoint": ENDPOINT,
            "permissions": {
                "capabilities": ["draft.write"],
                "approved_capabilities": ["draft.write"],
            },
            "declared_output_paths": ["out.txt"],
            "record_model_turns": record_turns,
        }
    )
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport(list(WRITES)))
    assert arun(runner.run(AGENT, task(), options)).status is AgentRunStatus.COMPLETED
    return evidence, services


def findings(evidence, services):
    report = evidence.verify(services, "t1")
    return {item.check: item for item in report.findings}, report


def close(services):
    services.audit_logs.close()
    services.telemetry.close()


def sql(services, statement, *parameters):
    connection = sqlite3.connect(services.telemetry.database_path)
    connection.execute(statement, parameters)
    connection.commit()
    connection.close()


def test_an_untouched_run_passes_every_new_check(tmp_path):
    evidence, services = finished_run(tmp_path, record_turns=True)
    try:
        found, report = findings(evidence, services)
        assert report.ok, [item for item in report.findings if not item.ok]
        assert found["metrics"].ok and "matches" in found["metrics"].detail
        assert found["artifact-history"].ok and found["artifact-anchor"].ok
        assert "matches" in found["artifact-anchor"].detail
        assert (
            found["tool-result-journal"].ok and "2 committed" in found["tool-result-journal"].detail
        )
        assert found["model-record"].ok
    finally:
        close(services)


def test_an_edited_metric_fails_the_profile(tmp_path):
    evidence, services = finished_run(tmp_path)
    try:
        sql(services, "DELETE FROM metric_observations WHERE sequence = 1")
        found, report = findings(evidence, services)
        assert not report.ok and not found["metrics"].ok
        assert found["telemetry-chain"].ok
    finally:
        close(services)


def test_removed_trailing_metrics_fail_the_profile(tmp_path):
    evidence, services = finished_run(tmp_path)
    try:
        sql(
            services,
            "DELETE FROM metric_observations WHERE sequence = "
            "(SELECT MAX(sequence) FROM metric_observations)",
        )
        found, _report = findings(evidence, services)
        assert not found["metrics"].ok and "truncated" in found["metrics"].detail
    finally:
        close(services)


def test_a_truncated_artifact_write_log_fails_through_its_anchor(tmp_path):
    evidence, services = finished_run(tmp_path)
    try:
        log = (
            tmp_path / "run" / "workspaces" / "t1" / ".agent-artifacts" / "history" / "writes.jsonl"
        )
        lines = log.read_text(encoding="utf-8").splitlines(keepends=True)
        log.write_text("".join(lines[:-1]), encoding="utf-8")
        found, report = findings(evidence, services)
        assert not report.ok and not found["artifact-anchor"].ok
        assert "truncated" in found["artifact-anchor"].detail
    finally:
        close(services)


def test_a_removed_artifact_store_fails_when_anchors_say_it_existed(tmp_path):
    import shutil

    evidence, services = finished_run(tmp_path)
    try:
        shutil.rmtree(tmp_path / "run" / "workspaces" / "t1" / ".agent-artifacts")
        found, _report = findings(evidence, services)
        assert (
            not found["artifact-history"].ok
            and "removed or moved" in found["artifact-history"].detail
        )
    finally:
        close(services)


def test_an_edited_tool_result_fails_against_the_hash_the_ledger_committed(tmp_path):
    evidence, services = finished_run(tmp_path)
    try:
        target = tmp_path / "run" / ".agent-tool-results" / "result-1.json"
        payload = json.loads(target.read_text(encoding="utf-8"))
        payload["result"]["output"]["size_bytes"] = 999
        target.write_text(json.dumps(payload), encoding="utf-8")
        found, report = findings(evidence, services)
        assert not report.ok and not found["tool-result-journal"].ok
        assert '"result-1" no longer hashes' in found["tool-result-journal"].detail
    finally:
        close(services)


def test_a_removed_tool_result_fails_unless_a_tombstone_vouches_for_it(tmp_path):
    evidence, services = finished_run(tmp_path)
    try:
        (tmp_path / "run" / ".agent-tool-results" / "result-2.json").unlink()
        found, _report = findings(evidence, services)
        assert not found["tool-result-journal"].ok
        assert '"result-2"' in found["tool-result-journal"].detail
    finally:
        close(services)


def test_a_tool_result_recorded_before_hashes_were_committed_is_counted_not_failed(tmp_path):
    evidence, services = finished_run(tmp_path)
    try:
        services.audit_logs.close()
        log = tmp_path / "run" / ".agent-audit-logs" / "t1.jsonl"
        lines = []
        for line in log.read_text(encoding="utf-8").splitlines():
            body = json.loads(line)
            if body["event_type"] == "tool-result":
                body["payload"].pop("result_content_hash", None)
            lines.append(json.dumps(body))
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")
        found, _report = findings(evidence, services)
        assert found["tool-result-journal"].ok is True
        assert "predate hash commitments" in found["tool-result-journal"].detail
    finally:
        services.telemetry.close()


def test_a_damaged_model_record_fails_the_profile(tmp_path):
    evidence, services = finished_run(tmp_path, record_turns=True)
    try:
        bodies = sorted((tmp_path / "run" / ".agent-model-turns").glob("*.json"))
        bodies[0].unlink()
        found, report = findings(evidence, services)
        assert not report.ok and not found["model-record"].ok
    finally:
        close(services)


def test_a_run_that_recorded_no_model_turns_has_no_model_record_finding(tmp_path):
    evidence, services = finished_run(tmp_path)
    try:
        found, _report = findings(evidence, services)
        assert "model-record" not in found
    finally:
        close(services)
