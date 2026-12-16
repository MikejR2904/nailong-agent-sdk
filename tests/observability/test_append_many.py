import threading

import pytest

from nailong_agent_sdk.foundations.errors import AgentSdkError
from nailong_agent_sdk.observability.background_appender import BackgroundAppender
from nailong_agent_sdk.observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore

ACTOR = TelemetryActor(kind="test", identifier="test")


def made(store, run_id, index):
    return store.build_event(
        "agent.step",
        TelemetryContext(run_id=run_id, node_id=run_id, task_id=run_id),
        actor=ACTOR,
        authority=TelemetryAuthority.DETERMINISTIC,
        status="ok",
        payload={"i": index},
    )


def commits(store):
    seen = []
    store._connection.set_trace_callback(lambda statement: seen.append(statement.strip().upper()))
    return seen


def test_a_batch_stores_what_one_at_a_time_would_have_stored(tmp_path):
    single, batch = TelemetryStore(tmp_path / "a"), TelemetryStore(tmp_path / "b")
    events = [made(single, "r1" if index % 3 else "r2", index) for index in range(30)]
    for event in events:
        single.append(event.model_copy(deep=True))
    stored = batch.append_many([event.model_copy(deep=True) for event in events])
    assert len(stored) == 30
    for run in ("r1", "r2"):
        left = [(e.sequence, e.integrity_hash) for e in single.iter_events(run)]
        right = [(e.sequence, e.integrity_hash) for e in batch.iter_events(run)]
        assert left == right and batch.chain_break(run) is None


def test_a_batch_chains_from_what_the_run_already_holds_and_uses_one_commit(tmp_path):
    store = TelemetryStore(tmp_path)
    store.append(made(store, "r1", 0))
    statements = commits(store)
    stored = store.append_many([made(store, "r1", index) for index in range(1, 41)])
    assert [item.sequence for item in stored] == list(range(2, 42))
    assert sum(item.startswith("COMMIT") for item in statements) == 1
    assert store.chain_break("r1") is None and store.run_snapshot_sequence("r1") == 41


def test_an_empty_batch_stores_nothing(tmp_path):
    assert TelemetryStore(tmp_path).append_many([]) == []


def test_a_fenced_run_refuses_the_whole_batch_and_none_of_it_is_kept(tmp_path):
    store = TelemetryStore(tmp_path)
    store.append(made(store, "open", 0))
    store.fence.begin("held", holder="test")
    with pytest.raises(AgentSdkError):
        store.append_many([made(store, "open", 1), made(store, "held", 2), made(store, "open", 3)])
    assert [e.sequence for e in store.iter_events("open")] == [1]


def test_listeners_hear_each_event_after_the_commit_in_order(tmp_path):
    store = TelemetryStore(tmp_path)
    heard = []
    store.add_append_listener(lambda event: heard.append(event.sequence))
    store.append_many([made(store, "r1", index) for index in range(5)])
    assert heard == [1, 2, 3, 4, 5]


def blocked(monkeypatch):
    release = threading.Event()
    original = TelemetryStore.append_many

    def slow(self, events):
        release.wait(5)
        return original(self, events)

    monkeypatch.setattr(TelemetryStore, "append_many", slow)
    return release


def test_the_appender_returns_at_once_and_stores_in_order_in_few_commits(tmp_path, monkeypatch):
    store = TelemetryStore(tmp_path)
    release = blocked(monkeypatch)
    appender = BackgroundAppender(store, max_batch=100, linger_seconds=0.05)
    for index in range(60):
        appender.submit(made(store, "r1", index))
    assert store.run_snapshot_sequence("r1") == 0
    release.set()
    assert appender.flush(5)
    assert [e.payload["i"] for e in store.iter_events("r1")] == list(range(60))
    assert appender.written == 60 and appender.batches < 20 and store.chain_break("r1") is None
    appender.close()


def test_a_flush_waits_for_everything_handed_over_before_it(tmp_path):
    store = TelemetryStore(tmp_path)
    with BackgroundAppender(store) as appender:
        for index in range(25):
            appender.submit(made(store, "r1", index))
        assert appender.flush(5)
        assert store.run_snapshot_sequence("r1") == 25
        appender.submit(made(store, "r1", 99))
    assert store.run_snapshot_sequence("r1") == 26


def test_one_event_the_store_refuses_costs_only_itself(tmp_path):
    store = TelemetryStore(tmp_path)
    store.fence.wait_seconds = 0.05
    store.fence.begin("held", holder="test")
    seen = []
    appender = BackgroundAppender(store, on_failure=seen.append, linger_seconds=0.2)
    for event in (made(store, "r1", 1), made(store, "held", 2), made(store, "r1", 3)):
        appender.submit(event)
    assert appender.flush(5)
    appender.close()
    assert [e.payload["i"] for e in store.iter_events("r1")] == [1, 3]
    assert appender.written == 2 and len(appender.failures) == 2 and seen == appender.failures
    assert "held" in appender.failures[-1] or "fence" in appender.failures[-1].lower()


def test_a_closed_appender_refuses_more_and_close_is_safe_to_repeat(tmp_path):
    store = TelemetryStore(tmp_path)
    appender = BackgroundAppender(store)
    appender.close()
    appender.close()
    assert appender.flush(1)
    with pytest.raises(RuntimeError, match="closed"):
        appender.submit(made(store, "r1", 1))


def test_bad_limits_are_refused_by_name(tmp_path):
    with pytest.raises(ValueError, match="queue_size and max_batch"):
        BackgroundAppender(TelemetryStore(tmp_path), max_batch=0)
