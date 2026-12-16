# Copyright (c) 2026 David Michael Indraputra

"""One verified pass over a run's two ledgers, kept so every check can read from it.

Verifying a run asks many questions of the same two ledgers: whether each chain holds, what each
head is, what hash sits at the sequence a checkpoint names, what every record hash is (for a Merkle
tree), whether recorded times run backwards, and where the terminal audit entries are. Each question
used to walk the ledgers itself, so one verification read every record about nine times. The walk
that checks a chain already holds every record, so it also notes what the other questions need, and
the answers come from that one pass. A scan is a snapshot: records appended after it are not in it,
and it is built fresh for each verification.

A signed checkpoint taken after a full verification also carries digests of the stored text it
verified. A later scan that is handed such a checkpoint compares the ledgers with those digests,
which needs no parsing and no canonicalisation, and verifies only what was added since. Any
difference in the text sends the scan back to verifying everything.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field

from .audit_log import AuditLogEntry, AuditTranscriptStore
from .ledger_state import ChainState, RunState
from .run_checkpoints import RunHeadCheckpoint
from .telemetry_models import ChainBreak, TelemetryEvent
from .telemetry_store import TelemetryStore
from .terminal_link import LEGACY_TERMINAL_AUDIT_EVENT, TERMINAL_AUDIT_EVENT

TOOL_RESULT_AUDIT_EVENT = "tool-result"
_KEPT_AUDIT_TYPES = frozenset(
    {TERMINAL_AUDIT_EVENT, LEGACY_TERMINAL_AUDIT_EVENT, TOOL_RESULT_AUDIT_EVENT}
)


@dataclass
class LedgerSide:
    """What one pass over one ledger saw: the chain verdict and, per record, what checks need."""

    failure: ChainBreak | None = None
    sequences: list[int] = field(default_factory=list)
    hashes: list[str] = field(default_factory=list)
    times: list[tuple[int, str]] = field(default_factory=list)

    @property
    def sequence(self) -> int:
        return self.sequences[-1] if self.sequences else 0

    @property
    def head(self) -> str | None:
        return self.hashes[-1] if self.hashes else None

    def state(self, wanted: tuple[int, ...] | list[int]) -> ChainState:
        """The chain state as ``inspect_run`` reports it: only the failure when the chain broke."""

        if self.failure is not None:
            return ChainState(self.failure, 0, None, {})
        found: dict[int, str] = {}
        for sequence in wanted:
            position = bisect.bisect_left(self.sequences, sequence)
            if position < len(self.sequences) and self.sequences[position] == sequence:
                found[sequence] = self.hashes[position]
        return ChainState(None, self.sequence, self.head, found)


@dataclass
class LedgerScan:
    """The two ledgers of one run, read once."""

    run_id: str
    telemetry: LedgerSide
    audit: LedgerSide
    terminal_entries: list[AuditLogEntry] = field(default_factory=list)
    legacy_terminal_entries: list[AuditLogEntry] = field(default_factory=list)
    tool_results: list[AuditLogEntry] = field(default_factory=list)
    resumed: bool = False

    @property
    def intact(self) -> bool:
        """Whether both chains held, so the hashes are the ledger's and not a prefix of it."""

        return self.telemetry.failure is None and self.audit.failure is None

    def run_state(
        self,
        telemetry_sequences: tuple[int, ...] | list[int],
        audit_sequences: tuple[int, ...] | list[int],
    ) -> RunState:
        return RunState(
            telemetry=self.telemetry.state(telemetry_sequences),
            audit=self.audit.state(audit_sequences),
        )

    def hashes(self) -> dict[str, list[str]]:
        """Every record hash of each ledger, in order; only the ledger's own when ``intact``."""

        return {"telemetry": self.telemetry.hashes, "audit": self.audit.hashes}


