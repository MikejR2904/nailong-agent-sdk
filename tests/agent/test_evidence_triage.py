import json

import pytest

from nailong_agent_sdk.agent.evidence_profile import (
    Concern,
    EvidenceFinding,
    EvidenceReport,
    Standing,
    render_triage,
    triage,
)
from nailong_agent_sdk.observability.audit_log import AuditTranscriptStore
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore
from tests.observability.test_ledger_scan import (
    drop_tail,
    edit_middle,
    rewrite_chain,
    run,
)
from tests.observability.test_prefix_resume import edit_audit_entry
from tests.support.developer_tool_runs import cli


def triaged(tmp_path, tamper=None):
    root, telemetry, audit, _anchors, profile = run(tmp_path)
    if tamper is not None:
        tamper(root, telemetry, audit)
    report = profile.verify_stores(root, TelemetryStore(root), AuditTranscriptStore(root), "r1")
    return triage(report), report, root, profile


def standings(result):
    return {row.check: row.standing for row in result.findings}


def test_a_clean_run_has_no_incident_and_every_pass_says_what_it_rests_on(tmp_path):
    result, report, *_ = triaged(tmp_path)
    assert result.ok and report.ok and result.incidents == []
    assert result.summary.startswith("No incident")
    assert standings(result)["telemetry-chain"] is Standing.VERIFIED
    assert standings(result)["artifact-history"] is Standing.NOT_APPLICABLE
    assert standings(result)["signed-tombstones"] is Standing.NOT_APPLICABLE


def test_one_edit_that_fails_three_findings_is_one_incident_named_by_the_chain(tmp_path):
    result, report, *_ = triaged(tmp_path, lambda root, t, a: edit_middle(t))
    (incident,) = result.incidents
    assert not result.ok and incident.concern is Concern.INTEGRITY and incident.store == "telemetry"
    assert incident.root == "telemetry-chain"
    assert incident.findings == ["telemetry-chain", "tree-heads:telemetry", "run-heads"]
    assert incident.anchors == ["hash chain", "Merkle tree head", "signed checkpoint"]
    assert "sequence 5" in incident.summary and "from sequence 5" in incident.next_step
    assert sum(not item.ok for item in report.findings) == 3


def test_passes_that_read_the_doubted_ledger_are_unsupported_and_others_are_not(tmp_path):
    result, *_ = triaged(tmp_path, lambda root, t, a: edit_middle(t))
    found = standings(result)
    assert found["time-order"] is Standing.UNSUPPORTED
    assert found["tool-result-journal"] is Standing.VERIFIED
    assert found["audit-chain"] is Standing.VERIFIED
    assert "time-order" in result.incidents[0].undermines
    row = next(item for item in result.findings if item.check == "time-order")
    assert row.incident == result.incidents[0].id and row.ok


def test_removing_the_newest_events_is_found_by_two_anchors_with_no_chain_finding(tmp_path):
    result, report, *_ = triaged(tmp_path, lambda root, t, a: drop_tail(t))
    (incident,) = result.incidents
    assert incident.root == "tree-heads:telemetry" and "telemetry-chain" not in incident.findings
    assert incident.anchors == ["Merkle tree head", "signed checkpoint"]
    assert "shorter than a record that was signed" in incident.next_step


def test_a_recomputed_chain_is_a_rewrite_found_by_the_two_anchors_outside_it(tmp_path):
    result, *_ = triaged(tmp_path, lambda root, t, a: rewrite_chain(t))
    (incident,) = result.incidents
    assert incident.root == "tree-heads:telemetry" and "no longer hashes" in incident.next_step
    assert standings(result)["telemetry-chain"] is Standing.VERIFIED


def test_an_edited_audit_transcript_doubts_what_reads_the_audit_not_the_telemetry(tmp_path):
    result, *_ = triaged(tmp_path, lambda root, t, a: (a.close(), edit_audit_entry(root)))
    (incident,) = result.incidents
    assert incident.store == "audit" and incident.root == "audit-chain"
    found = standings(result)
    assert found["tool-result-journal"] is Standing.UNSUPPORTED
    assert found["metrics"] is Standing.VERIFIED


def test_two_doubted_ledgers_are_two_incidents_each_with_its_own_dependents(tmp_path):
    def both(root, telemetry, audit):
        edit_middle(telemetry)
        audit.close()
        edit_audit_entry(root)

    result, *_ = triaged(tmp_path, both)
    assert sorted(i.store for i in result.incidents) == ["audit", "telemetry"]
    assert [i.id for i in result.incidents] == ["i1", "i2"]


def finding(check, ok=True, detail="", standing=None):
    return EvidenceFinding(check=check, ok=ok, detail=detail, standing=standing)


