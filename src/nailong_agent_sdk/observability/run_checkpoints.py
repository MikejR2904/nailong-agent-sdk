# Copyright (c) 2026 David Michael Indraputra

"""Signed checkpoints of a run's telemetry and audit chain heads, kept outside the run root.

Each chain detects an edit in the middle. The newest entries can still be removed together, or
both chains rewritten, without a trace, because nothing outside the run root remembers how long
they were. A checkpoint records the length and head hash of both chains at one moment, signed,
in a store the operator keeps elsewhere; verification against it reports a run that was
truncated or rewritten afterwards, and a run that retention pruned is recognised from its
tombstone instead of being reported as truncated."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import Field, ValidationError, computed_field

from ..foundations.contracts import StrictModel
from ..foundations.errors import AgentSdkError
from ..foundations.hashing import sha256_hex
from ..foundations.jcs import schema_message
from .audit_log import AuditTranscriptStore
from .ledger_state import ChainState, RunState, inspect_run, short_digest
from .signed_records import SignatureCheck, SignatureFailure, check_signature
from .signed_records import resolve_verifier as resolve_verifier
from .signers import MAX_SIGNER_ID_CHARS as MAX_SIGNER_ID_CHARS
from .signers import MIN_HMAC_KEY_BYTES as MIN_HMAC_KEY_BYTES
from .signers import CheckpointSigner as CheckpointSigner
from .signers import HmacSha256Signer as HmacSha256Signer
from .sinks import CheckpointSink as CheckpointSink
from .sinks import FileCheckpointSink as FileCheckpointSink
from .sinks import checkpoint_path as checkpoint_path
from .sinks import read_lines
from .telemetry_store import TelemetryStore
from .terminal_link import LEGACY_TERMINAL_AUDIT_EVENT as LEGACY_TERMINAL_AUDIT_EVENT
from .terminal_link import TERMINAL_AUDIT_EVENT as TERMINAL_AUDIT_EVENT
from .terminal_link import TERMINAL_TELEMETRY_EVENT as TERMINAL_TELEMETRY_EVENT
from .terminal_link import TerminalLinkState as TerminalLinkState
from .terminal_link import TerminalLinkVerification as TerminalLinkVerification
from .terminal_link import verify_terminal_link as verify_terminal_link
from .timestamp import (
    DEFAULT_MAX_SKEW_SECONDS,
    TimestampAuthority,
    TimestampToken,
    stamp_content,
)

if TYPE_CHECKING:
    from cryptography.x509 import Certificate

    from .ledger_scan import LedgerScan

_PREFIX_FIELDS = ("telemetry_rows_sha256", "audit_prefix_offset", "audit_prefix_sha256")
CHECKPOINT_SCHEMAS = ("agent-sdk-run-head-checkpoint-v1", "agent-sdk-run-head-checkpoint-v2")
CHECKPOINT_SCHEMA = CHECKPOINT_SCHEMAS[-1]


class CheckpointVerdict(StrEnum):
    MATCHES = "matches"
    ADVANCED = "advanced"
    PRUNED = "pruned"
    TRUNCATED = "truncated"
    DIVERGED = "diverged"
    CHAIN_BROKEN = "chain-broken"
    SIGNATURE_INVALID = "signature-invalid"
    NO_CHECKPOINT = "no-checkpoint"
    UNREADABLE = "unreadable"


class RunHeadCheckpoint(StrictModel):
    schema_version: str = CHECKPOINT_SCHEMA
    run_id: str = Field(min_length=1)
    run_root_label: str
    telemetry_sequence: int = Field(ge=0)
    telemetry_head: str | None = None
    audit_sequence: int = Field(ge=0)
    audit_head: str | None = None
    created_at_utc: str
    signer_id: str
    signature: str = ""
    timestamp: TimestampToken | None = None
    telemetry_rows_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    audit_prefix_offset: int | None = Field(default=None, ge=0)
    audit_prefix_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    def signed_message(self) -> bytes:
        unsigned = self.model_copy(update={"signature": ""}).model_dump(mode="json")
        if unsigned.get("timestamp") is None:
            unsigned.pop("timestamp", None)
        return schema_message(self.schema_version, self._without_empty_prefix(unsigned))

    def content(self) -> dict[str, Any]:
        """The record as a trusted timestamp covers it; unset prefix digests are left out."""

        return self._without_empty_prefix(self.model_dump(mode="json"))

    @staticmethod
    def _without_empty_prefix(fields: dict[str, Any]) -> dict[str, Any]:
        for name in _PREFIX_FIELDS:
            if fields.get(name) is None:
                fields.pop(name, None)
        return fields

    @property
    def has_prefix_digests(self) -> bool:
        return (
            self.telemetry_rows_sha256 is not None
            and self.audit_prefix_offset is not None
            and self.audit_prefix_sha256 is not None
        )


class PrunedHeads(StrictModel):
    run_id: str = Field(min_length=1)
    telemetry_sequence: int = Field(ge=0)
    telemetry_head: str | None = None
    audit_sequence: int = Field(ge=0)
    audit_head: str | None = None
    pruned_at_utc: str
    tombstone_sequence: int = Field(ge=1)
    authenticated: bool = False


type PrunedLookup = Callable[[str], Sequence[PrunedHeads]]


class CheckpointVerification(StrictModel):
    verdict: CheckpointVerdict
    checkpoints: int = Field(default=0, ge=0)
    checkpointed_telemetry_sequence: int = Field(default=0, ge=0)
    current_telemetry_sequence: int = Field(default=0, ge=0)
    checkpointed_audit_sequence: int = Field(default=0, ge=0)
    current_audit_sequence: int = Field(default=0, ge=0)
    tombstone_signed: bool | None = None
    stamped_checkpoints: int = Field(default=0, ge=0)
    verified_timestamps: int = Field(default=0, ge=0)
    detail: str

    @property
    def ok(self) -> bool:
        return self.verdict in {
            CheckpointVerdict.MATCHES,
            CheckpointVerdict.ADVANCED,
            CheckpointVerdict.PRUNED,
        }


class RunHeadReport(StrictModel):
    verification: CheckpointVerification
    terminal_link: TerminalLinkVerification

    @computed_field
    @property
    def ok(self) -> bool:
        return self.verification.ok and self.terminal_link.state is not TerminalLinkState.BROKEN


@dataclass(frozen=True)
class _Assessment:
    refusal: tuple[CheckpointVerdict, str] | None
    live: list[RunHeadCheckpoint]
    retired: list[RunHeadCheckpoint]
    pruned: list[PrunedHeads]
    lookup_problem: str | None
    stamped: int = 0
    verified_stamps: int = 0


_REFUSES_APPEND = frozenset(
    {
        CheckpointVerdict.TRUNCATED,
        CheckpointVerdict.DIVERGED,
        CheckpointVerdict.CHAIN_BROKEN,
        CheckpointVerdict.SIGNATURE_INVALID,
        CheckpointVerdict.UNREADABLE,
    }
)


def run_root_label_of(telemetry: TelemetryStore) -> str:
    return sha256_hex(str(telemetry.root.parent))[:16]


def build_run_head_checkpoint(
    telemetry: TelemetryStore,
    audit: AuditTranscriptStore,
    run_id: str,
    signer: CheckpointSigner,
    *,
    now: datetime | None = None,
    timestamper: TimestampAuthority | None = None,
    trusted_roots: Sequence[Certificate] | None = None,
) -> RunHeadCheckpoint:
    state = inspect_run(telemetry, audit, run_id)
    return _signed_from(state, telemetry, run_id, signer, now, timestamper, trusted_roots)


def _prefix_digests(
    telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str, state: RunState
) -> dict[str, Any] | None:
    """What binds a full verification to the bytes it verified: digests of the stored text."""

    if state.telemetry.sequence == 0:
        return None
    mark = audit.verified_offset(run_id)
    if state.audit.sequence == 0 or mark is None or mark[0] != state.audit.sequence:
        return None
    rows = telemetry.read_prefix(run_id, state.telemetry.sequence)[0]
    text, _, _, whole = audit.read_prefix(run_id, mark[2])
    if not whole:
        return None
    return {
        "telemetry_rows_sha256": rows,
        "audit_prefix_offset": mark[2],
        "audit_prefix_sha256": text,
    }


def trusted_prefix_checkpoint(
    run_id: str,
    source: Path | CheckpointSink | Sequence[RunHeadCheckpoint],
    signer: CheckpointSigner,
    *,
    pruned_lookup: PrunedLookup | None = None,
    trusted_roots: Sequence[Certificate] | None = None,
) -> RunHeadCheckpoint | None:
    """The newest signed checkpoint that carries prefix digests, or None.

    Every checkpoint must verify and be consistent with the ones before it, or None is returned,
    so a verifier never starts from a prefix whose record it could not trust.
    """

    try:
        checkpoints = _load(source, run_id)
    except AgentSdkError:
        return None
    if not checkpoints:
        return None
    assessment = _assess(checkpoints, run_id, signer, pruned_lookup, trusted_roots=trusted_roots)
    if assessment.refusal is not None:
        return None
    for checkpoint in reversed(assessment.live):
        if checkpoint.has_prefix_digests:
            return checkpoint
    return None


def read_checkpoints(path: Path) -> list[RunHeadCheckpoint]:
    return _parse(read_lines(path), str(path))


def export_run_head_checkpoint(
    telemetry: TelemetryStore,
    audit: AuditTranscriptStore,
    run_id: str,
    signer: CheckpointSigner,
    destination: Path | CheckpointSink,
    *,
    now: datetime | None = None,
    pruned_lookup: PrunedLookup | None = None,
    verifier: CheckpointSigner | None = None,
    timestamper: TimestampAuthority | None = None,
    trusted_roots: Sequence[Certificate] | None = None,
    incremental: bool = False,
) -> RunHeadCheckpoint:
    sink = destination if not isinstance(destination, Path) else FileCheckpointSink(destination)
    root = telemetry.root.parent
    if sink.is_inside(root):
        raise AgentSdkError(
            "RUN_CHECKPOINT_INSIDE_RUN_ROOT",
            f'The checkpoint destination "{sink.location(run_id)}" is inside the run root '
            f'"{root}"; a checkpoint kept next to the run can be rewritten with it, so write it '
            "to another volume or host.",
            {"destination": sink.location(run_id)},
        )
    try:
        checkpoints = _parse(sink.read_all(run_id), sink.location(run_id))
    except AgentSdkError as error:
        raise AgentSdkError(
            "RUN_CHECKPOINT_MISMATCH",
            f'The checkpoints of run "{run_id}" in "{sink.location(run_id)}" '
            f"({CheckpointVerdict.UNREADABLE.value}): {error.message} Nothing was appended.",
            {"path": sink.location(run_id), "verdict": CheckpointVerdict.UNREADABLE.value},
        ) from error
    assessment = _assess(
        checkpoints, run_id, verifier or signer, pruned_lookup, trusted_roots=trusted_roots
    )
    state = _inspect_for(telemetry, audit, run_id, assessment, incremental)
    if checkpoints:
        existing = _verdict(run_id, checkpoints, assessment, state)
        if existing.verdict in _REFUSES_APPEND:
            raise AgentSdkError(
                "RUN_CHECKPOINT_MISMATCH",
                f'The run "{run_id}" does not match its checkpoints in '
                f'"{sink.location(run_id)}" ({existing.verdict.value}): {existing.detail} '
                "Nothing was appended.",
                {"path": sink.location(run_id), "verdict": existing.verdict.value},
            )
    prefix = None if incremental else _prefix_digests(telemetry, audit, run_id, state)
    checkpoint = _signed_from(
        state, telemetry, run_id, signer, now, timestamper, trusted_roots, prefix
    )
    sink.append(run_id, checkpoint.model_dump_json())
    return checkpoint


def verify_run_head_checkpoints(
    telemetry: TelemetryStore,
    audit: AuditTranscriptStore,
    run_id: str,
    source: Path | CheckpointSink | Sequence[RunHeadCheckpoint],
    signer: CheckpointSigner,
    *,
    pruned_lookup: PrunedLookup | None = None,
    trusted_roots: Sequence[Certificate] | None = None,
    max_skew_seconds: float = DEFAULT_MAX_SKEW_SECONDS,
    scan: LedgerScan | None = None,
) -> CheckpointVerification:
    try:
        checkpoints = _load(source, run_id)
    except AgentSdkError as error:
        return CheckpointVerification(verdict=CheckpointVerdict.UNREADABLE, detail=error.message)
    if not checkpoints:
        return CheckpointVerification(
            verdict=CheckpointVerdict.NO_CHECKPOINT,
            detail=f'There is no checkpoint of run "{run_id}".',
        )
    assessment = _assess(
        checkpoints,
        run_id,
        signer,
        pruned_lookup,
        trusted_roots=trusted_roots,
        max_skew_seconds=max_skew_seconds,
    )
    state = _inspect_for(telemetry, audit, run_id, assessment, scan=scan)
    return _verdict(run_id, checkpoints, assessment, state)


def check_run_heads(
    telemetry: TelemetryStore,
    audit: AuditTranscriptStore,
    run_id: str,
    source: Path | CheckpointSink | Sequence[RunHeadCheckpoint],
    signer: CheckpointSigner,
    *,
    pruned_lookup: PrunedLookup | None = None,
    trusted_roots: Sequence[Certificate] | None = None,
    scan: LedgerScan | None = None,
) -> RunHeadReport:
    """Verify a run's checkpoints and terminal link; ``scan`` supplies the ledgers already read."""

    return RunHeadReport(
        verification=verify_run_head_checkpoints(
            telemetry,
            audit,
            run_id,
            source,
            signer,
            pruned_lookup=pruned_lookup,
            trusted_roots=trusted_roots,
            scan=scan,
        ),
        terminal_link=verify_terminal_link(telemetry, audit, run_id, scan=scan),
    )


