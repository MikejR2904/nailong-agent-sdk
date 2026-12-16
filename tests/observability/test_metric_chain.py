import json
import sqlite3

import pytest

from nailong_agent_sdk.observability.metric_chain import (
    METRICS_COMMITTED_EVENT,
    MetricChainVerdict,
    metric_hash,
)
from nailong_agent_sdk.observability.metrics import (
    record_metric_value,
    register_standard_metric_definitions,
)
from nailong_agent_sdk.observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore

V = MetricChainVerdict
CONTEXT = TelemetryContext(run_id="run-1", trace_id="a" * 32, span_id="b" * 16)
METRIC = "agent.tool_call_attempt_count"


def new_store(tmp_path, observations=3, commit=True):
    store = TelemetryStore(tmp_path)
    store.emit(
        "demo.start",
        CONTEXT,
        actor=TelemetryActor(kind="system", identifier="t", role="runtime"),
        authority=TelemetryAuthority.DETERMINISTIC,
        status="ok",
    )
    register_standard_metric_definitions(store)
    for index in range(observations):
        record_metric_value(store, CONTEXT, METRIC, float(index + 1), "count")
    if commit:
        store.commit_metrics("run-1")
    return store


def database(tmp_path):
    return sqlite3.connect(tmp_path / ".agent-telemetry" / "telemetry.sqlite3")


def edit(tmp_path, sql, *parameters):
    connection = database(tmp_path)
    connection.execute(sql, parameters)
    connection.commit()
    connection.close()


def verdict(tmp_path):
    store = TelemetryStore(tmp_path)
    try:
        return store.verify_metrics("run-1")
    finally:
        store.close()


def test_observations_are_numbered_and_each_names_the_one_before(tmp_path):
    store = new_store(tmp_path)
    rows, legacy = store.metric_chain_rows("run-1")
    assert legacy == 0 and [row.sequence for row in rows] == [1, 2, 3]
    assert rows[0].previous_hash is None and rows[1].previous_hash == rows[0].integrity_hash
    expected = metric_hash(
        "run-1",
        2,
        rows[0].integrity_hash,
        rows[1].definition_sha256,
        json.loads(rows[1].observation_json),
    )
    assert rows[1].integrity_hash == expected
    assert store.verify_metrics("run-1").verdict is V.MATCHES
    store.close()


def test_the_head_is_committed_to_the_ledger_once_per_head(tmp_path):
    store = new_store(tmp_path)
    assert store.commit_metrics("run-1") is None
    committed = [e for e in store.iter_events("run-1") if e.event_type == METRICS_COMMITTED_EVENT]
    assert len(committed) == 1 and committed[0].payload["sequence"] == 3
    assert committed[0].context.trace_id == "a" * 32
    record_metric_value(store, CONTEXT, METRIC, 9.0, "count")
    assert store.verify_metrics("run-1").verdict is V.ADVANCED
    assert store.commit_metrics("run-1") is not None
    assert store.verify_metrics("run-1").verdict is V.MATCHES
    assert store.chain_break("run-1") is None
    store.close()


def test_a_run_with_no_metrics_commits_nothing_and_verifies(tmp_path):
    store = new_store(tmp_path, observations=0, commit=False)
    assert store.commit_metrics("run-1") is None
    assert store.verify_metrics("run-1").verdict is V.NO_METRICS
    store.close()


def test_chained_metrics_that_were_never_committed_are_not_protected(tmp_path):
    store = new_store(tmp_path, commit=False)
    result = store.verify_metrics("run-1")
    assert result.verdict is V.NOT_COMMITTED and not result.ok
    store.close()


def test_an_edited_value_is_found(tmp_path):
    new_store(tmp_path).close()
    connection = database(tmp_path)
    observation = json.loads(
        connection.execute(
            "SELECT observation_json FROM metric_observations WHERE sequence = 2"
        ).fetchone()[0]
    )
    observation["value"] = 99.0
    connection.execute(
        "UPDATE metric_observations SET observation_json = ?, value = 99 WHERE sequence = 2",
        (json.dumps(observation),),
    )
    connection.commit()
    connection.close()
    result = verdict(tmp_path)
    assert result.verdict is V.CHAIN_BROKEN and "Observation 2 was edited" in result.detail


def test_a_removed_middle_observation_is_found(tmp_path):
    new_store(tmp_path).close()
    edit(tmp_path, "DELETE FROM metric_observations WHERE sequence = 2")
    result = verdict(tmp_path)
    assert result.verdict is V.CHAIN_BROKEN and "Observation 2 is missing" in result.detail


def test_removed_tail_observations_are_found_by_the_ledger_commit(tmp_path):
    new_store(tmp_path).close()
    edit(tmp_path, "DELETE FROM metric_observations WHERE sequence = 3")
    result = verdict(tmp_path)
    assert result.verdict is V.TRUNCATED and result.committed == 3 and result.observations == 2


