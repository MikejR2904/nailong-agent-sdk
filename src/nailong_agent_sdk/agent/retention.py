# Copyright (c) 2026 David Michael Indraputra

"""Opt-in pruning of finished runs from a run root, leaving a hash-chained tombstone for each."""

from __future__ import annotations

import json
import os
import sqlite3
from collections import Counter
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import Field

from ..foundations.atomic_io import exclusive_file_lock
from ..foundations.contracts import StrictModel
from ..foundations.errors import AgentSdkError
from ..foundations.jcs import jcs_bytes, schema_hash
from ..memory.context_projection import FileToolResultJournal, JournalFootprint
from ..observability.audit_log import AuditFootprint, AuditTranscriptStore
from ..observability.run_checkpoints import CheckpointSigner, PrunedHeads, PrunedLookup
from ..observability.signed_records import SignatureFailure, check_signature
from ..observability.telemetry_helpers import first_chain_break, utc_now
from ..observability.telemetry_models import (
    ChainBreak,
    TelemetryFootprint,
    TelemetryRunActivity,
)
from ..observability.telemetry_store import TelemetryStore
from .retention_anchor import (
    AnchorVerdict,
    AnchorVerification,
    TombstoneAnchor,
    anchor_of,
    compare_anchor,
    read_anchor,
    write_anchor,
)
from .retention_bodies import note_run_bodies, sweep_pruned_bodies

RETENTION_DIRECTORY = ".agent-retention"
TOMBSTONE_FILE = "tombstones.jsonl"
LOCK_FILE = "retention.lock"
TERMINAL_EVENT_TYPE = "agent.terminated"
TOMBSTONE_SIGNATURE_SCHEMA = "agent-sdk-run-tombstone-signature-v1"
TOMBSTONE_SCHEMAS = ("agent-sdk-run-tombstone-v1", "agent-sdk-run-tombstone-v2")
CURRENT_TOMBSTONE_SCHEMA = TOMBSTONE_SCHEMAS[-1]
MAX_OLDER_THAN_SECONDS = 3_153_600_000.0
DEFAULT_LOCK_TIMEOUT_SECONDS = 30.0
DECISION_STREAM_ID = "mcp-decisions"
RESERVED_STREAM_IDS = frozenset({DECISION_STREAM_ID})
_BROKEN_ANCHOR_VERDICTS = frozenset({"truncated", "diverged", "chain-broken", "unreadable"})
_ANCHOR_REFUSES_OVERWRITE = frozenset(
    {AnchorVerdict.TRUNCATED, AnchorVerdict.DIVERGED, AnchorVerdict.CHAIN_BROKEN}
)


class RetentionPolicy(StrictModel):
    older_than_seconds: float = Field(gt=0, le=MAX_OLDER_THAN_SECONDS)
    keep_most_recent: int = Field(default=0, ge=0)
    max_runs: int | None = Field(default=None, ge=1)
    include_unfinished: bool = False
    export_reports: bool = False


class PrunedRun(StrictModel):
    run_id: str
    last_event_at: str
    events: int = Field(ge=0)
    metrics: int = Field(ge=0)
    audit_entries: int = Field(ge=0)
    journal_handles: int = Field(ge=0)
    bytes: int = Field(ge=0)
    report_path: str | None = None
    tombstone_sequence: int | None = None


class RetentionProblem(StrictModel):
    run_id: str
    reason: str


class RetentionAnchorStatus(StrictModel):
    path: str
    verdict: str | None = None
    detail: str | None = None
    written: bool = False
    entries: int | None = Field(default=None, ge=0)
    head_hash: str | None = None


class RetentionReport(StrictModel):
    schema_version: str = "agent-sdk-retention-report-v1"
    dry_run: bool
    policy: RetentionPolicy
    evaluated_at: str
    runs_examined: int = Field(ge=0)
    runs: list[PrunedRun] = Field(default_factory=list)
    kept: dict[str, int] = Field(default_factory=dict)
    problems: list[RetentionProblem] = Field(default_factory=list)
    recovered_runs: list[str] = Field(default_factory=list)
    bytes: int = Field(default=0, ge=0)
    model_bodies_removed: int = Field(default=0, ge=0)
    model_body_bytes_removed: int = Field(default=0, ge=0)
    anchor: RetentionAnchorStatus | None = None

    @property
    def clean(self) -> bool:
        return not self.problems