def checkpoints_from_lines(lines: Sequence[str], label: str) -> list[RunHeadCheckpoint]:
    """Parse the lines a checkpoint sink returned; ``label`` names their source in errors."""

    return _parse(lines, label)


def _parse(lines: Sequence[str], label: str) -> list[RunHeadCheckpoint]:
    checkpoints: list[RunHeadCheckpoint] = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            checkpoint = RunHeadCheckpoint.model_validate_json(line)
        except (ValueError, ValidationError) as error:
            raise AgentSdkError(
                "RUN_CHECKPOINT_UNREADABLE",
                f'Line {number} of the checkpoints at "{label}" cannot be read: '
                f"{type(error).__name__}: {error}",
                {"path": label, "line": number},
            ) from error
        if checkpoint.schema_version not in CHECKPOINT_SCHEMAS:
            raise AgentSdkError(
                "RUN_CHECKPOINT_UNREADABLE",
                f'Line {number} of the checkpoints at "{label}" has schema_version '
                f'"{checkpoint.schema_version}", expected one of {list(CHECKPOINT_SCHEMAS)}.',
                {"path": label, "line": number},
            )
        checkpoints.append(checkpoint)
    return checkpoints


def _load(
    source: Path | CheckpointSink | Sequence[RunHeadCheckpoint], run_id: str
) -> list[RunHeadCheckpoint]:
    if isinstance(source, Path):
        return read_checkpoints(source)
    if isinstance(source, list | tuple):
        return list(source)
    return _parse(source.read_all(run_id), source.location(run_id))