def test_a_pass_that_checked_nothing_is_not_called_verified():
    report = EvidenceReport(
        run_id="r",
        findings=[
            finding("run-heads", standing="unconfigured"),
            finding("signed-tombstones", standing="not-applicable"),
            finding(
                "time-order", detail="1 regression (reported, not required)", standing="tolerated"
            ),
            finding("telemetry-chain"),
        ],
    )
    result = triage(report)
    assert [row.standing.value for row in result.findings] == [
        "unconfigured",
        "not-applicable",
        "tolerated",
        "verified",
    ]
    assert result.ok and result.incidents == []


def test_a_failure_unrelated_to_the_ledgers_is_its_own_incident_and_dooms_nothing_else():
    report = EvidenceReport(
        run_id="r",
        findings=[
            finding("telemetry-chain"),
            finding("approval-signatures"),
            finding("delegation-chain", ok=False, detail="call c1 is outside the delegation."),
        ],
    )
    result = triage(report)
    (incident,) = result.incidents
    assert incident.concern is Concern.AUTHORITY and incident.findings == ["delegation-chain"]
    assert standings(result)["approval-signatures"] is Standing.VERIFIED
    assert "delegation" in incident.next_step or "approval" in incident.next_step


def test_incidents_are_ordered_by_what_rests_on_them():
    report = EvidenceReport(
        run_id="r",
        findings=[
            finding("heartbeat", ok=False, detail="no beat for 9s."),
            finding("delegation-chain", ok=False, detail="outside the delegation."),
            finding("tool-result-journal", ok=False, detail="handle gone."),
            finding("audit-chain", ok=False, detail="content-hash-mismatch: sequence 2 altered."),
        ],
    )
    order = [incident.concern for incident in triage(report).incidents]
    assert order == [
        Concern.INTEGRITY,
        Concern.AUTHORITY,
        Concern.EXECUTION,
        Concern.COMPLETENESS,
    ]


def test_a_failed_finding_no_rule_knows_is_still_an_incident():
    result = triage(EvidenceReport(run_id="r", findings=[finding("something-new", ok=False)]))
    (incident,) = result.incidents
    assert incident.findings == ["something-new"] and not result.ok


def test_the_text_form_lists_incidents_first_with_the_passes_it_doubts(tmp_path):
    result, *_ = triaged(tmp_path, lambda root, t, a: edit_middle(t))
    text = render_triage(result)
    assert text.startswith("1 incident(s)") and "i1 [integrity]" in text
    assert "agreed by: hash chain, Merkle tree head, signed checkpoint" in text
    assert "passes that cannot be relied on:" in text and "time-order" in text and "next:" in text


@pytest.mark.parametrize("tampered", [False, True])
def test_the_command_prints_the_triage_and_keeps_the_exit_status(tmp_path, tampered):
    result, report, root, profile = triaged(
        tmp_path, (lambda root, t, a: edit_middle(t)) if tampered else None
    )
    path = tmp_path / "profile.json"
    path.write_text(profile.settings.model_dump_json(), encoding="utf-8")
    plain = cli("verify-run-evidence", root, "r1", path)
    shown = cli("verify-run-evidence", root, "r1", path, "--triage")
    assert plain.returncode == shown.returncode == (1 if tampered else 0), shown.stderr
    body = json.loads(shown.stdout)
    assert body["ok"] is (not tampered) and bool(body["incidents"]) is tampered


def test_published_heads_that_do_not_extend_each_other_are_a_forked_log_in_the_triage(tmp_path):
    from nailong_agent_sdk.observability.sinks import FileCheckpointSink, checkpoint_path
    from nailong_agent_sdk.observability.transparency import publish_run_tree_heads
    from tests.observability.test_ledger_scan import SIGNER, grow

    root, telemetry, audit, anchors, profile = run(tmp_path)
    for index in (50, 51, 52):
        grow(telemetry, audit, index)
    publish_run_tree_heads(telemetry, audit, "r1", FileCheckpointSink(anchors), SIGNER)
    path = checkpoint_path(anchors, "r1.telemetry.merkle")
    heads = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert heads[1]["extension"]["first_size"] == 12
    heads[1]["extension"]["hashes"][0] = "0" * 64
    path.write_text("".join(json.dumps(head) + "\n" for head in heads), encoding="utf-8")
    report = profile.verify_stores(root, TelemetryStore(root), AuditTranscriptStore(root), "r1")
    result = triage(report)
    found = {item.check: item for item in report.findings}
    assert not found["tree-heads:telemetry"].ok and found["tree-heads:telemetry"].detail.startswith(
        "forked:"
    )
    incident = next(i for i in result.incidents if "tree-heads:telemetry" in i.findings)
    assert incident.root == "tree-heads:telemetry" and "not one history" in incident.next_step
