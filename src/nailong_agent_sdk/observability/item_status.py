# Copyright (c) 2026 David Michael Indraputra

"""Whether a result still holds: accepted, unknown or withdrawn, as read from the signed record.

Every verdict, release and withdrawal is one telemetry event of the run that made it. The newest
event about a run is its status, so a reader never needs a copy of it that could fall behind.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import Field, ValidationError

from ..foundations.contracts import StrictModel
from .telemetry_models import TelemetryEvent
from .telemetry_store import TelemetryStore

STATUS_EVENT = "status.recorded"
STATUS_FILES_EVENT = "status.files"
STATUS_SUGGESTED_EVENT = "status.suggested"
STATUS_CLOSED_EVENT = "status.closed"


class ItemState(StrEnum):
    ACCEPTED = "accepted"
    UNKNOWN = "unknown"
    WITHDRAWN = "withdrawn"


class StatusAction(StrEnum):
    CHECKED = "checked"
    UNCHECKED = "unchecked"
    FAILED = "failed"
    CONFLICT = "conflict"
    RELEASED = "released"
    CARRIED = "carried"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"
    REACHED = "reached"


class StatusEntry(StrictModel):
    """One decision about one result: ``rests_on`` names the runs it was given results of and
    ``seen`` the digests of what the decider was shown. ``checks`` says what each check rested on
    and how it differs from the worker."""

    item: str = Field(min_length=1)
    run_id: str | None = None
    state: ItemState
    action: StatusAction
    reason: str | None = None
    decided_by: str = Field(min_length=1)
    rests_on: dict[str, str | None] = Field(default_factory=dict)
    seen: dict[str, str] = Field(default_factory=dict)
    checks: list[dict[str, Any]] = Field(default_factory=list)


class ItemStatus(StrictModel):
    """The newest entry about one run, and the event that holds it."""

    entry: StatusEntry
    event_id: str
    recorded_in: str
    sequence: int
    at: str

    @property
    def tainted(self) -> bool:
        """Withdrawn, or resting on something withdrawn and not checked again since."""

        return self.entry.state is ItemState.WITHDRAWN or self.entry.action is StatusAction.REACHED

    @property
    def label(self) -> str:
        return "withdrawn" if self.entry.state is ItemState.WITHDRAWN else "unverified"


def status_entry(event: TelemetryEvent) -> StatusEntry:
    try:
        return StatusEntry.model_validate(event.payload)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise ValueError(
            f'Status event {event.sequence} of run "{event.context.run_id}" cannot be read: '
            f"{where}: {first['msg']}"
        ) from error


class StatusBoard:
    """The current status of any run, read from every status record in one telemetry store."""

    def __init__(self, telemetry: TelemetryStore) -> None:
        self._telemetry = telemetry
        self._read: dict[str, int] = {}
        self._latest: dict[str, ItemStatus] = {}

    def of_run(self, run_id: str) -> ItemStatus | None:
        self._refresh()
        return self._latest.get(run_id)

    def tainted(self, record: str) -> dict[str, ItemStatus]:
        """The runs one status record left withdrawn or unverified."""

        self._refresh()
        return {
            run_id: item
            for run_id, item in self._latest.items()
            if item.recorded_in == record and item.tainted
        }

    def withdrawn(self, run_id: str) -> str | None:
        """Why what this run produced must not be used now, or None when nothing says so."""

        found = self.of_run(run_id)
        if found is None or not found.tainted:
            return None
        return f"{found.label}: {found.entry.reason or 'no reason recorded'}"

    def _refresh(self) -> None:
        for record in self._telemetry.run_ids_for_event(STATUS_EVENT):
            through = self._telemetry.run_snapshot_sequence(record)
            after = self._read.get(record, 0)
            if through == after:
                continue
            for event in self._telemetry.iter_events(
                record, through_sequence=through, after_sequence=after, event_types={STATUS_EVENT}
            ):
                self._keep(record, event)
            self._read[record] = through

    def _keep(self, record: str, event: TelemetryEvent) -> None:
        entry = status_entry(event)
        if entry.run_id is None:
            return
        known = self._latest.get(entry.run_id)
        if known is not None and (known.at, known.sequence) > (
            event.occurred_at_utc,
            event.sequence,
        ):
            return
        self._latest[entry.run_id] = ItemStatus(
            entry=entry,
            event_id=event.event_id,
            recorded_in=record,
            sequence=event.sequence,
            at=event.occurred_at_utc,
        )


def status_problems(events: list[TelemetryEvent]) -> list[str]:
    """What does not fit in one status record: an entry that cannot be read, a release of nothing
    undecided, or an entry the closing count and final states say should be there and is not."""

    problems: list[str] = []
    entries: dict[str, tuple[TelemetryEvent, StatusEntry]] = {}
    count = 0
    closed: dict[str, Any] | None = None
    for event in events:
        if event.event_type == STATUS_CLOSED_EVENT:
            closed = event.payload
            continue
        if event.event_type != STATUS_EVENT:
            continue
        count += 1
        try:
            entry = status_entry(event)
        except ValueError as error:
            problems.append(str(error))
            continue
        before = entries.get(entry.item)
        if entry.action is StatusAction.RELEASED and (
            before is None or before[1].state is not ItemState.UNKNOWN
        ):
            problems.append(f'"{entry.item}" was released with no undecided verdict before it')
        entries[entry.item] = (event, entry)
    if closed is None:
        return problems
    if closed.get("entries") != count:
        problems.append(f"{closed.get('entries')} entries were recorded and {count} are here")
    final = closed.get("final", {})
    for item, expected in final.items():
        found = entries.get(item)
        if found is None:
            problems.append(f'the verdict on "{item}" is missing')
        elif (found[0].event_id, found[1].state.value) != (
            expected.get("event_id"),
            expected.get("state"),
        ):
            problems.append(
                f'"{item}" ended {expected.get("state")} and its last entry here says '
                f"{found[1].state.value}"
            )
    problems += [f'"{item}" has an entry and no final state' for item in entries.keys() - final]
    return problems