def _same_heads(checkpoint: RunHeadCheckpoint, pruned: PrunedHeads) -> bool:
    return (
        checkpoint.telemetry_sequence == pruned.telemetry_sequence
        and checkpoint.telemetry_head == pruned.telemetry_head
        and checkpoint.audit_sequence == pruned.audit_sequence
        and checkpoint.audit_head == pruned.audit_head
    )


def _assess(
    checkpoints: Sequence[RunHeadCheckpoint],
    run_id: str,
    signer: CheckpointSigner,
    pruned_lookup: PrunedLookup | None,
    *,
    trusted_roots: Sequence[Certificate] | None = None,
    max_skew_seconds: float = DEFAULT_MAX_SKEW_SECONDS,
) -> _Assessment:
    stamped = verified_stamps = 0
    for index, checkpoint in enumerate(checkpoints, start=1):
        if checkpoint.run_id != run_id:
            return _refused(
                CheckpointVerdict.UNREADABLE,
                f'Checkpoint {index} is of run "{checkpoint.run_id}", not "{run_id}".',
            )
        check = check_signature(
            checkpoint,
            signer,
            claimed_utc=checkpoint.created_at_utc,
            content=checkpoint.content(),
            trusted_roots=trusted_roots,
            max_skew_seconds=max_skew_seconds,
        )
        stamped += check.stamped
        verified_stamps += check.stamp_verified
        if not check.ok:
            return _refused(
                CheckpointVerdict.SIGNATURE_INVALID, _untrusted(index, checkpoint, check)
            )
    pruned: list[PrunedHeads] = []
    lookup_problem: str | None = None
    if pruned_lookup is not None and checkpoints:
        try:
            pruned = list(pruned_lookup(run_id))
        except Exception as error:
            lookup_problem = f"{type(error).__name__}: {error}"
    retired = 0
    for index in range(len(checkpoints) - 1, -1, -1):
        if any(_same_heads(checkpoints[index], item) for item in pruned):
            retired = index + 1
            break
    for offset, segment in ((0, checkpoints[:retired]), (retired, checkpoints[retired:])):
        for position in range(1, len(segment)):
            previous, current = segment[position - 1], segment[position]
            if (
                current.telemetry_sequence < previous.telemetry_sequence
                or current.audit_sequence < previous.audit_sequence
            ):
                number = offset + position + 1
                return _refused(
                    CheckpointVerdict.DIVERGED,
                    f"Checkpoint {number} is shorter than checkpoint {number - 1}: the run was "
                    "replaced between them.",
                )
    return _Assessment(
        refusal=None,
        live=list(checkpoints[retired:]),
        retired=list(checkpoints[:retired]),
        pruned=pruned,
        lookup_problem=lookup_problem,
        stamped=stamped,
        verified_stamps=verified_stamps,
    )


