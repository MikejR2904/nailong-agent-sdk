import pytest

from nailong_agent_sdk.observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from nailong_agent_sdk.observability.telemetry_store import (
    _EVENT_TYPE,
    TYPE_INDEX,
    TelemetryStore,
    _after_prefix,
)

TYPES = [
    "agent.step",
    "approval.granted",
    "approval.used",
    "approval.plan-approved",
    "approval.",
    "approval",
    "approva",
    "approval/x",
    "approvalz",
    "Approval.granted",
    "model.turn-recorded",
    "approval.é",
]


def filled(tmp_path, copies=6):
    store = TelemetryStore(tmp_path)
    context = TelemetryContext(run_id="r1", node_id="r1", task_id="r1")
    other = TelemetryContext(run_id="r2", node_id="r2", task_id="r2")
    actor = TelemetryActor(kind="test", identifier="test")
    events = []
    for copy in range(copies):
        for index, kind in enumerate(TYPES):
            for where in (context, other):
                events.append(
                    store.build_event(
                        kind,
                        where,
                        actor=actor,
                        authority=TelemetryAuthority.DETERMINISTIC,
                        status="ok",
                        payload={"n": copy * 100 + index},
                    )
                )
    store.append_many(events)
    return store


def page(store, **fields):
    found, after = [], 0
    while rows := store.list_events("r1", limit=7, after_sequence=after, **fields):
        found.extend(rows)
        after = rows[-1].sequence
    return found


def test_the_planner_uses_the_index_for_a_typed_page_and_for_a_prefix_page(tmp_path):
    store = filled(tmp_path)
    for conditions in (
        f" AND {_EVENT_TYPE} IN (?, ?)",
        f" AND {_EVENT_TYPE} >= ? AND {_EVENT_TYPE} < ?",
    ):
        sql = store._events_query(conditions, indexed=True)
        values = ("r1", 0, None, None, "approval.granted", "approval.used", 10)
        plan = store._connection.execute(
            "EXPLAIN QUERY PLAN" + sql, values[: sql.count("?")]
        ).fetchall()
        assert any(TYPE_INDEX in row[-1] for row in plan), plan


def test_a_typed_page_is_the_same_with_the_index_and_without_it(tmp_path):
    store = filled(tmp_path)
    wanted = {"approval.granted", "approval.used", "nothing.here"}
    with_index = [e.sequence for e in page(store, event_types=wanted)]
    prefixed = [e.sequence for e in page(store, event_type_prefix="approval.")]
    store._connection.execute(f"DROP INDEX {TYPE_INDEX}")
    assert [e.sequence for e in page(store, event_types=wanted)] == with_index
    assert [e.sequence for e in page(store, event_type_prefix="approval.")] == prefixed
    assert with_index and prefixed


def test_a_prefix_matches_exactly_the_types_that_start_with_it(tmp_path):
    store = filled(tmp_path)
    for prefix in ("approval.", "approval", "approva", "appro", "model", "zzz", "approval/", ""):
        expected = [e.sequence for e in page(store) if e.event_type.startswith(prefix)]
        found = [e.sequence for e in page(store, event_type_prefix=prefix or None)]
        assert found == expected, prefix
    assert _after_prefix("approval.") == "approval/"
    assert _after_prefix("ab￿") > "ab￿￿"[:3]


def test_a_database_made_before_the_index_still_answers_and_gets_it_on_the_next_open(tmp_path):
    store = filled(tmp_path)
    expected = [e.sequence for e in page(store, event_type_prefix="approval.")]
    store._connection.execute(f"DROP INDEX {TYPE_INDEX}")
    store.close()
    reader = TelemetryStore(tmp_path, read_only=True)
    assert [e.sequence for e in page(reader, event_type_prefix="approval.")] == expected
    reader.close()
    reopened = TelemetryStore(tmp_path)
    names = {row[0] for row in reopened._connection.execute("select name from sqlite_master")}
    assert TYPE_INDEX in names
    assert [e.sequence for e in page(reopened, event_type_prefix="approval.")] == expected


def test_an_unrelated_database_error_is_not_swallowed_by_the_fallback(tmp_path):
    store = filled(tmp_path)
    with pytest.raises(ValueError, match="page size"):
        store.list_events("r1", limit=5000, event_types={"agent.step"})


def corrupt(store, run_id="r1", sequence=3):
    store._connection.execute(
        "UPDATE events SET event_json = ? WHERE run_id = ? AND sequence = ?",
        ("{not json", run_id, sequence),
    )


def test_a_damaged_event_does_not_stop_the_ledger_being_written_or_reopened(tmp_path):
    store = filled(tmp_path)
    corrupt(store)
    store.append(
        store.build_event(
            "agent.step",
            TelemetryContext(run_id="r1", node_id="r1", task_id="r1"),
            actor=TelemetryActor(kind="test", identifier="test"),
            authority=TelemetryAuthority.DETERMINISTIC,
            status="ok",
        )
    )
    store.close()
    reopened = TelemetryStore(tmp_path)
    assert reopened.run_snapshot_sequence("r1") > 3


def test_a_typed_query_over_a_run_with_a_damaged_event_fails_instead_of_skipping_it(tmp_path):
    import sqlite3

    store = filled(tmp_path)
    corrupt(store)
    with pytest.raises(sqlite3.OperationalError, match="malformed JSON"):
        page(store, event_types={"approval.granted"})
    with pytest.raises(sqlite3.OperationalError, match="malformed JSON"):
        page(store, event_type_prefix="approval.")
    other = [e.sequence for e in store.list_events("r2", limit=50, event_types={"approval.used"})]
    assert other


def test_the_damaged_event_is_still_reported_when_the_database_has_no_index(tmp_path):
    import sqlite3

    store = filled(tmp_path)
    corrupt(store)
    store._connection.execute(f"DROP INDEX {TYPE_INDEX}")
    store._connection.execute("DROP INDEX events_unreadable")
    with pytest.raises(sqlite3.OperationalError, match="malformed JSON"):
        page(store, event_types={"approval.granted"})


def test_the_partial_index_of_damaged_events_is_empty_on_a_sound_ledger(tmp_path):
    store = filled(tmp_path)
    plan = store._connection.execute(
        "EXPLAIN QUERY PLAN SELECT 1 FROM events INDEXED BY events_unreadable "
        "WHERE run_id = ? AND NOT json_valid(event_json) LIMIT 1",
        ("r1",),
    ).fetchall()
    assert any("events_unreadable" in row[-1] for row in plan)
    assert store._connection.execute(
        "SELECT count(*) FROM events WHERE NOT json_valid(event_json)"
    ).fetchone() == (0,)
