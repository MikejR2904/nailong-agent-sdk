import json

import pytest

from nailong_agent_sdk.observability.otlp_evidence import AUDIT_SCOPE, INTEGRITY_SCOPE
from tests.observability.test_ledger_scan import run
from tests.support.collector import Collector
from tests.support.developer_tool_runs import cli


@pytest.fixture
def collector():
    instance = Collector()
    yield instance
    instance.stop()


def scopes(collector):
    names = []
    for request in collector.requests:
        for resource in request["json"]["resourceLogs"]:
            names.extend(block["scope"]["name"] for block in resource["scopeLogs"])
    return names


@pytest.fixture
def recorded(tmp_path):
    root, telemetry, audit, _anchors, profile = run(tmp_path)
    audit.close()
    path = tmp_path / "profile.json"
    path.write_text(profile.settings.model_dump_json(), encoding="utf-8")
    return root, path


def test_the_command_sends_the_audit_the_checkpoints_and_the_verdict_and_then_only_what_is_new(
    recorded, collector
):
    root, profile = recorded
    first = cli(
        "export-otlp-evidence", root, profile, "--run-id", "r1", "--endpoint", collector.url
    )
    assert first.returncode == 0, first.stderr
    assert {AUDIT_SCOPE, INTEGRITY_SCOPE} <= set(scopes(collector))
    sent = len(collector.requests)
    again = cli(
        "export-otlp-evidence", root, profile, "--run-id", "r1", "--endpoint", collector.url
    )
    assert again.returncode == 0 and len(collector.requests) == sent
    assert json.loads(again.stdout)["requests"] == 0


def test_a_dry_run_counts_what_would_be_sent_and_sends_nothing(recorded, collector):
    root, profile = recorded
    done = cli("export-otlp-evidence", root, profile, "--run-id", "r1", "--dry-run")
    body = json.loads(done.stdout)
    assert done.returncode == 0 and body["dry_run"] and body["records"] > 0
    assert collector.requests == []


def test_the_audit_transcript_can_be_left_out(recorded, collector):
    root, profile = recorded
    done = cli(
        "export-otlp-evidence",
        root,
        profile,
        "--run-id",
        "r1",
        "--endpoint",
        collector.url,
        "--no-audit-entries",
    )
    assert done.returncode == 0 and AUDIT_SCOPE not in scopes(collector)
    assert INTEGRITY_SCOPE in scopes(collector)


def test_a_missing_run_or_endpoint_is_refused_by_name(recorded):
    root, profile = recorded
    assert "--run-id" in cli("export-otlp-evidence", root, profile).stderr
    missing = cli("export-otlp-evidence", root, profile, "--run-id", "r1")
    assert missing.returncode != 0 and "--endpoint" in missing.stderr