def _untrusted(index: int, checkpoint: RunHeadCheckpoint, check: SignatureCheck) -> str:
    if check.failure is SignatureFailure.UNTRUSTED_STAMP:
        return f"Checkpoint {index} cannot be trusted: {check.detail}."
    if check.failure is SignatureFailure.UNTRUSTED_KEY:
        return (
            f"Checkpoint {index} (created {checkpoint.created_at_utc}) cannot be trusted: "
            f"{check.detail}."
        )
    if check.failure is SignatureFailure.WRONG_SIGNER:
        return (
            f'Checkpoint {index} was signed by "{checkpoint.signer_id}" but the verifier '
            f'is "{check.detail}".'
        )
    return (
        f"Checkpoint {index} (created {checkpoint.created_at_utc}) fails its signature: it was "
        "edited, or it was signed with another key."
    )


def _refused(verdict: CheckpointVerdict, detail: str) -> _Assessment:
    return _Assessment(
        refusal=(verdict, detail), live=[], retired=[], pruned=[], lookup_problem=None
    )


def _inspect_for(
    telemetry: TelemetryStore,
    audit: AuditTranscriptStore,
    run_id: str,
    assessment: _Assessment,
    incremental: bool = False,
    scan: LedgerScan | None = None,
) -> RunState:
    if assessment.refusal is not None:
        return RunState(ChainState(None, 0, None, {}), ChainState(None, 0, None, {}))
    newest = assessment.live[-1] if assessment.live else None
    if scan is not None:
        return scan.run_state(
            (newest.telemetry_sequence,) if newest is not None else (),
            (newest.audit_sequence,) if newest is not None else (),
        )
    return inspect_run(
        telemetry,
        audit,
        run_id,
        telemetry_sequences=(newest.telemetry_sequence,) if newest is not None else (),
        audit_sequences=(newest.audit_sequence,) if newest is not None else (),
        incremental=incremental,
    )


