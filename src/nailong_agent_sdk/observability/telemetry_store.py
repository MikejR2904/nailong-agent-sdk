# Copyright (c) 2026 David Michael Indraputra

"""Durable telemetry ledger: an append-only SQLite store with an integrity hash chain."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import threading
import time
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic_ns
from typing import Any

from ..foundations.atomic_io import replace_atomic, unique_temporary_path
from ..foundations.errors import AgentSdkError, redact_secrets
from ..foundations.hashing import canonical_hash, canonical_json
from ..foundations.identifiers import file_safe_name
from ..foundations.jcs import schema_hash
from ..foundations.run_fence import RunFence
from .append_listeners import AppendListener, AppendListeners
from .metric_chain import (
    METRICS_COMMITTED_EVENT,
    MetricChainVerification,
    MetricRow,
    metric_hash,
    verify_metric_chain,
)
from .payload_bounds import bound_payload
from .telemetry_helpers import first_chain_break
from .telemetry_models import (
    ChainBreak,
    MetricAvailability,
    MetricDefinition,
    MetricObservation,
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
    TelemetryEvent,
    TelemetryFootprint,
    TelemetryMaintenance,
    TelemetryRunActivity,
    TelemetryRunSummary,
    TelemetrySeverity,
    TelemetryVacuum,
)

DEFAULT_MAX_PAYLOAD_CHARS = 8_388_608
RUN_GATES = 64
_PAYLOAD_IN_EVENT = "{}"
_EVENT_TIME = "json_extract(event_json, '$.occurred_at_utc')"
_EVENT_STATUS = "json_extract(event_json, '$.status')"
_EVENT_TYPE = "(CASE WHEN json_valid(event_json) THEN json_extract(event_json, '$.event_type') END)"
TYPE_INDEX = "events_run_type"
UNREADABLE_INDEX = "events_unreadable"
_STRICT_EVENT_TYPE = "json_extract(event_json, '$.event_type')"
_EVENT_TRACE = "json_extract(event_json, '$.context.trace_id')"
_LOCK_RETRY_SECONDS = 10.0


class TelemetryStore:
    """Append-only SQLite ledger with an integrity hash chain and metric observations.

    ``append`` takes the run's gate (one of ``RUN_GATES`` striped locks), then the database lock
    for the insert and commit alone, and runs the append listeners after the database lock is
    released but still inside the gate. Records of one run therefore reach a listener in
    sequence order, while a slow listener holds up only the runs that share its gate.
    """

    def __init__(
        self,
        root: Path,
        *,
        read_only: bool = False,
        max_payload_chars: int = DEFAULT_MAX_PAYLOAD_CHARS,
    ) -> None:
        if max_payload_chars < 256:
            raise ValueError("max_payload_chars must be at least 256.")
        self._max_payload_chars = max_payload_chars
        self._gates = [threading.RLock() for _ in range(RUN_GATES)]
        self._root = root.resolve() / ".agent-telemetry"
        self._database_path = self._root / "telemetry.sqlite3"
        self._fence = RunFence(root)
        self._lock = threading.RLock()
        self._verified_prefix: dict[str, tuple[int, str]] = {}
        self._append_listeners = AppendListeners("telemetry")
        if read_only:
            if not self._database_path.is_file():
                raise FileNotFoundError(
                    f'Telemetry database "{self._database_path}" does not exist.'
                )
            self._read_only = True
            self._connection = sqlite3.connect(
                f"{self._database_path.as_uri()}?mode=ro",
                uri=True,
                timeout=10,
                isolation_level=None,
                check_same_thread=False,
            )
            return
        self._root.mkdir(parents=True, exist_ok=True)
        self._read_only = False
        # One connection is shared only while `_lock` is held. `check_same_thread=False`
        # permits that serialized use; it does not make unprotected access safe.
        self._connection = sqlite3.connect(
            self._database_path, timeout=10, isolation_level=None, check_same_thread=False
        )
        # Write ahead logging (WAL) mode
        _retry_when_locked(lambda: self._connection.execute("PRAGMA journal_mode=WAL"))
        self._connection.execute("PRAGMA foreign_keys=ON")
        _retry_when_locked(self._initialize)

    def close(self) -> None:
        """Close the persistent connection; repeated calls are safe.

        Call this before deterministic removal or renaming of the telemetry root
        on platforms that retain open database handles.
        """

        with self._lock:
            self._connection.close()

    @property
    def root(self) -> Path:
        return self._root

    @property
    def fence(self) -> RunFence:
        return self._fence

    @property
    def database_path(self) -> Path:
        return self._database_path

    def build_event(
        self,
        event_type: str,
        context: TelemetryContext,
        *,
        actor: TelemetryActor,
        authority: TelemetryAuthority,
        status: str,
        severity: TelemetrySeverity = TelemetrySeverity.INFO,
        links: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> TelemetryEvent:
        """An event stamped with the time now, not yet stored; ``append`` or ``append_many``
        chains it into a run's ledger."""

        return TelemetryEvent(
            event_type=event_type,
            occurred_at_utc=datetime.now(UTC).isoformat(),
            occurred_at_monotonic_ns=monotonic_ns(),
            context=context,
            actor=actor,
            authority=authority,
            status=status,
            severity=severity,
            links=links or {},
            payload=payload or {},
        )

    def emit(
        self,
        event_type: str,
        context: TelemetryContext,
        *,
        actor: TelemetryActor,
        authority: TelemetryAuthority,
        status: str,
        severity: TelemetrySeverity = TelemetrySeverity.INFO,
        links: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> TelemetryEvent:
        return self.append(
            self.build_event(
                event_type,
                context,
                actor=actor,
                authority=authority,
                status=status,
                severity=severity,
                links=links,
                payload=payload,
            )
        )

    def add_append_listener(self, listener: AppendListener, *, required: bool = False) -> None:
        self._append_listeners.add(listener, required=required)

    def remove_append_listener(self, listener: AppendListener) -> None:
        self._append_listeners.remove(listener)

    def append(self, event: TelemetryEvent) -> TelemetryEvent:
        """Append one event atomically after assigning its sequence and hash-chain predecessor.

        ``payload``/``links`` are redacted here, at the actual persistence
        boundary, rather than only in ``emit`` - this is the point every event
        passes through no matter how it was constructed.
        """

        return self.append_many([event])[0]

    def append_many(self, events: Sequence[TelemetryEvent]) -> list[TelemetryEvent]:
        """Append events in the order given, in one transaction, and return them as stored.

        Each run's events chain from that run's last stored event, in the order they appear here,
        exactly as if ``append`` had been called for each. One commit covers the batch, so all of
        it is stored or none is, and the cost of making the commit durable is paid once. A fenced
        run refuses the whole batch. Listeners are told after the commit, in order.
        """

        if not events:
            return []
        run_ids = sorted({event.context.run_id for event in events})
        for run_id in run_ids:
            self._fence.wait_until_open(run_id, "append a telemetry event")
        stored: list[TelemetryEvent] = []
        with ExitStack() as gates:
            for run_id in run_ids:
                gates.enter_context(self._gate_for(run_id))
            with self._lock, self._connection as connection:
                connection.execute("BEGIN IMMEDIATE")
                for run_id in run_ids:
                    self._fence.raise_if_fenced(run_id, "append a telemetry event")
                tails: dict[str, tuple[int, str | None]] = {}
                for event in events:
                    run_id = event.context.run_id
                    if run_id not in tails:
                        previous = connection.execute(
                            "SELECT sequence, integrity_hash FROM events "
                            "WHERE run_id = ? ORDER BY sequence DESC LIMIT 1",
                            (run_id,),
                        ).fetchone()
                        tails[run_id] = (
                            (int(previous[0]), str(previous[1])) if previous else (0, None)
                        )
                    last_sequence, predecessor = tails[run_id]
                    prepared = self._seal(event, last_sequence + 1, predecessor)
                    connection.execute(_INSERT_EVENT, _row_of(prepared))
                    tails[run_id] = (prepared.sequence, prepared.integrity_hash)
                    stored.append(prepared)
                connection.commit()
            for prepared in stored:
                self._append_listeners.notify(prepared)
        return stored

    def _seal(
        self, event: TelemetryEvent, sequence: int, predecessor: str | None
    ) -> TelemetryEvent:
        prepared = event.model_copy(
            update={
                "sequence": sequence,
                "previous_event_hash": predecessor,
                "integrity_hash": "",
                "payload": bound_payload(redact_secrets(event.payload), self._max_payload_chars),
                "links": bound_payload(redact_secrets(event.links), self._max_payload_chars),
            }
        )
        return prepared.model_copy(update={"integrity_hash": event_hash(prepared)})

    def _gate_for(self, run_id: str) -> threading.RLock:
        return self._gates[hash(run_id) % RUN_GATES]

    def record_metric(self, observation: MetricObservation) -> MetricObservation:
        if observation.availability is MetricAvailability.AVAILABLE and observation.value is None:
            raise ValueError("Available metric observations require a numeric value.")
        if (
            observation.availability is MetricAvailability.UNAVAILABLE
            and not observation.unavailable_reason
        ):
            raise ValueError("Unavailable metric observations require an unavailable_reason.")
        self._fence.wait_until_open(observation.run_id, "record a metric observation")
        with self._lock, self._connection as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._fence.raise_if_fenced(observation.run_id, "record a metric observation")
            sequence, previous, definition = self._next_metric_link(connection, observation)
            digest = metric_hash(
                observation.run_id,
                sequence,
                previous,
                definition,
                json.loads(observation.model_dump_json()),
            )
            connection.execute(
                """
                INSERT INTO metric_observations (
                    observation_id, metric_id, run_id, value, unit, availability,
                    unavailable_reason, source_event_id, source_artifact_id, parser_version,
                    context_json, observed_at_utc, observation_json,
                    sequence, previous_hash, integrity_hash, definition_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    observation.observation_id,
                    observation.metric_id,
                    observation.run_id,
                    observation.value,
                    observation.unit,
                    observation.availability.value,
                    observation.unavailable_reason,
                    observation.source_event_id,
                    observation.source_artifact_id,
                    observation.parser_version,
                    canonical_json(observation.context),
                    observation.observed_at_utc,
                    observation.model_dump_json(),
                    sequence,
                    previous,
                    digest,
                    definition,
                ),
            )
            connection.commit()
        return observation

    @staticmethod
    def _next_metric_link(
        connection: sqlite3.Connection, observation: MetricObservation
    ) -> tuple[int, str | None, str | None]:
        last = connection.execute(
            "SELECT sequence, integrity_hash FROM metric_observations "
            "WHERE run_id = ? AND sequence IS NOT NULL ORDER BY sequence DESC LIMIT 1",
            (observation.run_id,),
        ).fetchone()
        defined = connection.execute(
            "SELECT definition_json FROM metric_definitions WHERE metric_id = ?",
            (observation.metric_id,),
        ).fetchone()
        definition = canonical_hash(json.loads(str(defined[0]))) if defined is not None else None
        if last is None:
            return 1, None, definition
        return int(last[0]) + 1, str(last[1]), definition

    def metric_chain_rows(self, run_id: str) -> tuple[list[MetricRow], int]:
        """The chained observations of a run in sequence order, and how many are unchained."""

        with self._lock, self._connection as connection:
            rows = connection.execute(
                "SELECT sequence, previous_hash, integrity_hash, definition_sha256, run_id, "
                "observation_json FROM metric_observations WHERE run_id = ? "
                "AND sequence IS NOT NULL ORDER BY sequence ASC",
                (run_id,),
            ).fetchall()
            legacy = connection.execute(
                "SELECT COUNT(*) FROM metric_observations WHERE run_id = ? AND sequence IS NULL",
                (run_id,),
            ).fetchone()
        return [
            MetricRow(
                sequence=int(row[0]),
                previous_hash=row[1],
                integrity_hash=row[2],
                definition_sha256=row[3],
                run_id=str(row[4]),
                observation_json=str(row[5]),
            )
            for row in rows
        ], int(legacy[0])

    def metric_commits(self, run_id: str) -> list[tuple[int, str]]:
        """Every (observation count, head hash) the ledger committed for a run, in order."""

        commits: list[tuple[int, str]] = []
        for event in self.iter_events(run_id, event_types={METRICS_COMMITTED_EVENT}):
            sequence, head = event.payload.get("sequence"), event.payload.get("head")
            if isinstance(sequence, int) and isinstance(head, str):
                commits.append((sequence, head))
        return commits

    def changed_metric_definitions(self, run_id: str) -> list[str]:
        """Metrics whose definition now differs from the one an observation was recorded under."""

        with self._lock, self._connection as connection:
            rows = connection.execute(
                "SELECT DISTINCT o.metric_id, o.definition_sha256, d.definition_json "
                "FROM metric_observations o LEFT JOIN metric_definitions d "
                "ON d.metric_id = o.metric_id WHERE o.run_id = ? AND o.sequence IS NOT NULL",
                (run_id,),
            ).fetchall()
        changed = []
        for metric_id, recorded, current in rows:
            now = canonical_hash(json.loads(str(current))) if current is not None else None
            if recorded != now:
                changed.append(str(metric_id))
        return sorted(changed)

    def _run_context(self, run_id: str) -> TelemetryContext:
        last = self.run_snapshot_sequence(run_id)
        if last:
            latest = self.list_events(run_id, limit=1, after_sequence=last - 1)
            if latest:
                return latest[0].context
        return TelemetryContext(run_id=run_id)

    def verify_metrics(self, run_id: str) -> MetricChainVerification:
        return verify_metric_chain(self, run_id)

    def commit_metrics(self, run_id: str) -> TelemetryEvent | None:
        """Write the head of a run's metric chain to the ledger, once per head.

        Returns the event written, or None when the run has no chained observation or the head
        is the one already committed.
        """

        chained, _legacy = self.metric_chain_rows(run_id)
        if not chained:
            return None
        head = chained[-1]
        commits = self.metric_commits(run_id)
        if commits and commits[-1] == (head.sequence, head.integrity_hash):
            return None
        return self.emit(
            METRICS_COMMITTED_EVENT,
            self._run_context(run_id),
            actor=TelemetryActor(kind="system", identifier="telemetry-store", role="runtime"),
            authority=TelemetryAuthority.DETERMINISTIC,
            status="committed",
            payload={"sequence": head.sequence, "head": head.integrity_hash},
        )

    def register_metric_definition(self, definition: MetricDefinition) -> MetricDefinition:
        with self._lock, self._connection as connection:
            connection.execute(
                """
                INSERT INTO metric_definitions (metric_id, definition_json)
                VALUES (?, ?)
                ON CONFLICT(metric_id) DO UPDATE SET definition_json = excluded.definition_json
                """,
                (definition.metric_id, definition.model_dump_json()),
            )
            connection.commit()
        return definition

    def list_metric_definitions(self) -> list[MetricDefinition]:
        with self._lock, self._connection as connection:
            rows = connection.execute(
                "SELECT definition_json FROM metric_definitions ORDER BY metric_id ASC"
            ).fetchall()
        return [MetricDefinition.model_validate_json(str(row[0])) for row in rows]

    def list_events(
        self,
        run_id: str,
        *,
        limit: int = 250,
        after_sequence: int = 0,
        through_sequence: int | None = None,
        event_types: Collection[str] | None = None,
        event_type_prefix: str | None = None,
    ) -> list[TelemetryEvent]:
        rows = self._event_rows(
            run_id,
            limit=limit,
            after_sequence=after_sequence,
            through_sequence=through_sequence,
            event_types=event_types,
            event_type_prefix=event_type_prefix,
        )
        return [TelemetryEvent.parse_stored(row) for row in rows]

    def _event_rows(
        self,
        run_id: str,
        *,
        limit: int,
        after_sequence: int,
        through_sequence: int | None,
        event_types: Collection[str] | None = None,
        event_type_prefix: str | None = None,
    ) -> list[str]:
        if limit < 1 or limit > 1_000:
            raise ValueError("Telemetry event page size must be between 1 and 1000.")
        types = _normalized_event_types(event_types)
        if through_sequence is not None and through_sequence < after_sequence:
            return []

        def conditions(expression: str) -> tuple[str, tuple[object, ...]]:
            clause = ""
            bound: tuple[object, ...] = ()
            if types is not None:
                clause += f" AND {expression} IN ({', '.join('?' for _ in types)})"
                bound += tuple(types)
            if event_type_prefix:
                clause += f" AND {expression} >= ? AND {expression} < ?"
                bound += (event_type_prefix, _after_prefix(event_type_prefix))
            return clause, bound

        def values(bound: tuple[object, ...]) -> tuple[object, ...]:
            return (run_id, after_sequence, through_sequence, through_sequence, *bound, limit)

        typed = types is not None or bool(event_type_prefix)
        with self._lock, self._connection as connection:
            if not typed:
                rows = connection.execute(
                    self._events_query("", indexed=False), values(())
                ).fetchall()
                return [str(row[0]) for row in rows]
            try:
                self._reject_unreadable(connection, run_id)
                clause, bound = conditions(_EVENT_TYPE)
                rows = connection.execute(
                    self._events_query(clause, indexed=True), values(bound)
                ).fetchall()
            except sqlite3.OperationalError as error:
                if "no such index" not in str(error):
                    raise
                clause, bound = conditions(_STRICT_EVENT_TYPE)
                rows = connection.execute(
                    self._events_query(clause, indexed=False), values(bound)
                ).fetchall()
        return [str(row[0]) for row in rows]

    @staticmethod
    def _reject_unreadable(connection: sqlite3.Connection, run_id: str) -> None:
        """Fail as reading a malformed event would, if the run holds one.

        The index on the event type tolerates malformed text so that a damaged row cannot stop a
        ledger being opened or written. A typed query that used it would then skip that row without
        a word, so this first asks a partial index, which holds only unreadable rows and so is
        empty on a sound ledger, whether the run has any.
        """

        found = connection.execute(
            f"SELECT 1 FROM events INDEXED BY {UNREADABLE_INDEX} "
            "WHERE run_id = ? AND NOT json_valid(event_json) LIMIT 1",
            (run_id,),
        ).fetchone()
        if found is not None:
            raise sqlite3.OperationalError(
                f'malformed JSON in the stored text of an event of run "{run_id}"'
            )

    @staticmethod
    def _events_query(conditions: str, *, indexed: bool) -> str:
        """The page query; a typed one names the index on the event type in the stored text, which
        the planner passes over for the sequence index because the page is ordered by sequence."""

        source = f"events INDEXED BY {TYPE_INDEX}" if indexed else "events"
        return f"""
            SELECT event_json FROM {source}
            WHERE run_id = ? AND sequence > ? AND (? IS NULL OR sequence <= ?){conditions}
            ORDER BY sequence ASC LIMIT ?
            """

    def run_ids_for_trace(self, trace_id: str) -> list[str]:
        """Return the runs that recorded at least one event under a trace, ordered by id."""

        with self._lock, self._connection as connection:
            rows = connection.execute(
                f"SELECT DISTINCT run_id FROM events WHERE {_EVENT_TRACE} = ? ORDER BY run_id",
                (trace_id,),
            ).fetchall()
        return [str(row[0]) for row in rows]

    def run_ids_for_event(self, event_type: str) -> list[str]:
        """Return the runs that recorded at least one event of a type, ordered by id."""

        with self._lock, self._connection as connection:
            rows = connection.execute(
                f"SELECT DISTINCT run_id FROM events WHERE {_EVENT_TYPE} = ? ORDER BY run_id",
                (event_type,),
            ).fetchall()
        return [str(row[0]) for row in rows]

    def run_snapshot_sequence(self, run_id: str) -> int:
        """Return the highest persisted sequence for an explicit verification boundary."""

        with self._lock, self._connection as connection:
            row = connection.execute(
                "SELECT COALESCE(MAX(sequence), 0) FROM events WHERE run_id = ?", (run_id,)
            ).fetchone()
        return int(row[0])

    def iter_events(
        self,
        run_id: str,
        *,
        page_size: int = 1_000,
        through_sequence: int | None = None,
        after_sequence: int = 0,
        event_types: Collection[str] | None = None,
    ) -> Iterator[TelemetryEvent]:
        """Stream a complete ordered run sequence through one fixed sequence boundary."""

        boundary = (
            self.run_snapshot_sequence(run_id) if through_sequence is None else through_sequence
        )
        while rows := self._event_rows(
            run_id,
            limit=page_size,
            after_sequence=after_sequence,
            through_sequence=boundary,
            event_types=event_types,
        ):
            for row in rows:
                event = TelemetryEvent.parse_stored(row)
                yield event
            after_sequence = event.sequence

    def list_metrics(self, run_id: str) -> list[MetricObservation]:
        with self._lock, self._connection as connection:
            rows = connection.execute(
                "SELECT observation_json FROM metric_observations "
                "WHERE run_id = ? ORDER BY observed_at_utc ASC",
                (run_id,),
            ).fetchall()
        return [MetricObservation.model_validate_json(str(row[0])) for row in rows]

    def run_activity(
        self, *, terminal_event_types: Collection[str] = ()
    ) -> list[TelemetryRunActivity]:
        types = sorted(set(terminal_event_types))
        flag = f"MAX({_EVENT_TYPE} IN ({', '.join('?' for _ in types)}))" if types else "0"
        with self._lock, self._connection as connection:
            rows = connection.execute(
                f"""
                SELECT run_id, COUNT(*), MIN({_EVENT_TIME}), MAX({_EVENT_TIME}),
                       MAX(sequence), {flag}
                FROM events GROUP BY run_id ORDER BY MAX({_EVENT_TIME}) ASC, run_id ASC
                """,
                types,
            ).fetchall()
        return [
            TelemetryRunActivity(
                run_id=str(run_id),
                event_count=int(count),
                first_event_at=str(first),
                last_event_at=str(last),
                last_sequence=int(sequence),
                terminal=bool(terminal),
            )
            for run_id, count, first, last, sequence, terminal in rows
        ]

    def quiesce(self, run_id: str) -> None:
        """Wait for any append already inside its transaction to commit or roll back."""

        self._require_writable("quiesce")
        with self._lock, self._connection as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.commit()

    def maintenance_report(self) -> TelemetryMaintenance:
        with self._lock:
            page_size = int(self._connection.execute("PRAGMA page_size").fetchone()[0])
            page_count = int(self._connection.execute("PRAGMA page_count").fetchone()[0])
            free_pages = int(self._connection.execute("PRAGMA freelist_count").fetchone()[0])
        wal = self._database_path.with_name(self._database_path.name + "-wal")
        return TelemetryMaintenance(
            database_bytes=self._database_path.stat().st_size,
            wal_bytes=wal.stat().st_size if wal.is_file() else 0,
            page_size=page_size,
            page_count=page_count,
            free_pages=free_pages,
            reclaimable_bytes=page_size * free_pages,
        )

    def vacuum(self) -> TelemetryVacuum:
        self._require_writable("vacuum")
        fenced = self._fence.fenced_runs()
        if fenced:
            names = ", ".join(sorted(holder.run_id for holder in fenced)[:5])
            raise AgentSdkError(
                "TELEMETRY_VACUUM_REFUSED",
                f"A retention prune is in progress or was interrupted for {len(fenced)} run(s) "
                f"({names}); finish it with an applied prune pass before vacuuming.",
                {"runs": len(fenced)},
            )
        with self._lock:
            self._connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = self.maintenance_report()
        needed = before.database_bytes + before.wal_bytes
        available = shutil.disk_usage(self._root).free
        if available < needed:
            raise AgentSdkError(
                "TELEMETRY_VACUUM_REFUSED",
                f"VACUUM rewrites the database and needs about {needed} free bytes beside "
                f'"{self._database_path}", but only {available} are available.',
                {"needed": needed, "available": available},
            )
        with self._lock:
            try:
                self._connection.execute("VACUUM")
                self._connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                verdict = str(self._connection.execute("PRAGMA integrity_check").fetchone()[0])
            except sqlite3.Error as error:
                raise AgentSdkError(
                    "TELEMETRY_VACUUM_FAILED",
                    f'VACUUM of "{self._database_path}" failed: {type(error).__name__}: {error}',
                    {"path": str(self._database_path)},
                ) from error
        after = self.maintenance_report()
        return TelemetryVacuum(
            before=before,
            after=after,
            integrity_check=verdict,
            reclaimed_bytes=max(0, before.database_bytes - after.database_bytes),
        )

    def footprint(self, run_id: str) -> TelemetryFootprint:
        with self._lock, self._connection as connection:
            return self._footprint(connection, run_id)

    def prune_run(
        self,
        run_id: str,
        *,
        dry_run: bool = False,
        expected_last_sequence: int | None = None,
    ) -> TelemetryFootprint:
        self._require_writable("prune_run")
        with self._lock, self._connection as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                footprint = self._footprint(connection, run_id)
                if (
                    expected_last_sequence is not None
                    and footprint.last_sequence != expected_last_sequence
                ):
                    raise AgentSdkError(
                        "TELEMETRY_RUN_CHANGED",
                        f'Telemetry run "{run_id}" received a new event after it was examined at '
                        f"sequence {expected_last_sequence} (it is now at sequence "
                        f"{footprint.last_sequence}), so nothing was pruned.",
                        {"run_id": run_id, "expected": expected_last_sequence},
                    )
                if not dry_run:
                    connection.execute("DELETE FROM events WHERE run_id = ?", (run_id,))
                    connection.execute(
                        "DELETE FROM metric_observations WHERE run_id = ?", (run_id,)
                    )
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
        return footprint

    @staticmethod
    def _footprint(connection: sqlite3.Connection, run_id: str) -> TelemetryFootprint:
        events = connection.execute(
            "SELECT COUNT(*), COALESCE(SUM(LENGTH(event_json)), 0), "
            "COALESCE(MIN(sequence), 0), COALESCE(MAX(sequence), 0) "
            "FROM events WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        metrics = connection.execute(
            "SELECT COUNT(*), COALESCE(SUM(LENGTH(observation_json)), 0) "
            "FROM metric_observations WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        head = connection.execute(
            "SELECT integrity_hash FROM events WHERE run_id = ? ORDER BY sequence DESC LIMIT 1",
            (run_id,),
        ).fetchone()
        return TelemetryFootprint(
            run_id=run_id,
            event_count=int(events[0]),
            metric_count=int(metrics[0]),
            bytes=int(events[1]) + int(metrics[1]),
            first_sequence=int(events[2]),
            last_sequence=int(events[3]),
            head_hash=str(head[0]) if head else None,
        )

    def _require_writable(self, operation: str) -> None:
        if self._read_only:
            raise RuntimeError(
                f'Telemetry store at "{self._database_path}" was opened read-only; '
                f'"{operation}" is not available.'
            )

    def list_runs(self, *, limit: int = 100) -> list[TelemetryRunSummary]:
        if limit < 1 or limit > 1_000:
            raise ValueError("Telemetry run page size must be between 1 and 1000.")
        with self._lock, self._connection as connection:
            rows = connection.execute(
                f"""
                SELECT run_id, COUNT(*), MIN({_EVENT_TIME}), MAX({_EVENT_TIME})
                FROM events GROUP BY run_id ORDER BY MAX({_EVENT_TIME}) DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
            summaries: list[TelemetryRunSummary] = []
            for run_id, count, started, last in rows:
                status_rows = connection.execute(
                    f"SELECT {_EVENT_STATUS}, COUNT(*) FROM events WHERE run_id = ? GROUP BY 1",
                    (run_id,),
                ).fetchall()
                type_rows = connection.execute(
                    f"SELECT {_EVENT_TYPE}, COUNT(*) FROM events WHERE run_id = ? GROUP BY 1",
                    (run_id,),
                ).fetchall()
                summaries.append(
                    TelemetryRunSummary(
                        run_id=str(run_id),
                        event_count=int(count),
                        started_at=str(started),
                        last_event_at=str(last),
                        statuses={str(key): int(value) for key, value in status_rows},
                        event_types={str(key): int(value) for key, value in type_rows},
                    )
                )
        return summaries

    def verify_run_chain(self, run_id: str) -> bool:
        return self.chain_break(run_id) is None

    def chain_break(
        self,
        run_id: str,
        *,
        incremental: bool = False,
        observe: Callable[[TelemetryEvent], None] | None = None,
    ) -> ChainBreak | None:
        """The first place the chain fails, or None; ``observe`` sees each event as it is read."""

        boundary = self.run_snapshot_sequence(run_id)
        resume = self._verified_prefix.get(run_id) if incremental else None
        if resume is not None:
            problem = self._prefix_problem(run_id, resume, boundary)
            if problem is not None:
                self._verified_prefix.pop(run_id, None)
                return problem
        last: list[TelemetryEvent] = []
        stream = self.iter_events(
            run_id,
            through_sequence=boundary,
            after_sequence=0 if resume is None else resume[0],
        )
        failure = _events_chain_break(
            _remembering(last, stream if observe is None else _observing(observe, stream)),
            resume_from=resume,
            run_id=run_id,
        )
        if failure is not None:
            self._verified_prefix.pop(run_id, None)
        elif last:
            self._verified_prefix[run_id] = (last[0].sequence, last[0].integrity_hash)
        return failure

    def verified_prefix(self, run_id: str) -> tuple[int, str] | None:
        return self._verified_prefix.get(run_id)

    def read_prefix(
        self, run_id: str, through_sequence: int, *, keep_marks: bool = False
    ) -> tuple[str, list[tuple[int, str, str]]]:
        """The digest of the stored text of events 1 to ``through_sequence``, without parsing them.

        The digest covers each stored event's JSON text followed by a newline, in order, so it
        changes if any of those texts does. With ``keep_marks`` it also returns each event's
        sequence, hash and time as the text states them, read with a JSON decoder only.
        """

        digest = hashlib.sha256()
        marks: list[tuple[int, str, str]] = []
        after = 0
        while True:
            with self._lock, self._connection as connection:
                rows = connection.execute(
                    "SELECT sequence, event_json FROM events WHERE run_id = ? AND sequence > ? "
                    "AND sequence <= ? ORDER BY sequence ASC LIMIT 1000",
                    (run_id, after, through_sequence),
                ).fetchall()
            if not rows:
                return digest.hexdigest(), marks
            for sequence, text in rows:
                digest.update(str(text).encode("utf-8"))
                digest.update(b"\n")
                if keep_marks:
                    record = json.loads(text)
                    marks.append(
                        (int(sequence), record["integrity_hash"], record["occurred_at_utc"])
                    )
            after = int(rows[-1][0])

    def chain_break_from(
        self,
        run_id: str,
        authenticated: tuple[int, str],
        observe: Callable[[TelemetryEvent], None] | None = None,
    ) -> ChainBreak | None:
        """Check the chain after a prefix the caller has already authenticated.

        ``authenticated`` is the sequence and hash of the last event of a prefix whose stored text
        the caller has shown to be what was verified (a signed checkpoint and a matching digest
        from ``read_prefix``). Only later events are read; the first must link to that hash.
        """

        boundary = self.run_snapshot_sequence(run_id)
        last: list[TelemetryEvent] = []
        stream = self.iter_events(
            run_id, through_sequence=boundary, after_sequence=authenticated[0]
        )
        failure = _events_chain_break(
            _remembering(last, stream if observe is None else _observing(observe, stream)),
            resume_from=authenticated,
            run_id=run_id,
        )
        if failure is not None:
            self._verified_prefix.pop(run_id, None)
        else:
            tip = last[0] if last else None
            self._verified_prefix[run_id] = (
                (tip.sequence, tip.integrity_hash) if tip is not None else authenticated
            )
        return failure

    def hash_at(self, run_id: str, sequence: int) -> str | None:
        for event in self.iter_events(
            run_id, through_sequence=sequence, after_sequence=sequence - 1
        ):
            return event.integrity_hash
        return None

    def _prefix_problem(
        self, run_id: str, resume: tuple[int, str], boundary: int
    ) -> ChainBreak | None:
        sequence, head = resume
        if boundary < sequence:
            return ChainBreak(
                sequence=boundary + 1,
                kind="previous-hash-mismatch",
                message=(
                    f"The ledger holds {boundary} events but {sequence} were verified earlier "
                    "in this process: events were removed."
                ),
            )
        if self.hash_at(run_id, sequence) != head:
            return ChainBreak(
                sequence=sequence,
                kind="previous-hash-mismatch",
                message=(
                    f"The event at sequence {sequence} no longer has the hash it was verified "
                    "with: it was replaced."
                ),
            )
        return None

    @staticmethod
    def _verify_events(events: Iterable[TelemetryEvent]) -> bool:
        return _events_chain_break(events) is None

    def create_run_report(
        self, run_id: str, *, include_event_hashes: bool = False
    ) -> dict[str, Any]:
        boundary = self.run_snapshot_sequence(run_id)
        metrics = self.list_metrics(run_id)
        tally = _EventTally(keep_hashes=include_event_hashes)
        stream = tally.watch(self.iter_events(run_id, through_sequence=boundary))
        failure = _events_chain_break(stream, run_id=run_id)
        verified_count, verified_head = tally.verified_prefix(failure)
        for _remaining in stream:
            pass
        if tally.count == 0 and failure is None:
            raise ValueError(f'Telemetry run "{run_id}" is unknown.')
        report: dict[str, Any] = {
            "schema_version": "run-report-v3",
            "run_id": run_id,
            "event_count": tally.count,
            "verified_event_count": verified_count,
            "verified_through_sequence": boundary if failure is None else failure.sequence - 1,
            "integrity_chain_valid": failure is None,
            "integrity_failure": failure.model_dump(mode="json") if failure else None,
            "statuses": tally.statuses,
            "event_types": tally.event_types,
            "watchdog_interventions": tally.watchdog_interventions,
            "metrics_integrity": self.verify_metrics(run_id).model_dump(mode="json"),
            "metrics": [metric.model_dump(mode="json") for metric in metrics],
            "metric_availability": _count(metric.availability.value for metric in metrics),
            "metric_summary": _summarize_metrics(metrics, self.list_metric_definitions()),
            "evidence_head_hash": verified_head,
        }
        if include_event_hashes:
            report["evidence_event_hashes"] = tally.event_hashes
        reports = self._root / "reports"
        reports.mkdir(exist_ok=True)
        target = reports / f"{file_safe_name(run_id)}.run-report.json"
        _atomic_write(target, json.dumps(report, indent=2, sort_keys=True).encode("utf-8"))
        return {**report, "report_path": str(target.relative_to(self._root))}

    def _initialize(self) -> None:
        with self._lock, self._connection as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS events (
                    event_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    occurred_at_utc TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    integrity_hash TEXT NOT NULL,
                    previous_event_hash TEXT,
                    payload_json TEXT NOT NULL,
                    event_json TEXT NOT NULL,
                    UNIQUE(run_id, sequence)
                );
                CREATE INDEX IF NOT EXISTS events_run_sequence ON events(run_id, sequence);
                CREATE INDEX IF NOT EXISTS events_type ON events(event_type);
                CREATE TABLE IF NOT EXISTS metric_observations (
                    observation_id TEXT PRIMARY KEY,
                    metric_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    value REAL,
                    unit TEXT NOT NULL,
                    availability TEXT NOT NULL,
                    unavailable_reason TEXT,
                    source_event_id TEXT,
                    source_artifact_id TEXT,
                    parser_version TEXT,
                    context_json TEXT NOT NULL,
                    observed_at_utc TEXT NOT NULL,
                    observation_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS metrics_run
                    ON metric_observations(run_id, observed_at_utc);
                CREATE TABLE IF NOT EXISTS metric_definitions (
                    metric_id TEXT PRIMARY KEY,
                    definition_json TEXT NOT NULL
                );
                """
            )
            columns = f"run_id, {_EVENT_TYPE}, sequence"
            connection.execute(f"CREATE INDEX IF NOT EXISTS {TYPE_INDEX} ON events({columns})")
            connection.execute(
                f"CREATE INDEX IF NOT EXISTS {UNREADABLE_INDEX} ON events(run_id) "
                "WHERE NOT json_valid(event_json)"
            )
            self._migrate_metric_chain(connection)

    @staticmethod
    def _migrate_metric_chain(connection: sqlite3.Connection) -> None:
        present = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(metric_observations)")
        }
        for column, kind in (
            ("sequence", "INTEGER"),
            ("previous_hash", "TEXT"),
            ("integrity_hash", "TEXT"),
            ("definition_sha256", "TEXT"),
        ):
            if column in present:
                continue
            try:
                connection.execute(f"ALTER TABLE metric_observations ADD COLUMN {column} {kind}")
            except sqlite3.OperationalError as error:
                if "duplicate column name" not in str(error):
                    raise
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS metrics_run_sequence "
            "ON metric_observations(run_id, sequence) WHERE sequence IS NOT NULL"
        )


MAX_EVENT_TYPE_FILTER = 64


def _normalized_event_types(event_types: Collection[str] | None) -> list[str] | None:
    if event_types is None:
        return None
    if isinstance(event_types, str):
        raise ValueError(
            "event_types must be a collection of event type names, got the string "
            f'"{event_types}"; pass ["{event_types}"].'
        )
    names = sorted(set(event_types), key=str)
    if not names:
        raise ValueError(
            "event_types must name at least one event type when it is given; pass None to read "
            "every event."
        )
    blank = [name for name in names if not isinstance(name, str) or not name.strip()]
    if blank:
        raise ValueError(f"event_types must contain non-blank strings, got {blank!r}.")
    if len(names) > MAX_EVENT_TYPE_FILTER:
        raise ValueError(
            f"event_types names {len(names)} event types; at most {MAX_EVENT_TYPE_FILTER} are "
            "accepted."
        )
    return names


def _retry_when_locked[T](operation: Callable[[], T]) -> T:
    deadline = time.monotonic() + _LOCK_RETRY_SECONDS
    delay = 0.005
    while True:
        try:
            return operation()
        except sqlite3.OperationalError as error:
            if "locked" not in str(error) or time.monotonic() >= deadline:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 0.1)


_INSERT_EVENT = """
    INSERT INTO events (
        event_id, run_id, sequence, occurred_at_utc, event_type, status, severity,
        integrity_hash, previous_event_hash, payload_json, event_json
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


def _row_of(event: TelemetryEvent) -> tuple[object, ...]:
    return (
        event.event_id,
        event.context.run_id,
        event.sequence,
        event.occurred_at_utc,
        event.event_type,
        event.status,
        event.severity.value,
        event.integrity_hash,
        event.previous_event_hash,
        _PAYLOAD_IN_EVENT,
        event.model_dump_json(),
    )


def event_hash(event: TelemetryEvent) -> str:
    content = event.model_copy(update={"integrity_hash": ""}).model_dump(mode="json")
    return schema_hash(event.schema_version, content)


def _remembering(
    last: list[TelemetryEvent], stream: Iterable[TelemetryEvent]
) -> Iterator[TelemetryEvent]:
    for event in stream:
        last[:] = [event]
        yield event


def _after_prefix(prefix: str) -> str:
    """The smallest text above every text that starts with ``prefix``."""

    return prefix[:-1] + chr(ord(prefix[-1]) + 1)


def _observing(
    observe: Callable[[TelemetryEvent], None], stream: Iterator[TelemetryEvent]
) -> Iterator[TelemetryEvent]:
    for event in stream:
        observe(event)
        yield event


def _events_chain_break(
    events: Iterable[TelemetryEvent],
    resume_from: tuple[int, str] | None = None,
    run_id: str | None = None,
) -> ChainBreak | None:
    return first_chain_break(
        events,
        noun="event",
        previous_attribute="previous_event_hash",
        expected_hash=event_hash,
        resume_from=resume_from,
        run_id=run_id,
        run_id_of=lambda event: event.context.run_id,
    )


@dataclass
class _EventTally:
    keep_hashes: bool = False
    count: int = 0
    statuses: dict[str, int] = field(default_factory=dict)
    event_types: dict[str, int] = field(default_factory=dict)
    watchdog_interventions: int = 0
    event_hashes: list[str] = field(default_factory=list)
    last_hash: str | None = None
    hash_before_last: str | None = None

    def watch(self, events: Iterable[TelemetryEvent]) -> Iterator[TelemetryEvent]:
        for event in events:
            self.count += 1
            self.statuses[event.status] = self.statuses.get(event.status, 0) + 1
            self.event_types[event.event_type] = self.event_types.get(event.event_type, 0) + 1
            self.watchdog_interventions += event.event_type.startswith("watchdog.")
            self.hash_before_last, self.last_hash = self.last_hash, event.integrity_hash
            if self.keep_hashes:
                self.event_hashes.append(event.integrity_hash)
            yield event

    def verified_prefix(self, failure: ChainBreak | None) -> tuple[int, str | None]:
        if failure is None or failure.kind == "unreadable-entry":
            return self.count, self.last_hash
        return self.count - 1, self.hash_before_last


def _count(values: Iterable[str]) -> dict[str, int]:
    result: dict[str, int] = {}
    for value in values:
        result[value] = result.get(value, 0) + 1
    return result


def _summarize_metrics(
    observations: Iterable[MetricObservation], definitions: Iterable[MetricDefinition]
) -> dict[str, dict[str, Any]]:
    """Aggregate values by their registered formula without turning missing values into zero."""

    by_definition = {definition.metric_id: definition for definition in definitions}
    grouped: dict[str, list[MetricObservation]] = {}
    for observation in observations:
        grouped.setdefault(observation.metric_id, []).append(observation)
    summary: dict[str, dict[str, Any]] = {}
    for metric_id, items in sorted(grouped.items()):
        available = [
            item.value for item in items if item.availability is MetricAvailability.AVAILABLE
        ]
        values = [value for value in available if value is not None]
        definition = by_definition.get(metric_id)
        aggregation = definition.aggregation if definition is not None else "unregistered"
        aggregate: float | None
        if not values:
            aggregate = None
        elif aggregation == "sum":
            aggregate = sum(values)
        elif aggregation == "mean":
            aggregate = sum(values) / len(values)
        elif aggregation == "min":
            aggregate = min(values)
        elif aggregation == "max":
            aggregate = max(values)
        elif aggregation == "last":
            aggregate = values[-1]
        else:
            aggregate = None
        summary[metric_id] = {
            "aggregation": aggregation,
            "value": aggregate,
            "available_observation_count": len(values),
            "unavailable_observation_count": len(items) - len(values),
            "unit": items[-1].unit,
            "missing_data_rule": definition.missing_data_rule
            if definition
            else "No definition registered.",
        }
    return summary


def _atomic_write(target: Path, content: bytes) -> None:
    temporary = unique_temporary_path(target)
    temporary.write_bytes(content)
    replace_atomic(temporary, target)