class RunTombstone(StrictModel):
    schema_version: str = CURRENT_TOMBSTONE_SCHEMA
    sequence: int = Field(ge=1)
    previous_hash: str | None = None
    run_id: str
    pruned_at_utc: str
    last_event_at: str
    policy: RetentionPolicy
    telemetry: TelemetryFootprint
    audit: AuditFootprint
    journal: JournalFootprint
    report_path: str | None = None
    integrity_hash: str = ""
    signer_id: str | None = None
    signature: str = ""


class TombstonedHandle(StrictModel):
    handle_id: str
    content_hash: str
    run_id: str
    tombstone_sequence: int = Field(ge=1)


def tombstone_path(run_root: Path) -> Path:
    return run_root.resolve() / RETENTION_DIRECTORY / TOMBSTONE_FILE


def tombstone_hash(tombstone: RunTombstone) -> str:
    content = tombstone.model_copy(update={"integrity_hash": ""}).model_dump(mode="json")
    content.pop("signer_id", None)
    content.pop("signature", None)
    return schema_hash(tombstone.schema_version, content)


def tombstone_signed_message(tombstone: RunTombstone) -> bytes:
    return jcs_bytes(
        {
            "schema": TOMBSTONE_SIGNATURE_SCHEMA,
            "signer_id": tombstone.signer_id,
            "integrity_hash": tombstone.integrity_hash,
        }
    )


@dataclass(frozen=True)
class _TombstoneSignature:
    schema_version: str
    signer_id: str
    signature: str
    message: bytes

    def signed_message(self) -> bytes:
        return self.message


def tombstone_signature_problem(tombstone: RunTombstone, verifier: CheckpointSigner) -> str | None:
    if not tombstone.signature or tombstone.signer_id is None:
        return f'tombstone {tombstone.sequence} of run "{tombstone.run_id}" carries no signature'
    check = check_signature(
        _TombstoneSignature(
            tombstone.schema_version,
            tombstone.signer_id,
            tombstone.signature,
            tombstone_signed_message(tombstone),
        ),
        verifier,
        claimed_utc=tombstone.pruned_at_utc,
    )
    if check.failure is SignatureFailure.UNTRUSTED_KEY:
        return f"tombstone {tombstone.sequence} cannot be trusted: {check.detail}"
    if check.failure is SignatureFailure.WRONG_SIGNER:
        return (
            f'tombstone {tombstone.sequence} was signed by "{tombstone.signer_id}" but the '
            f'verifier is "{check.detail}"'
        )
    if not check.ok:
        return f"tombstone {tombstone.sequence} fails its signature"
    return None


def tombstone_chain_break(run_root: Path) -> ChainBreak | None:
    return _load(tombstone_path(run_root))[1]


def read_tombstones(run_root: Path) -> list[RunTombstone]:
    path = tombstone_path(run_root)
    entries, failure = _load(path)
    if failure is not None:
        raise _broken_log(path, failure)
    return entries


def tombstoned_handles(run_root: Path) -> dict[str, TombstonedHandle]:
    handles: dict[str, TombstonedHandle] = {}
    for tombstone in read_tombstones(run_root):
        for handle in tombstone.journal.handles:
            handles[handle.handle_id] = TombstonedHandle(
                handle_id=handle.handle_id,
                content_hash=handle.content_hash,
                run_id=tombstone.run_id,
                tombstone_sequence=tombstone.sequence,
            )
    return handles


def tombstone_for_run(run_root: Path, run_id: str) -> RunTombstone | None:
    matching = [item for item in read_tombstones(run_root) if item.run_id == run_id]
    return matching[-1] if matching else None