def _signed_from(
    state: RunState,
    telemetry: TelemetryStore,
    run_id: str,
    signer: CheckpointSigner,
    now: datetime | None,
    timestamper: TimestampAuthority | None = None,
    trusted_roots: Sequence[Certificate] | None = None,
    prefix: dict[str, Any] | None = None,
) -> RunHeadCheckpoint:
    for label, chain in (("telemetry", state.telemetry), ("audit", state.audit)):
        failure = chain.failure
        if failure is not None:
            raise AgentSdkError(
                "RUN_CHECKPOINT_CHAIN_BROKEN",
                f'The {label} chain of run "{run_id}" is broken at sequence {failure.sequence} '
                f"({failure.kind}): {failure.message} A broken chain is not signed.",
                {"run_id": run_id, "store": label, "sequence": failure.sequence},
            )
    if state.telemetry.sequence == 0 and state.audit.sequence == 0:
        raise AgentSdkError(
            "RUN_CHECKPOINT_RUN_ABSENT",
            f'Run "{run_id}" has no telemetry events and no audit entries, so there is no head '
            "to sign.",
            {"run_id": run_id},
        )
    draft = RunHeadCheckpoint(
        run_id=run_id,
        run_root_label=run_root_label_of(telemetry),
        telemetry_sequence=state.telemetry.sequence,
        telemetry_head=state.telemetry.head,
        audit_sequence=state.audit.sequence,
        audit_head=state.audit.head,
        created_at_utc=(now or datetime.now(UTC)).isoformat(),
        signer_id=signer.signer_id,
        **(prefix or {}),
    )
    if timestamper is not None:
        token = stamp_content(
            draft.content(),
            draft.schema_version,
            timestamper,
            schema_message,
            trusted_roots,
        )
        draft = draft.model_copy(update={"timestamp": token})
    return draft.model_copy(update={"signature": signer.sign(draft.signed_message())})


