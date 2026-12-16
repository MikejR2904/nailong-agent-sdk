import json
import sqlite3

import pytest

from nailong_agent_sdk.agent.evidence_profile import EvidenceSettings
from nailong_agent_sdk.agent.evidence_profile.checks import EvidenceContext
from nailong_agent_sdk.foundations.jcs import schema_message
from nailong_agent_sdk.observability import telemetry_store
from nailong_agent_sdk.observability.audit_log import AuditTranscriptStore
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from nailong_agent_sdk.observability.ledger_scan import scan_ledgers
from nailong_agent_sdk.observability.run_checkpoints import (
    RunHeadCheckpoint,
    build_run_head_checkpoint,
    export_run_head_checkpoint,
    read_checkpoints,
    trusted_prefix_checkpoint,
)
from nailong_agent_sdk.observability.sinks import FileCheckpointSink, checkpoint_path
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore
from tests.observability.test_ledger_scan import (
    SIGNER,
    drop_tail,
    edit_middle,
    grow,
    rewrite_chain,
    run,
)


def newest_full(anchors):
    return trusted_prefix_checkpoint("r1", FileCheckpointSink(anchors), SIGNER)


def same_scan(left, right):
    assert left.telemetry.sequences == right.telemetry.sequences
    assert left.telemetry.hashes == right.telemetry.hashes
    assert left.telemetry.times == right.telemetry.times
    assert left.audit.hashes == right.audit.hashes and left.audit.times == right.audit.times
    assert left.telemetry.failure == right.telemetry.failure
    assert left.audit.failure == right.audit.failure
    assert [e.sequence for e in left.terminal_entries] == [
        e.sequence for e in right.terminal_entries
    ]
    assert [e.sequence for e in left.tool_results] == [e.sequence for e in right.tool_results]


def test_a_full_checkpoint_signs_digests_of_the_text_it_verified_and_an_incremental_one_does_not(
    tmp_path,
):
    root, telemetry, audit, anchors, _profile = run(tmp_path)
    full = read_checkpoints(checkpoint_path(anchors, "r1"))[0]
    assert full.has_prefix_digests and full.audit_prefix_offset > 0
    export_run_head_checkpoint(telemetry, audit, "r1", SIGNER, anchors, incremental=True)
    last = read_checkpoints(checkpoint_path(anchors, "r1"))[-1]
    assert not last.has_prefix_digests and last.telemetry_rows_sha256 is None
    forged = full.model_copy(update={"telemetry_rows_sha256": "0" * 64})
    assert not SIGNER.verify(forged.signed_message(), forged.signature)


def test_a_checkpoint_made_before_the_digests_existed_still_verifies(tmp_path):
    root, telemetry, audit, anchors, _profile = run(tmp_path)
    old = build_run_head_checkpoint(telemetry, audit, "r1", SIGNER)
    assert not old.has_prefix_digests
    legacy = old.model_dump(mode="json")
    legacy["signature"] = ""
    for name in (
        "timestamp",
        "telemetry_rows_sha256",
        "audit_prefix_offset",
        "audit_prefix_sha256",
    ):
        legacy.pop(name)
    assert old.signed_message() == schema_message(old.schema_version, legacy)
    assert SIGNER.verify(old.signed_message(), old.signature)


def test_the_newest_full_checkpoint_is_chosen_unless_any_signature_is_untrusted(tmp_path):
    root, telemetry, audit, anchors, _profile = run(tmp_path)
    grow(telemetry, audit, 50)
    export_run_head_checkpoint(telemetry, audit, "r1", SIGNER, anchors)
    export_run_head_checkpoint(telemetry, audit, "r1", SIGNER, anchors, incremental=True)
    chosen = newest_full(anchors)
    assert chosen is not None and chosen.telemetry_sequence == 13
    stranger = Ed25519Signer.generate("host")
    assert trusted_prefix_checkpoint("r1", FileCheckpointSink(anchors), stranger) is None
    assert trusted_prefix_checkpoint("r1", FileCheckpointSink(tmp_path / "nowhere"), SIGNER) is None


def test_an_unchanged_prefix_is_read_off_the_text_and_only_the_new_records_are_hashed(
    tmp_path, monkeypatch
):
    root, telemetry, audit, anchors, _profile = run(tmp_path, count=30)
    for index in (100, 101, 102):
        grow(telemetry, audit, index)
    telemetry, audit = TelemetryStore(root), AuditTranscriptStore(root)
    full = scan_ledgers(telemetry, audit, "r1")
    hashed = []
    original = telemetry_store.event_hash
    monkeypatch.setattr(
        telemetry_store,
        "event_hash",
        lambda event: hashed.append(event.sequence) or original(event),
    )
    resumed = scan_ledgers(
        TelemetryStore(root), AuditTranscriptStore(root), "r1", newest_full(anchors)
    )
    assert resumed.resumed and not full.resumed
    assert hashed == [31, 32, 33]
    same_scan(resumed, full)
    assert resumed.telemetry.sequence == 33 and resumed.audit.sequence == 33