class _Collector:
    """Gathers what a pass sees into a scan."""

    def __init__(self) -> None:
        self.telemetry = LedgerSide()
        self.audit = LedgerSide()
        self.terminal: list[AuditLogEntry] = []
        self.legacy: list[AuditLogEntry] = []
        self.results: list[AuditLogEntry] = []
        self.resumed = False

    def see_event(self, event: TelemetryEvent) -> None:
        self.telemetry.sequences.append(event.sequence)
        self.telemetry.hashes.append(event.integrity_hash)
        self.telemetry.times.append((event.sequence, event.occurred_at_utc))

    def see_entry(self, entry: AuditLogEntry) -> None:
        self.audit.sequences.append(entry.sequence)
        self.audit.hashes.append(entry.integrity_hash)
        self.audit.times.append((entry.sequence, entry.occurred_at_utc))
        self.keep(entry)

    def keep(self, entry: AuditLogEntry) -> None:
        if entry.event_type == TERMINAL_AUDIT_EVENT:
            self.terminal.append(entry)
        elif entry.event_type == LEGACY_TERMINAL_AUDIT_EVENT:
            self.legacy.append(entry)
        elif entry.event_type == TOOL_RESULT_AUDIT_EVENT:
            self.results.append(entry)

    def scan(self, run_id: str) -> LedgerScan:
        return LedgerScan(
            run_id,
            self.telemetry,
            self.audit,
            self.terminal,
            self.legacy,
            self.results,
            self.resumed,
        )

    def load_prefix(
        self,
        telemetry: TelemetryStore,
        audit: AuditTranscriptStore,
        run_id: str,
        checkpoint: RunHeadCheckpoint,
    ) -> bool:
        """Take the checkpointed prefix off the stored text if it is unchanged; else False.

        Nothing is kept unless every comparison holds, so a False leaves the collector empty.
        """

        if (
            not checkpoint.has_prefix_digests
            or not checkpoint.telemetry_sequence
            or not checkpoint.audit_sequence
            or checkpoint.telemetry_head is None
            or checkpoint.audit_head is None
        ):
            return False
        offset = int(checkpoint.audit_prefix_offset or 0)
        t_digest, t_marks = telemetry.read_prefix(
            run_id, checkpoint.telemetry_sequence, keep_marks=True
        )
        a_digest, a_marks, lines, whole = audit.read_prefix(
            run_id, offset, keep_marks=True, keep_types=_KEPT_AUDIT_TYPES
        )
        if (
            t_digest != checkpoint.telemetry_rows_sha256
            or a_digest != checkpoint.audit_prefix_sha256
            or not whole
            or not t_marks
            or not a_marks
            or t_marks[-1][:2] != (checkpoint.telemetry_sequence, checkpoint.telemetry_head)
            or a_marks[-1][:2] != (checkpoint.audit_sequence, checkpoint.audit_head)
        ):
            return False
        for sequence, digest, moment in t_marks:
            self.telemetry.sequences.append(sequence)
            self.telemetry.hashes.append(digest)
            self.telemetry.times.append((sequence, moment))
        for sequence, digest, moment in a_marks:
            self.audit.sequences.append(sequence)
            self.audit.hashes.append(digest)
            self.audit.times.append((sequence, moment))
        for line in lines:
            self.keep(AuditLogEntry.model_validate_json(line))
        self.resumed = True
        return True


def scan_ledgers(
    telemetry: TelemetryStore,
    audit: AuditTranscriptStore,
    run_id: str,
    resume: RunHeadCheckpoint | None = None,
) -> LedgerScan:
    """Verify both chains of a run in one pass over each and keep what the checks read.

    ``resume`` is a signed checkpoint, already verified by the caller, that carries digests of the
    stored text of the prefix it covers. If the ledgers still hold exactly that text, the prefix is
    not parsed and hashed again: its record hashes and times are read off the text and only the
    records after it are verified. If the text differs in any byte, or the checkpoint does not fit,
    the whole of both ledgers is verified as if there were no checkpoint.
    """

    collector = _Collector()
    if resume is not None and collector.load_prefix(telemetry, audit, run_id, resume):
        collector.telemetry.failure = telemetry.chain_break_from(
            run_id,
            (resume.telemetry_sequence, str(resume.telemetry_head)),
            collector.see_event,
        )
        collector.audit.failure = audit.chain_break_from(
            run_id,
            (resume.audit_sequence, str(resume.audit_head), int(resume.audit_prefix_offset or 0)),
            collector.see_entry,
        )
    else:
        collector.telemetry.failure = telemetry.chain_break(run_id, observe=collector.see_event)
        collector.audit.failure = audit.chain_break(run_id, observe=collector.see_entry)
    return collector.scan(run_id)