def test_removing_every_observation_is_found(tmp_path):
    new_store(tmp_path).close()
    edit(tmp_path, "DELETE FROM metric_observations")
    result = verdict(tmp_path)
    assert result.verdict is V.TRUNCATED and "none remain" in result.detail


def test_a_rewritten_chain_that_hashes_consistently_still_disagrees_with_the_ledger(tmp_path):
    new_store(tmp_path).close()
    connection = database(tmp_path)
    rows = connection.execute(
        "SELECT sequence, observation_json, definition_sha256 "
        "FROM metric_observations ORDER BY sequence"
    ).fetchall()
    previous = None
    for sequence, text, definition in rows:
        observation = json.loads(text)
        if sequence == 3:
            observation["value"] = 1000.0
        digest = metric_hash("run-1", sequence, previous, definition, observation)
        connection.execute(
            "UPDATE metric_observations SET observation_json = ?, previous_hash = ?, "
            "integrity_hash = ? WHERE sequence = ?",
            (json.dumps(observation), previous, digest, sequence),
        )
        previous = digest
    connection.commit()
    connection.close()
    result = verdict(tmp_path)
    assert result.verdict is V.DIVERGED and "Observation 3" in result.detail


def test_a_run_from_before_metrics_were_chained_is_reported_as_legacy_not_intact(tmp_path):
    store = new_store(tmp_path, observations=0, commit=False)
    store.close()
    connection = database(tmp_path)
    connection.execute(
        "INSERT INTO metric_observations (observation_id, metric_id, run_id, value, unit, "
        "availability, context_json, observed_at_utc, observation_json) "
        "VALUES ('o1', ?, 'run-1', 1, 'count', 'available', '{}', '2026-01-01T00:00:00+00:00', ?)",
        (METRIC, json.dumps({"run_id": "run-1"})),
    )
    connection.commit()
    connection.close()
    result = verdict(tmp_path)
    assert result.verdict is V.LEGACY and result.legacy_unchained == 1 and not result.ok


def test_a_database_made_before_the_chain_gains_the_columns_when_opened(tmp_path):
    root = tmp_path / ".agent-telemetry"
    root.mkdir()
    connection = sqlite3.connect(root / "telemetry.sqlite3")
    connection.executescript(
        "CREATE TABLE metric_observations (observation_id TEXT PRIMARY KEY, "
        "metric_id TEXT NOT NULL, run_id TEXT NOT NULL, value REAL, unit TEXT NOT NULL, "
        "availability TEXT NOT NULL, unavailable_reason TEXT, source_event_id TEXT, "
        "source_artifact_id TEXT, parser_version TEXT, context_json TEXT NOT NULL, "
        "observed_at_utc TEXT NOT NULL, observation_json TEXT NOT NULL);"
    )
    connection.commit()
    connection.close()
    store = TelemetryStore(tmp_path)
    register_standard_metric_definitions(store)
    record_metric_value(store, CONTEXT, METRIC, 1.0, "count")
    assert [row.sequence for row in store.metric_chain_rows("run-1")[0]] == [1]
    store.close()


def test_a_changed_definition_is_listed_but_does_not_break_the_chain(tmp_path):
    store = new_store(tmp_path)
    definition = next(d for d in store.list_metric_definitions() if d.metric_id == METRIC)
    store.register_metric_definition(definition.model_copy(update={"formula": "changed later"}))
    result = store.verify_metrics("run-1")
    assert result.verdict is V.MATCHES and result.definitions_changed == [METRIC]
    store.close()


def test_an_unreadable_ledger_makes_the_check_say_so_instead_of_raising(tmp_path):
    new_store(tmp_path).close()
    edit(tmp_path, "UPDATE events SET event_json = substr(event_json, 1, 20)")
    result = verdict(tmp_path)
    assert result.verdict is V.UNVERIFIABLE and not result.ok


def test_the_run_report_carries_the_metric_verdict_beside_the_event_chain(tmp_path):
    store = new_store(tmp_path)
    report = store.create_run_report("run-1")
    assert report["schema_version"] == "run-report-v3"
    assert report["integrity_chain_valid"] is True
    assert report["metrics_integrity"]["verdict"] == "matches"
    store.close()
    edit(tmp_path, "DELETE FROM metric_observations")
    reopened = TelemetryStore(tmp_path)
    again = reopened.create_run_report("run-1")
    assert again["integrity_chain_valid"] is True
    assert again["metrics_integrity"]["verdict"] == "truncated"
    reopened.close()


@pytest.mark.parametrize("count", [1, 5])
def test_a_commit_covers_every_observation_up_to_it(tmp_path, count):
    store = new_store(tmp_path, observations=count)
    result = store.verify_metrics("run-1")
    assert result.committed == count == result.observations
    store.close()