def test_the_scan_is_the_same_resumed_or_not_for_an_unchanged_and_a_grown_ledger(tmp_path):
    root, telemetry, audit, anchors, _profile = run(tmp_path)
    for extra in (False, True):
        if extra:
            grow(telemetry, audit, 77)
        telemetry, audit = TelemetryStore(root), AuditTranscriptStore(root)
        resumed = scan_ledgers(telemetry, audit, "r1", newest_full(anchors))
        same_scan(resumed, scan_ledgers(TelemetryStore(root), AuditTranscriptStore(root), "r1"))
        assert resumed.resumed


def edit_audit_entry(root):
    path = next((root / ".agent-audit-logs").glob("*.jsonl"))
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    record = json.loads(lines[3])
    record["payload"]["i"] = 999
    lines[3] = json.dumps(record) + "\n"
    path.write_text("".join(lines), encoding="utf-8")


@pytest.mark.parametrize(
    "tamper",
    [edit_middle, drop_tail, rewrite_chain],
    ids=["edit in the middle", "tail removed", "chain recomputed"],
)
def test_any_change_to_the_checkpointed_telemetry_sends_the_scan_back_to_a_full_pass(
    tmp_path, tamper
):
    root, telemetry, audit, anchors, _profile = run(tmp_path)
    tamper(telemetry)
    fresh_t, fresh_a = TelemetryStore(root), AuditTranscriptStore(root)
    scan = scan_ledgers(fresh_t, fresh_a, "r1", newest_full(anchors))
    assert not scan.resumed
    same_scan(scan, scan_ledgers(TelemetryStore(root), AuditTranscriptStore(root), "r1"))


def test_a_change_to_the_checkpointed_audit_text_sends_the_scan_back_to_a_full_pass(tmp_path):
    root, telemetry, audit, anchors, _profile = run(tmp_path)
    audit.close()
    edit_audit_entry(root)
    scan = scan_ledgers(
        TelemetryStore(root), AuditTranscriptStore(root), "r1", newest_full(anchors)
    )
    assert not scan.resumed and scan.audit.failure is not None
    assert scan.audit.failure.sequence == 4


def test_a_change_after_the_checkpoint_is_found_by_the_walk_of_the_new_records(tmp_path):
    root, telemetry, audit, anchors, _profile = run(tmp_path)
    for index in (100, 101, 102):
        grow(telemetry, audit, index)
    connection = sqlite3.connect(telemetry.database_path)
    text = connection.execute(
        "select event_json from events where run_id='r1' and sequence=14"
    ).fetchone()[0]
    connection.execute(
        "update events set event_json=? where run_id='r1' and sequence=14",
        (text.replace('"i":101', '"i":7'),),
    )
    connection.commit()
    connection.close()
    scan = scan_ledgers(
        TelemetryStore(root), AuditTranscriptStore(root), "r1", newest_full(anchors)
    )
    assert scan.resumed and scan.telemetry.failure.sequence == 14


def test_a_checkpoint_that_does_not_fit_the_ledger_is_not_used(tmp_path):
    root, telemetry, audit, anchors, _profile = run(tmp_path)
    checkpoint = newest_full(anchors)
    wrong = checkpoint.model_copy(update={"telemetry_head": "f" * 64})
    scan = scan_ledgers(TelemetryStore(root), AuditTranscriptStore(root), "r1", wrong)
    assert not scan.resumed and scan.intact
    bare = RunHeadCheckpoint(**{**checkpoint.model_dump(), "telemetry_rows_sha256": None})
    assert not scan_ledgers(telemetry, audit, "r1", bare).resumed


def test_the_evidence_profile_resumes_only_when_it_is_allowed_to(tmp_path):
    root, telemetry, audit, anchors, profile = run(tmp_path)
    context = EvidenceContext(profile.settings, profile._parts, root, telemetry, audit, "r1")
    assert context.scan.resumed
    off = EvidenceSettings(**{**profile.settings.model_dump(), "resume_from_checkpoint": False})
    blind = EvidenceContext(off, profile._parts, root, telemetry, audit, "r1")
    assert not blind.scan.resumed
    same_scan(context.scan, blind.scan)
