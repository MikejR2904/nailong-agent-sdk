# Copyright (c) 2026 David Michael Indraputra

"""Write telemetry events on a thread of their own, many to a commit, so the caller does not wait.

Appending one event is a database transaction made durable on disk, a few milliseconds each. A
program that records every model call and tool call, and that runs on an event loop, stalls the
loop for that long, twice a call. This hands each event to a queue and returns; one writer thread
takes what has accumulated and stores it with ``append_many``, one commit for the batch.

What it costs is a window: an event that has been handed over and not yet stored is lost if the
process dies in that window. ``flush`` waits for everything handed over so far, ``close`` flushes
and stops the thread, and one is registered to run when the interpreter exits normally. Events
reach the ledger in the order they were handed over. A batch the store refuses is retried one
event at a time, so one bad event costs only itself.
"""

from __future__ import annotations

import atexit
import queue
import threading
import weakref
from collections.abc import Callable, Sequence
from typing import Protocol

from .telemetry_models import TelemetryEvent

DEFAULT_QUEUE_SIZE = 10_000
DEFAULT_BATCH = 200
DEFAULT_LINGER_SECONDS = 0.02


class EventStore(Protocol):
    def append(self, event: TelemetryEvent) -> TelemetryEvent: ...

    def append_many(self, events: Sequence[TelemetryEvent]) -> list[TelemetryEvent]: ...


class _Marker:
    def __init__(self) -> None:
        self.done = threading.Event()


class BackgroundAppender:
    """A queue and a writer thread in front of a telemetry store."""

    def __init__(
        self,
        store: EventStore,
        *,
        queue_size: int = DEFAULT_QUEUE_SIZE,
        max_batch: int = DEFAULT_BATCH,
        linger_seconds: float = DEFAULT_LINGER_SECONDS,
        on_failure: Callable[[str], None] | None = None,
    ) -> None:
        if queue_size < 1 or max_batch < 1 or linger_seconds < 0:
            raise ValueError(
                "queue_size and max_batch must be at least 1 and linger_seconds not negative, "
                f"got {queue_size}, {max_batch} and {linger_seconds}."
            )
        self._store = store
        self._queue: queue.Queue[TelemetryEvent | _Marker | None] = queue.Queue(queue_size)
        self._max_batch = max_batch
        self._linger = linger_seconds
        self._on_failure = on_failure
        self._closed = False
        self._lock = threading.Lock()
        self.written = 0
        self.batches = 0
        self.failures: list[str] = []
        self._thread = threading.Thread(target=self._run, name="telemetry-appender", daemon=True)
        self._thread.start()
        atexit.register(_close_if_alive, weakref.ref(self))

    def submit(self, event: TelemetryEvent) -> None:
        """Hand an event over; it blocks only when the queue is full."""

        if self._closed:
            raise RuntimeError("The appender is closed, so it takes no more events.")
        self._queue.put(event)

    def flush(self, timeout: float | None = None) -> bool:
        """Wait until every event handed over before this call is stored; False on timeout."""

        if self._closed or not self._thread.is_alive():
            return True
        marker = _Marker()
        self._queue.put(marker)
        return marker.done.wait(timeout)

    def close(self, timeout: float | None = None) -> None:
        """Store what is queued and stop the thread; repeated calls are safe."""

        with self._lock:
            if self._closed:
                return
            self._closed = True
        self._queue.put(None)
        self._thread.join(timeout)

    def __enter__(self) -> BackgroundAppender:
        return self

    def __exit__(self, *details: object) -> None:
        self.close()

    def _run(self) -> None:
        stopping = False
        while not stopping:
            first = self._queue.get()
            batch: list[TelemetryEvent] = []
            markers: list[_Marker] = []
            stopping = self._take(first, batch, markers)
            while not stopping and len(batch) < self._max_batch and not markers:
                try:
                    item = (
                        self._queue.get(timeout=self._linger)
                        if self._linger
                        else (self._queue.get_nowait())
                    )
                except queue.Empty:
                    break
                stopping = self._take(item, batch, markers)
            self._store_batch(batch)
            for marker in markers:
                marker.done.set()
        self._release_waiters()

    @staticmethod
    def _take(
        item: TelemetryEvent | _Marker | None, batch: list[TelemetryEvent], markers: list[_Marker]
    ) -> bool:
        if item is None:
            return True
        if isinstance(item, _Marker):
            markers.append(item)
        else:
            batch.append(item)
        return False

    def _store_batch(self, batch: list[TelemetryEvent]) -> None:
        if not batch:
            return
        try:
            self._store.append_many(batch)
            self.written += len(batch)
            self.batches += 1
            return
        except Exception as error:
            self._fail(f"batch of {len(batch)}: {type(error).__name__}: {error}")
        for event in batch:
            try:
                self._store.append(event)
                self.written += 1
            except Exception as error:
                self._fail(f"{event.event_type}: {type(error).__name__}: {error}")

    def _fail(self, message: str) -> None:
        self.failures.append(message)
        if self._on_failure is not None:
            try:
                self._on_failure(message)
            except Exception:
                pass

    def _release_waiters(self) -> None:
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                return
            if isinstance(item, _Marker):
                item.done.set()


def _close_if_alive(reference: weakref.ReferenceType[BackgroundAppender]) -> None:
    appender = reference()
    if appender is not None:
        appender.close(timeout=10)
