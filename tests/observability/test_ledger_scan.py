import json
import sqlite3

import pytest

from nailong_agent_sdk.agent.evidence_profile import EvidenceProfile, EvidenceSettings
from nailong_agent_sdk.observability.audit_log import AuditTranscriptStore
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from nailong_agent_sdk.observability.ledger_scan import scan_ledgers
from nailong_agent_sdk.observability.ledger_state import inspect_run
from nailong_agent_sdk.observability.run_checkpoints import (
    check_run_heads,
    export_run_head_checkpoint,
)
from nailong_agent_sdk.observability.sinks import FileCheckpointSink
from nailong_agent_sdk.observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
    TelemetryEvent,
)
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore, event_hash
from nailong_agent_sdk.observability.transparency import (
    publish_run_tree_heads,
    run_hashes,
    verify_run_tree_heads,
)

SIGNER = Ed25519Signer.generate("host")
CONTEXT = TelemetryContext(run_id="r1", node_id="r1", task_id="r1")
ACTOR = TelemetryActor(kind="test", identifier="test")


def run(tmp_path, count=12):
    root = tmp_path / "run"
    root.mkdir()
    telemetry, audit = TelemetryStore(root), AuditTranscriptStore(root)
    for index in range(count):
        grow(telemetry, audit, index)
    anchors = tmp_path / "anchors"
    export_run_head_checkpoint(telemetry, audit, "r1", SIGNER, anchors)
    publish_run_tree_heads(telemetry, audit, "r1", FileCheckpointSink(anchors), SIGNER)
    key = tmp_path / "key"
    key.write_text(SIGNER.private_key_hex(), encoding="utf-8")
    profile = EvidenceProfile(
        EvidenceSettings(
            signing_key_file=key,
            signer_id="host",
            checkpoint_directory=anchors,
            require_recorder=False,
        )
    )
    return root, telemetry, audit, anchors, profile


def grow(telemetry, audit, index):
    telemetry.emit(
        "agent.step",
        CONTEXT,
        actor=ACTOR,
        authority=TelemetryAuthority.DETERMINISTIC,
        status="ok",
        payload={"i": index},
    )
    audit.append("r1", "step", {"i": index}, task_id="r1", iteration=index)


def edit_middle(telemetry):
    connection = sqlite3.connect(telemetry.database_path)
    row = connection.execute(
        "select event_json from events where run_id='r1' and sequence=5"
    ).fetchone()[0]
    connection.execute(
        "update events set event_json=? where run_id='r1' and sequence=5",
        (row.replace('"i":4', '"i":99'),),
    )
    connection.commit()
    connection.close()


def drop_tail(telemetry):
    connection = sqlite3.connect(telemetry.database_path)
    connection.execute("delete from events where run_id='r1' and sequence>8")
    connection.commit()
    connection.close()


def rewrite_chain(telemetry):
    connection = sqlite3.connect(telemetry.database_path)
    rows = connection.execute(
        "select sequence, event_json from events where run_id='r1' order by sequence"
    ).fetchall()
    previous = None
    for sequence, text in rows:
        event = TelemetryEvent.parse_stored(text)
        payload = {**event.payload, "i": 1234} if sequence == 4 else event.payload
        event = event.model_copy(
            update={"payload": payload, "previous_event_hash": previous, "integrity_hash": ""}
        )
        digest = event_hash(event)
        event = event.model_copy(update={"integrity_hash": digest})
        previous = digest
        connection.execute(
            "update events set event_json=?, payload_json=?, integrity_hash=?, "
            "previous_event_hash=? where run_id='r1' and sequence=?",
            (
                event.model_dump_json(),
                json.dumps(event.payload),
                digest,
                event.previous_event_hash,
                sequence,
            ),
        )
    connection.commit()
    connection.close()


def grow_after(telemetry, audit):
    for index in (100, 101):
        grow(telemetry, audit, index)


SCENARIOS = {
    "intact": lambda t, a: None,
    "edited in the middle": lambda t, a: edit_middle(t),
    "tail removed": lambda t, a: drop_tail(t),
    "chain recomputed": lambda t, a: rewrite_chain(t),
    "grown after the checkpoint": grow_after,
}


@pytest.mark.parametrize("scenario", list(SCENARIOS))
def test_the_shared_pass_gives_the_verdicts_the_separate_passes_gave(tmp_path, scenario):
    root, telemetry, audit, anchors, profile = run(tmp_path)
    SCENARIOS[scenario](telemetry, audit)
    telemetry = TelemetryStore(root)
    report = {
        item.check: item for item in profile.verify_stores(root, telemetry, audit, "r1").findings
    }
    separate = check_run_heads(telemetry, audit, "r1", FileCheckpointSink(anchors), SIGNER)
    trees = verify_run_tree_heads(telemetry, audit, "r1", FileCheckpointSink(anchors), SIGNER)
    assert report["run-heads"].detail.startswith(separate.verification.verdict.value + ":")
    assert report["run-heads"].ok is separate.verification.ok
    assert report["terminal-link"].detail.startswith(separate.terminal_link.state.value + ":")
    for store, outcome in trees.items():
        assert report[f"tree-heads:{store}"].detail.startswith(outcome.verdict.value + ":")
        assert report[f"tree-heads:{store}"].ok is outcome.ok
    assert report["telemetry-chain"].ok is (telemetry.chain_break("r1") is None)
    assert report["audit-chain"].ok is (audit.chain_break("r1") is None)