def _verdict(
    run_id: str,
    checkpoints: Sequence[RunHeadCheckpoint],
    assessment: _Assessment,
    state: RunState,
) -> CheckpointVerification:
    newest = assessment.live[-1] if assessment.live else checkpoints[-1]
    summary: dict[str, Any] = {
        "checkpoints": len(checkpoints),
        "checkpointed_telemetry_sequence": newest.telemetry_sequence,
        "checkpointed_audit_sequence": newest.audit_sequence,
        "stamped_checkpoints": assessment.stamped,
        "verified_timestamps": assessment.verified_stamps,
    }
    if assessment.refusal is not None:
        return CheckpointVerification(
            verdict=assessment.refusal[0], detail=assessment.refusal[1], **summary
        )
    for label, chain in (("telemetry", state.telemetry), ("audit", state.audit)):
        failure = chain.failure
        if failure is not None:
            return CheckpointVerification(
                verdict=CheckpointVerdict.CHAIN_BROKEN,
                detail=(
                    f'The {label} chain of run "{run_id}" is broken at sequence '
                    f"{failure.sequence} ({failure.kind}): {failure.message}"
                ),
                **summary,
            )
    current_telemetry, current_audit = state.telemetry.sequence, state.audit.sequence
    summary["current_telemetry_sequence"] = current_telemetry
    summary["current_audit_sequence"] = current_audit
    absent = current_telemetry == 0 and current_audit == 0
    if not assessment.live:
        return _retired_verdict(run_id, assessment, summary, absent)
    stones = _pruned_after(assessment.pruned, newest.created_at_utc)
    if absent and stones:
        return _tombstone_verdict(run_id, newest, stones[-1], summary)
    shortfalls = [
        f"{label} holds {current} of the {recorded} checkpointed {unit}"
        for label, current, recorded, unit in (
            ("the telemetry chain", current_telemetry, newest.telemetry_sequence, "events"),
            ("the audit chain", current_audit, newest.audit_sequence, "entries"),
        )
        if current < recorded
    ]
    if shortfalls:
        lookup = (
            f" The tombstone log could not be read to check whether retention pruned the "
            f"run: {assessment.lookup_problem}."
            if absent and assessment.lookup_problem is not None
            else ""
        )
        return CheckpointVerification(
            verdict=CheckpointVerdict.TRUNCATED,
            detail=f'Run "{run_id}" was truncated after it was checkpointed: '
            + "; ".join(shortfalls)
            + "."
            + lookup,
            **summary,
        )
    rewritten = []
    if state.telemetry.hashes.get(newest.telemetry_sequence) != newest.telemetry_head:
        rewritten.append(
            f"telemetry event {newest.telemetry_sequence} is no longer "
            f"{short_digest(newest.telemetry_head)}"
        )
    if state.audit.hashes.get(newest.audit_sequence) != newest.audit_head:
        rewritten.append(
            f"audit entry {newest.audit_sequence} is no longer {short_digest(newest.audit_head)}"
        )
    if rewritten:
        return CheckpointVerification(
            verdict=CheckpointVerdict.DIVERGED,
            detail=f'Run "{run_id}" was rewritten after it was checkpointed: '
            + "; ".join(rewritten)
            + ".",
            **summary,
        )
    if current_telemetry == newest.telemetry_sequence and current_audit == newest.audit_sequence:
        return CheckpointVerification(
            verdict=CheckpointVerdict.MATCHES,
            detail=(
                f'Run "{run_id}" holds exactly the checkpointed {current_telemetry} telemetry '
                f"events and {current_audit} audit entries."
            ),
            **summary,
        )
    return CheckpointVerification(
        verdict=CheckpointVerdict.ADVANCED,
        detail=(
            f'Run "{run_id}" extends its newest checkpoint by '
            f"{current_telemetry - newest.telemetry_sequence} telemetry events and "
            f"{current_audit - newest.audit_sequence} audit entries; checkpoint it again to "
            "cover them."
        ),
        **summary,
    )