def pruned_heads_lookup(run_root: Path, verifier: CheckpointSigner | None = None) -> PrunedLookup:
    def lookup(run_id: str) -> list[PrunedHeads]:
        matching = [item for item in read_tombstones(run_root) if item.run_id == run_id]
        if verifier is not None:
            problems = [
                problem
                for item in matching
                if (problem := tombstone_signature_problem(item, verifier)) is not None
            ]
            if problems:
                raise AgentSdkError(
                    "RETENTION_TOMBSTONE_UNSIGNED",
                    f'The retention log of "{run_root}" holds tombstones of run "{run_id}" '
                    f"that cannot be trusted as proof of a prune: {'; '.join(problems)}.",
                    {"run_id": run_id, "problems": problems},
                )
        return [
            PrunedHeads(
                run_id=item.run_id,
                telemetry_sequence=item.telemetry.last_sequence,
                telemetry_head=item.telemetry.head_hash,
                audit_sequence=item.audit.entries,
                audit_head=item.audit.head_hash,
                pruned_at_utc=item.pruned_at_utc,
                tombstone_sequence=item.sequence,
                authenticated=verifier is not None,
            )
            for item in matching
        ]

    return lookup


def build_anchor(run_root: Path, *, now: datetime | None = None) -> TombstoneAnchor:
    return anchor_of(run_root, read_tombstones(run_root), now=now)


def verify_tombstone_anchor(run_root: Path, anchor: TombstoneAnchor | Path) -> AnchorVerification:
    if isinstance(anchor, Path):
        try:
            anchor = read_anchor(anchor)
        except AgentSdkError as error:
            return AnchorVerification(verdict=AnchorVerdict.UNREADABLE, detail=str(error))
    try:
        entries = read_tombstones(run_root)
    except AgentSdkError as error:
        return AnchorVerification(
            verdict=AnchorVerdict.CHAIN_BROKEN,
            anchored_entries=anchor.entries,
            detail=str(error),
        )
    return compare_anchor(anchor, entries)


def export_tombstone_anchor(
    run_root: Path, destination: Path, *, now: datetime | None = None
) -> TombstoneAnchor:
    target = destination.resolve()
    root = run_root.resolve()
    if target == root or root in target.parents:
        raise AgentSdkError(
            "RETENTION_ANCHOR_INSIDE_RUN_ROOT",
            f'The anchor destination "{destination}" is inside the run root "{root}"; an anchor '
            "kept next to the log can be removed with it, so write it to another volume or host.",
            {"destination": str(destination)},
        )
    if target.exists():
        verification = verify_tombstone_anchor(run_root, target)
        if verification.verdict in _ANCHOR_REFUSES_OVERWRITE:
            raise AgentSdkError(
                "RETENTION_ANCHOR_MISMATCH",
                f'The existing anchor "{destination}" does not match the tombstone log '
                f"({verification.verdict.value}): {verification.detail} It was left in place.",
                {"destination": str(destination), "verdict": verification.verdict.value},
            )
    anchor = build_anchor(run_root, now=now)
    write_anchor(anchor, destination)
    return anchor


