import json
import sqlite3

import pytest

from nailong_agent_sdk.observability import audit_log, telemetry_store
from nailong_agent_sdk.observability.audit_log import AuditTranscriptStore
from nailong_agent_sdk.observability.run_checkpoints import (
    CheckpointVerdict,
    checkpoint_path,
    export_run_head_checkpoint,
    verify_run_head_checkpoints,
)
from nailong_agent_sdk.observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore
from tests.observability.test_run_checkpoints import (
    RUN_ID,
    SIGNER,
    append_telemetry,
    rewrite_audit,
    rewrite_telemetry,
    truncate_audit,
    truncate_telemetry,
)


@pytest.fixture
def stores(tmp_path):
    root = tmp_path / "run"
    telemetry, audit = TelemetryStore(root), AuditTranscriptStore(root)
    for _ in range(40):
        append_telemetry(telemetry)
        audit.append(RUN_ID, "step", {"n": 1})
    yield root, telemetry, audit, tmp_path / "elsewhere"
    telemetry.close()
    audit.close()


def counting(monkeypatch, module, name):
    calls = []
    original = getattr(module, name)

    def wrapper(item):
        calls.append(item.sequence)
        return original(item)

    monkeypatch.setattr(module, name, wrapper)
    return calls


def test_a_second_incremental_check_hashes_only_what_was_appended(stores, monkeypatch):
    _root, telemetry, audit, _ = stores
    assert telemetry.chain_break(RUN_ID, incremental=True) is None
    assert audit.chain_break(RUN_ID, incremental=True) is None
    for _ in range(3):
        append_telemetry(telemetry)
        audit.append(RUN_ID, "step", {"n": 2})
    seen_telemetry = counting(monkeypatch, telemetry_store, "event_hash")
    seen_audit = counting(monkeypatch, audit_log, "audit_entry_hash")
    assert telemetry.chain_break(RUN_ID, incremental=True) is None
    assert audit.chain_break(RUN_ID, incremental=True) is None
    assert len(seen_telemetry) == 3 and len(seen_audit) == 3
    assert telemetry.verified_prefix(RUN_ID)[0] == 43
    assert audit.verified_prefix(RUN_ID)[0] == 43


def test_the_default_check_still_hashes_everything(stores, monkeypatch):
    _root, telemetry, audit, _ = stores
    telemetry.chain_break(RUN_ID, incremental=True)
    seen = counting(monkeypatch, telemetry_store, "event_hash")
    assert telemetry.chain_break(RUN_ID) is None
    assert len(seen) == 40


def test_a_rewrite_after_the_verified_point_is_found_by_the_link_to_it(stores):
    _root, telemetry, audit, _ = stores
    telemetry.chain_break(RUN_ID, incremental=True)
    append_telemetry(telemetry)
    rewrite_telemetry(telemetry, 20, lambda payload: payload.update(forged=True))
    failure = telemetry.chain_break(RUN_ID, incremental=True)
    assert (
        failure is not None
        and failure.kind == "previous-hash-mismatch"
        and "replaced" in failure.message
    )
    assert telemetry.verified_prefix(RUN_ID) is None


def test_truncation_below_the_verified_point_is_found(stores):
    _root, telemetry, audit, _ = stores
    telemetry.chain_break(RUN_ID, incremental=True)
    truncate_telemetry(telemetry, 10)
    failure = telemetry.chain_break(RUN_ID, incremental=True)
    assert failure is not None and "removed" in failure.message


def test_audit_truncation_and_rewrite_below_the_verified_point_are_found(stores):
    root, _telemetry, audit, _ = stores
    audit.chain_break(RUN_ID, incremental=True)
    truncate_audit(audit, root, 15)
    failure = audit.chain_break(RUN_ID, incremental=True)
    assert failure is not None and "removed" in failure.message


def test_an_audit_rewrite_after_the_verified_point_is_found(stores):
    root, _telemetry, audit, _ = stores
    audit.chain_break(RUN_ID, incremental=True)
    audit.append(RUN_ID, "step", {"n": 3})
    rewrite_audit(audit, root, 5, lambda payload: payload.update(forged=True))
    failure = audit.chain_break(RUN_ID, incremental=True)
    assert failure is not None
    assert failure.kind == "previous-hash-mismatch"


def test_a_change_inside_the_verified_prefix_is_only_found_by_the_full_check(stores):
    import sqlite3

    _root, telemetry, _audit, _ = stores
    telemetry.chain_break(RUN_ID, incremental=True)
    connection = sqlite3.connect(telemetry.database_path)
    connection.execute(
        "UPDATE events SET event_json = replace(event_json, 'after-the-fact', 'edited') "
        "WHERE run_id = ? AND sequence = 5",
        (RUN_ID,),
    )
    connection.commit()
    connection.close()
    assert telemetry.chain_break(RUN_ID, incremental=True) is None
    failure = telemetry.chain_break(RUN_ID)
    assert failure is not None and failure.sequence == 5


def test_incremental_checkpoints_verify_in_full(stores, monkeypatch):
    root, telemetry, audit, elsewhere = stores
    export_run_head_checkpoint(telemetry, audit, RUN_ID, SIGNER, elsewhere, incremental=True)
    for _ in range(4):
        append_telemetry(telemetry)
        audit.append(RUN_ID, "step", {"n": 4})
    seen = counting(monkeypatch, telemetry_store, "event_hash")
    second = export_run_head_checkpoint(
        telemetry, audit, RUN_ID, SIGNER, elsewhere, incremental=True
    )
    assert len(seen) == 4 and second.telemetry_sequence == 44
    report = verify_run_head_checkpoints(
        telemetry, audit, RUN_ID, checkpoint_path(elsewhere, RUN_ID), SIGNER
    )
    assert report.verdict is CheckpointVerdict.MATCHES


def test_an_incremental_export_still_refuses_a_run_cut_below_its_checkpoint(stores):
    from nailong_agent_sdk.foundations.errors import AgentSdkError

    root, telemetry, audit, elsewhere = stores
    export_run_head_checkpoint(telemetry, audit, RUN_ID, SIGNER, elsewhere, incremental=True)
    truncate_telemetry(telemetry, 10)
    with pytest.raises(AgentSdkError) as caught:
        export_run_head_checkpoint(telemetry, audit, RUN_ID, SIGNER, elsewhere, incremental=True)
    assert caught.value.code in {"RUN_CHECKPOINT_MISMATCH", "RUN_CHECKPOINT_CHAIN_BROKEN"}


def test_the_payload_of_an_event_is_stored_once(stores):
    _root, telemetry, _audit, _ = stores
    telemetry.emit(
        "agent.measured",
        TelemetryContext(run_id="other"),
        actor=TelemetryActor(kind="system", identifier="test"),
        authority=TelemetryAuthority.DETERMINISTIC,
        status="ok",
        payload={"size": 7},
    )
    connection = sqlite3.connect(telemetry.database_path)
    rows = connection.execute(
        "select payload_json, event_json from events where run_id = 'other'"
    ).fetchall()
    connection.close()
    assert [payload for payload, _ in rows] == ["{}"]
    assert json.loads(rows[0][1])["payload"] == {"size": 7}
    assert telemetry.list_events("other")[0].payload == {"size": 7}
