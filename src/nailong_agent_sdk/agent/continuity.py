# Copyright (c) 2026 David Michael Indraputra

"""Records that make a gap in a run's ledger visible: a call written down before it runs, and a
beat written down while the run is alive.

A ledger shows what was recorded. Two things can still go missing without breaking its chain: the
record of a call that was about to run (the process died, or the entry was never written), and a
stretch of time in which nothing was written at all. The first is closed by writing the call's
name, the digest of its arguments and its id *before* the tool executes and its outcome after, so a
call with an intent and no outcome is one that may have had an effect. The second is closed by a
beat written every few seconds, so a long silence in the middle of a run is a finding and not an
absence.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from types import TracebackType
from typing import Any

from ..foundations.contracts import ToolDefinition, ToolExecutionResult
from ..foundations.errors import mask_known_keys
from ..foundations.hashing import canonical_hash
from ..tools.tools import ToolExecutor, ToolInvocationContext

DEFAULT_HEARTBEAT_SECONDS = 30.0
INTENT_EVENT = "tool.call-intended"
COMPLETED_EVENT = "tool.call-completed"
HEARTBEAT_EVENT = "run.heartbeat"
UNKNOWN_OUTCOME = "unknown"
_STOP_WAIT_SECONDS = 2.0

type PayloadSink = Callable[[str, str, dict[str, Any]], None]


def arguments_digest(arguments: dict[str, Any]) -> str:
    """The digest an intent records for a call's arguments and a journal entry is compared with."""

    return canonical_hash(mask_known_keys(arguments))


def result_digest(result: ToolExecutionResult) -> str:
    """The digest of a result as the journal stores it."""

    return canonical_hash(mask_known_keys(result.model_dump(mode="json")))


class WriteAheadExecutor:
    """A tool executor that writes each call down before running it and its outcome after.

    The intent holds the call id, the tool, the names of its arguments and their digest, and goes
    to the ledger before the wrapped executor is asked to run it; if recording fails the call does
    not run. The outcome holds the status and the digest of the result. A call that raised, timed
    out or was cancelled gave no result, so its outcome is ``unknown`` with the type of what stopped
    it: it may have had an effect. A call refused before it
    reaches an executor (a denial, an unknown tool) is never intended.
    """

    def __init__(self, inner: ToolExecutor, record: PayloadSink) -> None:
        self._inner = inner
        self._record = record

    async def execute(
        self, tool: ToolDefinition, context: ToolInvocationContext
    ) -> ToolExecutionResult:
        call = context.call
        self._record(
            INTENT_EVENT,
            "intended",
            {
                "tool_call_id": call.id,
                "tool": call.name,
                "iteration": context.iteration,
                "argument_names": sorted(call.arguments),
                "arguments_sha256": arguments_digest(call.arguments),
            },
        )
        try:
            result = await self._inner.execute(tool, context)
        except BaseException as error:
            self._record(
                COMPLETED_EVENT,
                UNKNOWN_OUTCOME,
                {
                    "tool_call_id": call.id,
                    "tool": call.name,
                    "result_status": UNKNOWN_OUTCOME,
                    "error_type": type(error).__name__,
                },
            )
            raise
        self._record(
            COMPLETED_EVENT,
            result.status,
            {
                "tool_call_id": call.id,
                "tool": call.name,
                "result_status": result.status,
                "result_sha256": result_digest(result),
            },
        )
        return result

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class Heartbeat:
    """A thread that records a beat every ``interval_seconds`` while a run is going.

    Each beat carries its number and the interval, so a verifier knows how often to expect one
    without being told. ``stop`` writes a last beat marked final, so the end of the beats is the
    run ending and not the recording stopping.
    """

    def __init__(self, record: PayloadSink, interval_seconds: float) -> None:
        if interval_seconds <= 0:
            raise ValueError(
                f"heartbeat interval_seconds must be above 0, got {interval_seconds!r}."
            )
        self._record = record
        self._interval = interval_seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="run-heartbeat", daemon=True)
        self.beats = 0
        self.failures = 0

    def start(self) -> Heartbeat:
        self._beat(final=False)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(_STOP_WAIT_SECONDS)
        self._beat(final=True)

    def __enter__(self) -> Heartbeat:
        return self.start()

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.stop()

    def _loop(self) -> None:
        while not self._stop.wait(self._interval):
            self._beat(final=False)

    def _beat(self, *, final: bool) -> None:
        self.beats += 1
        try:
            self._record(
                HEARTBEAT_EVENT,
                "final" if final else "beat",
                {"beat": self.beats, "interval_seconds": self._interval, "final": final},
            )
        except Exception:
            self.failures += 1