class RunRetention:
    def __init__(
        self,
        run_root: Path,
        *,
        telemetry: TelemetryStore,
        audit_logs: AuditTranscriptStore,
        result_journal: FileToolResultJournal,
        lock_timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
        protected_run_ids: Collection[str] = RESERVED_STREAM_IDS,
        anchor_path: Path | None = None,
        signer: CheckpointSigner | None = None,
        minimum_age_seconds: float | None = None,
    ) -> None:
        if lock_timeout_seconds <= 0:
            raise ValueError("lock_timeout_seconds must be positive.")
        if minimum_age_seconds is not None and minimum_age_seconds <= 0:
            raise ValueError("minimum_age_seconds must be positive when set.")
        self._minimum_age_seconds = minimum_age_seconds
        self._run_root = run_root.resolve()
        self._telemetry = telemetry
        self._audit_logs = audit_logs
        self._journal = result_journal
        self._fence = telemetry.fence
        self._lock_timeout_seconds = lock_timeout_seconds
        self._protected_run_ids = frozenset(protected_run_ids)
        self._anchor_path = anchor_path
        self._signer = signer

    def prune(
        self,
        policy: RetentionPolicy,
        *,
        dry_run: bool = True,
        now: datetime | None = None,
    ) -> RetentionReport:
        moment = now or datetime.now(UTC)
        if moment.tzinfo is None:
            raise ValueError("now must be timezone-aware.")
        floor = self._minimum_age_seconds
        if floor is not None and policy.older_than_seconds < floor:
            raise AgentSdkError(
                "RETENTION_BELOW_MINIMUM",
                f"The policy prunes runs older than {policy.older_than_seconds:g}s but this run "
                f"root keeps every run for at least {floor:g}s (minimum_age_seconds), so nothing "
                "was examined or removed.",
                {"older_than_seconds": policy.older_than_seconds, "minimum": floor},
            )
        if dry_run:
            report = self._pass(policy, moment, None)
            return self._reported_anchor(report)
        with exclusive_file_lock(
            self._run_root / RETENTION_DIRECTORY / LOCK_FILE,
            timeout_seconds=self._lock_timeout_seconds,
            timeout_code="RETENTION_LOCK_TIMEOUT",
        ):
            before = self._anchor_before_pass()
            report = self._pass(
                policy,
                moment,
                _TombstoneAppender(tombstone_path(self._run_root), self._signer),
            )
            return self._anchored(report, before, moment)

    def _anchor_before_pass(self) -> RetentionAnchorStatus | None:
        status = self._anchor_state()
        if status is not None and status.verdict in _BROKEN_ANCHOR_VERDICTS:
            raise AgentSdkError(
                "RETENTION_ANCHOR_MISMATCH",
                f'The tombstone log of "{self._run_root}" does not match the anchor '
                f'"{status.path}" ({status.verdict}): {status.detail} Nothing was pruned.',
                {"anchor": status.path, "verdict": status.verdict},
            )
        return status

    def _anchor_state(self) -> RetentionAnchorStatus | None:
        if self._anchor_path is None:
            return None
        status = RetentionAnchorStatus(path=str(self._anchor_path))
        if not self._anchor_path.exists():
            return status.model_copy(update={"verdict": "absent"})
        verification = verify_tombstone_anchor(self._run_root, self._anchor_path)
        return status.model_copy(
            update={"verdict": verification.verdict.value, "detail": verification.detail}
        )

    def _reported_anchor(self, report: RetentionReport) -> RetentionReport:
        status = self._anchor_state()
        if status is None:
            return report
        problems = list(report.problems)
        if status.verdict in _BROKEN_ANCHOR_VERDICTS:
            problems.append(
                RetentionProblem(
                    run_id="(tombstone log)",
                    reason=f"does not match its anchor ({status.verdict}): {status.detail}",
                )
            )
        return report.model_copy(update={"anchor": status, "problems": problems})

    def _anchored(
        self,
        report: RetentionReport,
        before: RetentionAnchorStatus | None,
        moment: datetime,
    ) -> RetentionReport:
        if self._anchor_path is None or before is None:
            return report
        written = export_tombstone_anchor(self._run_root, self._anchor_path, now=moment)
        status = before.model_copy(
            update={"written": True, "entries": written.entries, "head_hash": written.head_hash}
        )
        return report.model_copy(update={"anchor": status})

    def _pass(
        self, policy: RetentionPolicy, moment: datetime, log: _TombstoneAppender | None
    ) -> RetentionReport:
        recovered = self._recover(log) if log is not None else []
        activity = self._telemetry.run_activity(terminal_event_types={TERMINAL_EVENT_TYPE})
        cutoff = moment - timedelta(seconds=policy.older_than_seconds)
        newest = activity[-policy.keep_most_recent :] if policy.keep_most_recent else []
        protected = {item.run_id for item in newest}
        kept: Counter[str] = Counter()
        runs: list[PrunedRun] = []
        problems: list[RetentionProblem] = []
        for item in activity:
            if item.run_id in self._protected_run_ids:
                kept["a stream the runtime itself writes (protected_run_ids)"] += 1
                continue
            resuming = log is not None and self._interrupted(item.run_id, log)
            if self._fence.is_fenced(item.run_id) and not resuming:
                kept["fenced by a prune that was interrupted (an applied pass finishes it)"] += 1
                continue
            reason = None if resuming else _keep_reason(item, policy, cutoff, protected)
            if (
                reason is None
                and not resuming
                and policy.max_runs is not None
                and len(runs) >= policy.max_runs
            ):
                reason = f"beyond the {policy.max_runs} runs one call prunes (max_runs)"
            if reason is not None:
                kept[reason] += 1
                continue
            broken = None if resuming else self._integrity_problem(item.run_id)
            if broken is not None:
                problems.append(RetentionProblem(run_id=item.run_id, reason=broken))
                continue
            try:
                runs.append(self._prune_one(item, policy, log))
            except AgentSdkError as error:
                problems.append(RetentionProblem(run_id=item.run_id, reason=str(error)))
        bodies = body_bytes = 0
        if log is not None:
            try:
                bodies, body_bytes = sweep_pruned_bodies(
                    self._run_root, self._telemetry, policy.older_than_seconds
                )
            except (AgentSdkError, OSError, ValueError) as error:
                problems.append(RetentionProblem(run_id="(model-turn bodies)", reason=str(error)))
        return RetentionReport(
            dry_run=log is None,
            policy=policy,
            evaluated_at=moment.isoformat(),
            runs_examined=len(activity),
            runs=runs,
            kept=dict(kept),
            problems=problems,
            recovered_runs=recovered,
            bytes=sum(run.bytes for run in runs),
            model_bodies_removed=bodies,
            model_body_bytes_removed=body_bytes,
        )

    def _interrupted(self, run_id: str, log: _TombstoneAppender) -> bool:
        holder = self._fence.holder_of(run_id)
        return holder is not None and log.since(run_id, holder.started_at_utc) is not None

    def _recover(self, log: _TombstoneAppender) -> list[str]:
        recovered: list[str] = []
        for holder in self._fence.fenced_runs():
            run_id = holder.run_id
            tombstone = log.since(run_id, holder.started_at_utc)
            if tombstone is None:
                self._fence.end(run_id)
                recovered.append(run_id)
                continue
            remaining = self._telemetry.footprint(run_id)
            if remaining.event_count or remaining.metric_count:
                continue
            try:
                self._journal.prune_run(run_id)
                self._audit_logs.prune_run(run_id)
            except (AgentSdkError, OSError):
                continue
            self._fence.end(run_id)
            recovered.append(run_id)
        return recovered

    def _integrity_problem(self, run_id: str) -> str | None:
        failure = self._telemetry.chain_break(run_id)
        if failure is not None:
            return (
                f"its telemetry chain is broken at sequence {failure.sequence} "
                f"({failure.kind}): {failure.message} It was left untouched as evidence."
            )
        failure = self._audit_logs.chain_break(run_id)
        if failure is not None:
            return (
                f"its audit transcript chain is broken at sequence {failure.sequence} "
                f"({failure.kind}): {failure.message} It was left untouched as evidence."
            )
        return None

    def _prune_one(
        self, item: TelemetryRunActivity, policy: RetentionPolicy, log: _TombstoneAppender | None
    ) -> PrunedRun:
        run_id = item.run_id
        if log is None:
            telemetry = self._telemetry.footprint(run_id)
            audit = self._audit_logs.footprint(run_id)
            journal = self._journal.footprint(run_id)
            return _summary(item, telemetry, audit, journal)
        step = "fencing it against new writes"
        fenced = False
        tombstone: RunTombstone | None = None
        try:
            self._fence.begin(run_id, holder="retention")
            fenced = True
            step = "waiting for the writes already in progress"
            self._telemetry.quiesce(run_id)
            self._audit_logs.quiesce(run_id)
            self._journal.quiesce(run_id)
            step = "confirming that it received no new event"
            telemetry = self._telemetry.prune_run(
                run_id, dry_run=True, expected_last_sequence=item.last_sequence
            )
            audit = self._audit_logs.footprint(run_id)
            journal = self._journal.footprint(run_id)
            summary = _summary(item, telemetry, audit, journal)
            report_path = None
            if policy.export_reports:
                step = "exporting its run report"
                exported = self._telemetry.create_run_report(run_id)["report_path"]
                report_path = (Path(".agent-telemetry") / exported).as_posix()
            step = "writing its tombstone"
            tombstone = log.record(
                run_id,
                pruned_at_utc=utc_now(),
                last_event_at=item.last_event_at,
                policy=policy,
                telemetry=telemetry,
                audit=audit,
                journal=journal,
                report_path=report_path,
            )
            step = "removing its tool results"
            self._journal.prune_run(run_id)
            step = "removing its audit transcript"
            self._audit_logs.prune_run(run_id)
            step = "noting its model-turn bodies"
            note_run_bodies(self._run_root, self._telemetry, run_id)
            step = "removing its telemetry"
            self._telemetry.prune_run(run_id, expected_last_sequence=item.last_sequence)
            step = "releasing its write fence"
            self._fence.end(run_id)
        except (AgentSdkError, OSError, sqlite3.Error) as error:
            if fenced and tombstone is None:
                self._fence.end(run_id)
            raise _stopped(run_id, step, error, tombstone) from error
        return summary.model_copy(
            update={"report_path": report_path, "tombstone_sequence": tombstone.sequence}
        )