def _retired_verdict(
    run_id: str, assessment: _Assessment, summary: dict[str, Any], absent: bool
) -> CheckpointVerification:
    last = assessment.retired[-1]
    stone = next(item for item in reversed(assessment.pruned) if _same_heads(last, item))
    if absent:
        return CheckpointVerification(
            verdict=CheckpointVerdict.PRUNED,
            tombstone_signed=stone.authenticated,
            detail=(
                f'Run "{run_id}" was pruned by retention at {stone.pruned_at_utc} '
                f"(tombstone {stone.tombstone_sequence}); the tombstone holds the same final "
                f"heads as the newest checkpoint, {last.telemetry_sequence} telemetry events "
                f"and {last.audit_sequence} audit entries.{_unsigned_note(stone)}"
            ),
            **summary,
        )
    return CheckpointVerification(
        verdict=CheckpointVerdict.NO_CHECKPOINT,
        detail=(
            f'Every checkpoint of run "{run_id}" belongs to an earlier run of that id that '
            f"retention pruned (tombstone {stone.tombstone_sequence}); none covers the run "
            "that exists now, so checkpoint it."
        ),
        **summary,
    )


def _tombstone_verdict(
    run_id: str, newest: RunHeadCheckpoint, stone: PrunedHeads, summary: dict[str, Any]
) -> CheckpointVerification:
    shortfalls = [
        f"{label} held {current} of the {recorded} checkpointed {unit}"
        for label, current, recorded, unit in (
            ("the telemetry chain", stone.telemetry_sequence, newest.telemetry_sequence, "events"),
            ("the audit chain", stone.audit_sequence, newest.audit_sequence, "entries"),
        )
        if current < recorded
    ]
    if shortfalls:
        return CheckpointVerification(
            verdict=CheckpointVerdict.TRUNCATED,
            detail=(
                f'Run "{run_id}" was truncated before retention pruned it (tombstone '
                f"{stone.tombstone_sequence}): " + "; ".join(shortfalls) + "."
            ),
            **summary,
        )
    rewritten = []
    if (
        stone.telemetry_sequence == newest.telemetry_sequence
        and stone.telemetry_head != newest.telemetry_head
    ):
        rewritten.append(
            f"the final telemetry event is {short_digest(stone.telemetry_head)}, not "
            f"{short_digest(newest.telemetry_head)}"
        )
    if stone.audit_sequence == newest.audit_sequence and stone.audit_head != newest.audit_head:
        rewritten.append(
            f"the final audit entry is {short_digest(stone.audit_head)}, "
            f"not {short_digest(newest.audit_head)}"
        )
    if rewritten:
        return CheckpointVerification(
            verdict=CheckpointVerdict.DIVERGED,
            detail=(
                f'Run "{run_id}" was rewritten before retention pruned it (tombstone '
                f"{stone.tombstone_sequence}): " + "; ".join(rewritten) + "."
            ),
            **summary,
        )
    grown = (
        stone.telemetry_sequence - newest.telemetry_sequence,
        stone.audit_sequence - newest.audit_sequence,
    )
    return CheckpointVerification(
        verdict=CheckpointVerdict.PRUNED,
        tombstone_signed=stone.authenticated,
        detail=(
            f'Run "{run_id}" was pruned by retention at {stone.pruned_at_utc} (tombstone '
            f"{stone.tombstone_sequence}) after growing by {grown[0]} telemetry events and "
            f"{grown[1]} audit entries beyond its newest checkpoint; those events are gone "
            f"and can no longer be checked against it.{_unsigned_note(stone)}"
        ),
        **summary,
    )


def _unsigned_note(stone: PrunedHeads) -> str:
    if stone.authenticated:
        return " The tombstone's signature was verified."
    return (
        " The tombstone was not checked against a signature, so only the retention log's own "
        "word vouches for the deletion; pass a verifier to pruned_heads_lookup to require one."
    )


def _pruned_after(pruned: Sequence[PrunedHeads], created_at_utc: str) -> list[PrunedHeads]:
    try:
        created = datetime.fromisoformat(created_at_utc)
    except ValueError:
        return []
    later: list[PrunedHeads] = []
    for item in pruned:
        try:
            if datetime.fromisoformat(item.pruned_at_utc) >= created:
                later.append(item)
        except ValueError:
            continue
    return later
