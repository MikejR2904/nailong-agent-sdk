# Copyright (c) 2026 David Michael Indraputra

"""Write the verdicts, releases and withdrawals of one team as signed events.

The record is a run of its own in the caller's services, so its events are chained, its head is
signed outside the run root after every entry, and the checks that verify any run verify it too.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import TracebackType
from typing import Any

from ..agent.retention import TERMINAL_EVENT_TYPE
from ..agent.runtime import AgentRuntimeServices
from ..foundations.hashing import sha256_hex
from ..observability.item_status import (
    STATUS_CLOSED_EVENT,
    STATUS_EVENT,
    STATUS_FILES_EVENT,
    STATUS_SUGGESTED_EVENT,
    ItemState,
    StatusAction,
    StatusEntry,
)
from ..observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from ..tools.artifact_locations import STORES_DECLARED_EVENT, written_store_locations
from ..tools.artifacts import WrittenStore
from .check_basis import CheckSupport
from .redo_origin import OriginSuggestion

MAX_STATUS_REASON_CHARS = 2_000


class StatusRecord:
    """The signed record of one team. Close it when the team is done: a record left open reads as
    a run with no end."""

    def __init__(self, services: AgentRuntimeServices, *, name: str | None = None) -> None:
        self.run_id = name or f"team-{uuid.uuid4().hex}"
        self.written: dict[Path, WrittenStore] = {}
        self._services = services
        self._final: dict[str, dict[str, str]] = {}
        self._entries = 0
        self._closed = False

    @property
    def services(self) -> AgentRuntimeServices:
        return self._services

    def __enter__(self) -> StatusRecord:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.close(None if error is None else f"{type(error).__name__}: {error}")

    def note(
        self,
        item: str,
        run_id: str | None,
        state: ItemState,
        action: StatusAction,
        *,
        by: str,
        reason: str | None = None,
        rests_on: Mapping[str, str | None] | None = None,
        seen: Mapping[str, str] | None = None,
        checks: Sequence[CheckSupport] = (),
    ) -> None:
        """Record one decision; ``seen`` maps what the decider was shown to its text, of which
        only the digest is kept."""

        entry = StatusEntry(
            item=item,
            run_id=run_id,
            state=state,
            action=action,
            reason=None if reason is None else reason[:MAX_STATUS_REASON_CHARS],
            decided_by=by,
            rests_on=dict(rests_on or {}),
            seen={name: sha256_hex(text) for name, text in (seen or {}).items()},
            checks=[item.payload() for item in checks],
        )
        event = self._emit(STATUS_EVENT, state.value, entry.model_dump(mode="json"))
        self._entries += 1
        self._final[item] = {"event_id": event.event_id, "state": state.value}
        self._checkpoint()

    def files(
        self,
        action: str,
        item: str,
        run_id: str | None,
        changes: Sequence[Mapping[str, Any]],
        reason: str | None = None,
    ) -> None:
        """Record what happened to the files of one result, with their digests."""

        if not changes and reason is None:
            return
        payload = {
            "item": item,
            "run_id": run_id,
            "files": [dict(change) for change in changes],
            "reason": reason,
        }
        self._emit(STATUS_FILES_EVENT, action, payload)
        self._checkpoint()

    def suggested(self, found: OriginSuggestion, run_id: str | None) -> None:
        """Record a suggested start for a redo, whether or not the check agreed with it."""

        payload = {
            "item": found.task,
            "run_id": run_id,
            "seen_in": found.seen_in,
            "reason": found.reason[:MAX_STATUS_REASON_CHARS],
            "said": None if found.said is None else found.said[:MAX_STATUS_REASON_CHARS],
        }
        self._emit(STATUS_SUGGESTED_EVENT, found.verdict, payload)
        self._checkpoint()

    def close(self, problem: str | None = None) -> None:
        if self._closed:
            return
        self._closed = True
        stores = written_store_locations(self._services.run_root, self.written)
        if stores:
            declared = [store.model_dump(mode="json") for store in stores]
            self._emit(STORES_DECLARED_EVENT, "declared", {"stores": declared})
        self._emit(STATUS_CLOSED_EVENT, "closed", {"entries": self._entries, "final": self._final})
        status = "completed" if problem is None else "failed"
        self._emit(TERMINAL_EVENT_TYPE, status, {"details": {"status": status, "reason": problem}})
        self._checkpoint(final=True)

    def _emit(self, event_type: str, status: str, payload: dict[str, Any]) -> Any:
        return self._services.telemetry.emit(
            event_type,
            self._context(),
            actor=TelemetryActor(kind="system", identifier="team-runner", role="status-record"),
            authority=TelemetryAuthority.SYSTEM,
            status=status,
            payload=payload,
        )

    def _context(self) -> TelemetryContext:
        return TelemetryContext(run_id=self.run_id, task_id=self.run_id)

    def _checkpoint(self, *, final: bool = False) -> None:
        try:
            self._services.checkpoint_run(self.run_id, final=final)
        except Exception as error:
            self._services.record_checkpoint_failure(self.run_id, self._context(), error)