def _summary(
    item: TelemetryRunActivity,
    telemetry: TelemetryFootprint,
    audit: AuditFootprint,
    journal: JournalFootprint,
) -> PrunedRun:
    return PrunedRun(
        run_id=item.run_id,
        last_event_at=item.last_event_at,
        events=telemetry.event_count,
        metrics=telemetry.metric_count,
        audit_entries=audit.entries,
        journal_handles=len(journal.handles),
        bytes=telemetry.bytes + audit.bytes + journal.bytes,
    )


def prune_run_root(
    run_root: Path,
    policy: RetentionPolicy,
    *,
    dry_run: bool = True,
    now: datetime | None = None,
    anchor_path: Path | None = None,
    signer: CheckpointSigner | None = None,
) -> RetentionReport:
    if not run_root.is_dir():
        raise ValueError(f'Run root "{run_root}" does not exist or is not a directory.')
    database = run_root.resolve() / ".agent-telemetry" / "telemetry.sqlite3"
    if not database.is_file():
        raise ValueError(f'Run root "{run_root}" has no telemetry database at "{database}".')
    telemetry = TelemetryStore(run_root, read_only=dry_run)
    audit_logs = AuditTranscriptStore(run_root, read_only=dry_run)
    try:
        retention = RunRetention(
            run_root,
            telemetry=telemetry,
            audit_logs=audit_logs,
            result_journal=FileToolResultJournal(run_root, read_only=dry_run),
            anchor_path=anchor_path,
            signer=signer,
        )
        return retention.prune(policy, dry_run=dry_run, now=now)
    finally:
        audit_logs.close()
        telemetry.close()


