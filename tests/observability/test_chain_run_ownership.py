import sqlite3

from nailong_agent_sdk.observability.audit_log import AuditTranscriptStore
from nailong_agent_sdk.observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore


def emit(store, run_id, count=3):
    for number in range(count):
        store.emit(
            "step",
            TelemetryContext(run_id=run_id),
            actor=TelemetryActor(kind="system", identifier="x", role="runtime"),
            authority=TelemetryAuthority.DETERMINISTIC,
            status="ok",
            payload={"n": number},
        )


def relabel(store, source, target):
    database = sqlite3.connect(store.database_path)
    database.execute("UPDATE events SET run_id = ? WHERE run_id = ?", (target, source))
    database.commit()
    database.close()


def test_events_moved_to_another_run_id_break_the_chain_and_name_both_runs(tmp_path):
    store = TelemetryStore(tmp_path)
    emit(store, "real")
    relabel(store, "real", "fake")
    broken = store.chain_break("fake")
    assert broken is not None and broken.kind == "wrong-run" and broken.sequence == 1
    assert '"fake"' in broken.message and '"real"' in broken.message
    assert not store.verify_run_chain("fake")
    store.close()


def test_an_incremental_check_and_a_check_after_a_trusted_prefix_see_a_moved_event(tmp_path):
    store = TelemetryStore(tmp_path)
    emit(store, "real")
    head = store.hash_at("real", 2)
    relabel(store, "real", "fake")
    assert store.chain_break_from("fake", (2, head)).kind == "wrong-run"
    assert store.chain_break("fake", incremental=True).kind == "wrong-run"
    store.close()


def test_a_run_under_its_own_id_is_unaffected(tmp_path):
    store = TelemetryStore(tmp_path)
    emit(store, "real")
    assert store.chain_break("real") is None
    store.close()


def test_the_audit_store_lists_its_runs_even_when_a_first_line_is_damaged(tmp_path):
    store = AuditTranscriptStore(tmp_path)
    assert store.run_ids() == []
    for run_id in ("r1", "team/run 3", "r2"):
        store.append(run_id, "note", {"n": 1})
    store.close()
    damaged = next(tmp_path.rglob("r2.jsonl"))
    damaged.write_text("not json\n", encoding="utf-8")
    assert store.run_ids() == ["r1", "r2", "team/run 3"]
