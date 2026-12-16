import threading
import time

import pytest

pytest.importorskip("langchain_core")
pytest.importorskip("langgraph")

from langchain_core.language_models.fake_chat_models import FakeListChatModel  # noqa: E402

from nailong_agent_sdk.integrations import FrameworkObserver  # noqa: E402
from nailong_agent_sdk.observability.telemetry_store import TelemetryStore  # noqa: E402
from tests.integrations.test_observer import RUN, add, graph_of  # noqa: E402


def summary(store):
    return [
        (
            e.event_type,
            e.payload.get("kind"),
            e.payload.get("name"),
            e.payload.get("langgraph_node"),
        )
        for e in store.iter_events(RUN)
    ]


def hold_the_writer(monkeypatch):
    release = threading.Event()
    original = TelemetryStore.append_many

    def slow(self, events):
        release.wait(10)
        return original(self, events)

    monkeypatch.setattr(TelemetryStore, "append_many", slow)
    return release


def test_a_callback_returns_before_its_events_are_stored_and_they_arrive_in_order(
    tmp_path, monkeypatch
):
    store = TelemetryStore(tmp_path)
    release = hold_the_writer(monkeypatch)
    observer = FrameworkObserver(store, RUN, background=True)
    assert add.invoke({"x": 2, "y": 3}, config={"callbacks": [observer.callback_handler()]}) == 5
    assert observer.recorded == 2 and observer.written == 0
    assert store.run_snapshot_sequence(RUN) == 0
    release.set()
    assert observer.flush(5) and observer.written == 2
    assert [e.event_type for e in store.iter_events(RUN)] == [
        "framework.started",
        "framework.completed",
    ]
    assert store.chain_break(RUN) is None and observer.failures == []
    observer.close()


def test_a_background_run_writes_the_same_ledger_as_a_synchronous_one(tmp_path):
    sync_store, background_store = TelemetryStore(tmp_path / "a"), TelemetryStore(tmp_path / "b")
    sync = FrameworkObserver(sync_store, RUN)
    graph_of(FakeListChatModel(responses=["same words"])).invoke(
        {"text": "go"}, config={"callbacks": [sync.callback_handler()]}
    )
    with FrameworkObserver(background_store, RUN, background=True) as background:
        graph_of(FakeListChatModel(responses=["same words"])).invoke(
            {"text": "go"}, config={"callbacks": [background.callback_handler()]}
        )
    assert summary(background_store) == summary(sync_store)
    assert background.written == sync.written and background_store.chain_break(RUN) is None


def test_an_observer_that_was_closed_records_nothing_more_and_never_raises_into_the_app(tmp_path):
    store = TelemetryStore(tmp_path)
    observer = FrameworkObserver(store, RUN, background=True)
    handler = observer.callback_handler()
    add.invoke({"x": 1, "y": 1}, config={"callbacks": [handler]})
    observer.close()
    assert store.run_snapshot_sequence(RUN) == 2
    assert add.invoke({"x": 1, "y": 2}, config={"callbacks": [handler]}) == 3
    assert store.run_snapshot_sequence(RUN) == 2
    assert observer.failures and all("closed" in item for item in observer.failures)


def test_handing_events_over_costs_a_fraction_of_writing_them(tmp_path):
    calls = 60
    started = time.perf_counter()
    sync = FrameworkObserver(TelemetryStore(tmp_path / "a"), RUN)
    for _ in range(calls):
        add.invoke({"x": 1, "y": 2}, config={"callbacks": [sync.callback_handler()]})
    sync_seconds = time.perf_counter() - started
    background = FrameworkObserver(TelemetryStore(tmp_path / "b"), RUN, background=True)
    handler = background.callback_handler()
    started = time.perf_counter()
    for _ in range(calls):
        add.invoke({"x": 1, "y": 2}, config={"callbacks": [handler]})
    handed_over = time.perf_counter() - started
    assert background.flush(10) and background.written == 2 * calls
    background.close()
    assert handed_over < sync_seconds / 2