def _keep_reason(
    item: TelemetryRunActivity,
    policy: RetentionPolicy,
    cutoff: datetime,
    protected: set[str],
) -> str | None:
    if item.run_id in protected:
        return f"among the {policy.keep_most_recent} most recently active runs (keep_most_recent)"
    if not item.terminal and not policy.include_unfinished:
        return (
            f'no "{TERMINAL_EVENT_TYPE}" event, so the run may still be live '
            "(set include_unfinished to prune idle runs that never finished)"
        )
    last = datetime.fromisoformat(item.last_event_at)
    if last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    if last > cutoff:
        return f"last event within the past {policy.older_than_seconds:g}s (older_than_seconds)"
    return None


def _stopped(
    run_id: str, step: str, error: Exception, tombstone: RunTombstone | None
) -> AgentSdkError:
    name = error.code if isinstance(error, AgentSdkError) else type(error).__name__
    changed = isinstance(error, AgentSdkError) and error.code == "TELEMETRY_RUN_CHANGED"
    resume = (
        f" Tombstone {tombstone.sequence} is already written, so running the same policy again "
        "finishes the prune."
        if tombstone is not None and not changed
        else ""
    )
    return AgentSdkError(
        "RETENTION_STEP_FAILED",
        f'Pruning run "{run_id}" stopped while {step}: {name}: {error}{resume}',
        {"run_id": run_id, "step": step},
    )