EXPECTED = {
    "intact": "matches",
    "edited in the middle": "chain-broken",
    "tail removed": "truncated",
    "chain recomputed": "diverged",
    "grown after the checkpoint": "advanced",
}


@pytest.mark.parametrize("scenario", list(EXPECTED))
def test_each_kind_of_tampering_gets_its_own_verdict_from_the_shared_pass(tmp_path, scenario):
    root, telemetry, audit, _anchors, profile = run(tmp_path)
    SCENARIOS[scenario](telemetry, audit)
    found = {
        i.check: i for i in profile.verify_stores(root, TelemetryStore(root), audit, "r1").findings
    }
    assert found["run-heads"].detail.split(":")[0] == EXPECTED[scenario]


def count_passes(monkeypatch):
    counts = {"telemetry_full": 0, "audit_walks": 0, "audit_iters": 0}
    iter_events = TelemetryStore.iter_events
    walk = AuditTranscriptStore._entries_from
    entries = AuditTranscriptStore.iter_entries

    def counted_events(self, run_id, **fields):
        if not fields.get("event_types"):
            counts["telemetry_full"] += 1
        return iter_events(self, run_id, **fields)

    def counted_walk(self, *args, **fields):
        counts["audit_walks"] += 1
        return walk(self, *args, **fields)

    def counted_entries(self, *args, **fields):
        counts["audit_iters"] += 1
        return entries(self, *args, **fields)

    monkeypatch.setattr(TelemetryStore, "iter_events", counted_events)
    monkeypatch.setattr(AuditTranscriptStore, "_entries_from", counted_walk)
    monkeypatch.setattr(AuditTranscriptStore, "iter_entries", counted_entries)
    return counts


def test_verifying_a_run_reads_each_ledger_once(tmp_path, monkeypatch):
    root, telemetry, audit, _anchors, profile = run(tmp_path)
    counts = count_passes(monkeypatch)
    report = profile.verify_stores(root, telemetry, audit, "r1")
    assert report.ok, [i for i in report.findings if not i.ok]
    assert counts == {"telemetry_full": 1, "audit_walks": 1, "audit_iters": 0}


def test_a_scan_holds_what_the_separate_questions_would_have_asked(tmp_path):
    root, telemetry, audit, _anchors, _profile = run(tmp_path)
    scan = scan_ledgers(telemetry, audit, "r1")
    assert scan.intact and scan.hashes() == run_hashes(telemetry, audit, "r1")
    wanted = {"telemetry_sequences": (3, 12), "audit_sequences": (1, 12)}
    assert scan.run_state((3, 12), (1, 12)) == inspect_run(telemetry, audit, "r1", **wanted)
    assert scan.telemetry.sequence == 12 and [s for s, _ in scan.telemetry.times] == list(
        range(1, 13)
    )
    absent = scan.run_state((99,), ())
    assert absent.telemetry.hashes == {} and absent.telemetry.sequence == 12


def test_a_broken_chain_is_reported_as_inspect_run_reports_it(tmp_path):
    root, telemetry, audit, _anchors, _profile = run(tmp_path)
    edit_middle(telemetry)
    reopened = TelemetryStore(root)
    scan = scan_ledgers(reopened, audit, "r1")
    assert not scan.intact and scan.telemetry.failure.sequence == 5
    assert (
        scan.run_state((3,), (3,)).telemetry
        == inspect_run(
            reopened, audit, "r1", telemetry_sequences=(3,), audit_sequences=(3,)
        ).telemetry
    )


def test_the_observer_sees_each_record_in_order_and_an_incremental_walk_only_the_new_ones(tmp_path):
    root, telemetry, audit, _anchors, _profile = run(tmp_path)
    seen, entries = [], []
    assert telemetry.chain_break("r1", observe=lambda event: seen.append(event.sequence)) is None
    assert audit.chain_break("r1", observe=lambda entry: entries.append(entry.sequence)) is None
    assert seen == entries == list(range(1, 13))
    grow(telemetry, audit, 13)
    fresh, fresh_entries = [], []
    telemetry.chain_break("r1", incremental=True, observe=lambda e: fresh.append(e.sequence))
    audit.chain_break("r1", incremental=True, observe=lambda e: fresh_entries.append(e.sequence))
    assert fresh == [13] and fresh_entries == [13]