def _broken_log(path: Path, failure: ChainBreak) -> AgentSdkError:
    return AgentSdkError(
        "RETENTION_TOMBSTONES_BROKEN",
        f'The retention tombstones in "{path}" fail verification at sequence {failure.sequence} '
        f"({failure.kind}): {failure.message}",
        {"path": str(path), "sequence": failure.sequence, "kind": failure.kind},
    )


def _complete_lines(path: Path) -> Iterator[RunTombstone]:
    if not path.is_file():
        return
    with path.open("rb") as stream:
        for raw in stream:
            if not raw.endswith(b"\n"):
                return
            yield RunTombstone.model_validate_json(raw.decode("utf-8"))


def _load(path: Path) -> tuple[list[RunTombstone], ChainBreak | None]:
    entries: list[RunTombstone] = []

    def stream() -> Iterator[RunTombstone]:
        for entry in _complete_lines(path):
            entries.append(entry)
            yield entry

    failure = first_chain_break(
        stream(),
        noun="retention tombstone",
        previous_attribute="previous_hash",
        expected_hash=tombstone_hash,
    )
    return entries, failure


class _TombstoneAppender:
    def __init__(self, path: Path, signer: CheckpointSigner | None = None) -> None:
        self._path = path
        self._signer = signer
        _drop_unfinished_line(path)
        entries, failure = _load(path)
        if failure is not None:
            raise _broken_log(path, failure)
        self._entries = entries
        self._known = {
            (entry.run_id, entry.telemetry.last_sequence, entry.telemetry.head_hash): entry
            for entry in entries
        }

    def since(self, run_id: str, started_at_utc: str) -> RunTombstone | None:
        for entry in reversed(self._entries):
            if entry.run_id == run_id and entry.pruned_at_utc >= started_at_utc:
                return entry
        return None

    def record(
        self,
        run_id: str,
        *,
        pruned_at_utc: str,
        last_event_at: str,
        policy: RetentionPolicy,
        telemetry: TelemetryFootprint,
        audit: AuditFootprint,
        journal: JournalFootprint,
        report_path: str | None,
    ) -> RunTombstone:
        key = (run_id, telemetry.last_sequence, telemetry.head_hash)
        existing = self._known.get(key)
        if existing is not None:
            return existing
        previous = self._entries[-1] if self._entries else None
        draft = RunTombstone(
            sequence=len(self._entries) + 1,
            previous_hash=previous.integrity_hash if previous is not None else None,
            run_id=run_id,
            pruned_at_utc=pruned_at_utc,
            last_event_at=last_event_at,
            policy=policy,
            telemetry=telemetry,
            audit=audit,
            journal=journal,
            report_path=report_path,
        )
        sealed = draft.model_copy(update={"integrity_hash": tombstone_hash(draft)})
        if self._signer is not None:
            named = sealed.model_copy(update={"signer_id": self._signer.signer_id})
            sealed = named.model_copy(
                update={"signature": self._signer.sign(tombstone_signed_message(named))}
            )
        line = json.dumps(sealed.model_dump(mode="json"), sort_keys=True).encode("utf-8") + b"\n"
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("ab") as stream:
            stream.write(line)
            stream.flush()
            os.fsync(stream.fileno())
        self._entries.append(sealed)
        self._known[key] = sealed
        return sealed


def _drop_unfinished_line(path: Path) -> None:
    if not path.is_file():
        return
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        with path.open("r+b") as stream:
            stream.truncate(data.rfind(b"\n") + 1)
