# Copyright (c) 2026 David Michael Indraputra

"""The checks an evidence profile runs on a run: one function per concern, listed in CHECKS.

To add a check, write a function that takes an ``EvidenceContext`` and returns findings, and add
it to ``CHECKS``. A finding's ``check`` name says which function produced it.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any, cast

from ...foundations.contracts import StrictModel
from ...foundations.errors import AgentSdkError
from ...foundations.identifiers import file_safe_name
from ...memory.context_projection import journal_content_hash
from ...observability.attestation import AttestationVerdict, verify_attestations
from ...observability.audit_log import AuditTranscriptStore
from ...observability.clock_check import find_time_regressions, parse_utc
from ...observability.ledger_scan import LedgerScan, scan_ledgers
from ...observability.recorder import RecorderVerdict, compare_with_recorder
from ...observability.run_checkpoints import (
    CheckpointSigner,
    CheckpointVerdict,
    RunHeadCheckpoint,
    TerminalLinkState,
    check_run_heads,
    trusted_prefix_checkpoint,
)
from ...observability.telemetry_store import TelemetryStore
from ...observability.transparency import STORES, verify_run_tree_heads
from ...tools.artifact_anchor import (
    ArtifactAnchorVerdict,
    artifact_anchor_name,
    verify_artifact_anchor,
)
from ...tools.artifact_locations import STORES_DECLARED_EVENT, ArtifactStoreLocation
from ...tools.artifacts import ArtifactStore, DiskDifference
from ..retention import pruned_heads_lookup, tombstoned_handles
from .assurance import Assurance
from .build import Components
from .checks_outside import before_evidence, pruned_note
from .settings import EvidenceSettings


class EvidenceFinding(StrictModel):
    """One check's result.

    ``standing`` is set only when a pass means less than verified: ``not-applicable`` (nothing in
    the run to check), ``unconfigured`` (the profile cannot check it) or ``tolerated`` (a problem
    was found and the profile does not fail the run for it).
    """

    check: str
    ok: bool
    detail: str
    standing: str | None = None


class EvidenceReport(StrictModel):
    run_id: str
    findings: list[EvidenceFinding]
    assurance: Assurance | None = None

    @property
    def ok(self) -> bool:
        return all(item.ok for item in self.findings)


@dataclass(frozen=True)
class EvidenceContext:
    settings: EvidenceSettings
    components: Components
    run_root: Path
    telemetry: TelemetryStore
    audit: AuditTranscriptStore
    run_id: str

    @property
    def verifier(self) -> CheckpointSigner | None:
        ring = self.components.ring
        return ring.verifier() if ring is not None else None

    @cached_property
    def scan(self) -> LedgerScan:
        """Both ledgers read and verified once; every check that needs them reads this."""

        return scan_ledgers(self.telemetry, self.audit, self.run_id, self._resume_point())

    @cached_property
    def journal_entries(self) -> tuple[list[Any], str | None]:
        """The run's journaled calls, read once, and why they could not be read if not."""

        from ...developer_tools.attribute_lineage import _entries
        from ...memory.context_projection import FileToolResultJournal

        if not (self.run_root / ".agent-tool-results").is_dir():
            return [], None
        try:
            journal = FileToolResultJournal(self.run_root, read_only=True)
            return _entries(journal, self.run_id), None
        except ValueError as error:
            return [], str(error)

    @cached_property
    def pruned(self) -> bool:
        """Whether nothing of the run is left here and a tombstone this verifier trusts says so."""

        verifier = self.verifier
        if verifier is None or self.telemetry.run_snapshot_sequence(self.run_id):
            return False
        try:
            return bool(pruned_heads_lookup(self.run_root, verifier)(self.run_id))
        except AgentSdkError:
            return False

    def _resume_point(self) -> RunHeadCheckpoint | None:
        """The newest signed checkpoint with prefix digests, if the profile can verify one."""

        verifier, sink = self.verifier, self.components.sink
        if not self.settings.resume_from_checkpoint or verifier is None or sink is None:
            return None
        return trusted_prefix_checkpoint(
            self.run_id,
            sink,
            verifier,
            pruned_lookup=pruned_heads_lookup(self.run_root, verifier),
            trusted_roots=self.components.roots or None,
        )


type Check = Callable[[EvidenceContext], list[EvidenceFinding]]


def check_ledger_chains(context: EvidenceContext) -> list[EvidenceFinding]:
    findings = []
    for label, broken in (
        ("telemetry-chain", context.scan.telemetry.failure),
        ("audit-chain", context.scan.audit.failure),
    ):
        findings.append(
            EvidenceFinding(
                check=label,
                ok=broken is None,
                detail="intact" if broken is None else f"{broken.kind}: {broken.message}",
            )
        )
    return findings


def check_host_signed(context: EvidenceContext) -> list[EvidenceFinding]:
    verifier, sink, roots = context.verifier, context.components.sink, context.components.roots
    if verifier is None or sink is None:
        return [
            EvidenceFinding(
                check="run-heads",
                ok=True,
                detail="no host-signed checkpoints are configured; the recorder's "
                "attestation is the evidence",
                standing="unconfigured",
            )
        ]
    report = check_run_heads(
        context.telemetry,
        context.audit,
        context.run_id,
        sink,
        verifier,
        pruned_lookup=pruned_heads_lookup(context.run_root, verifier),
        trusted_roots=roots or None,
        scan=context.scan,
    )
    checked = report.verification
    findings = [
        EvidenceFinding(
            check="run-heads", ok=checked.ok, detail=f"{checked.verdict.value}: {checked.detail}"
        ),
        _tombstone_finding(checked),
        _timestamp_finding(context.settings, checked),
        EvidenceFinding(
            check="terminal-link",
            ok=report.terminal_link.state is not TerminalLinkState.BROKEN,
            detail=f"{report.terminal_link.state.value}: {report.terminal_link.detail}",
        ),
    ]
    if checked.verdict is CheckpointVerdict.PRUNED:
        findings.extend(
            EvidenceFinding(
                check=f"tree-heads:{store}",
                ok=True,
                detail="the run was pruned by retention under an accepted tombstone, so no "
                f"{store} ledger remains to compare with its tree heads",
                standing="not-applicable",
            )
            for store in STORES
        )
        return findings
    results = verify_run_tree_heads(
        context.telemetry,
        context.audit,
        context.run_id,
        sink,
        verifier,
        trusted_roots=roots or None,
        scan=context.scan,
    )
    findings.extend(
        EvidenceFinding(
            check=f"tree-heads:{store}", ok=item.ok, detail=f"{item.verdict.value}: {item.detail}"
        )
        for store, item in results.items()
    )
    return findings


def _tombstone_finding(checked: Any) -> EvidenceFinding:
    if checked.verdict is not CheckpointVerdict.PRUNED:
        return EvidenceFinding(
            check="signed-tombstones",
            ok=True,
            detail="no prune to vouch for",
            standing="not-applicable",
        )
    return EvidenceFinding(
        check="signed-tombstones",
        ok=bool(checked.tombstone_signed),
        detail="the prune is vouched for by a verified signature"
        if checked.tombstone_signed
        else "the run was pruned and no verified signature vouches for it",
    )


def _timestamp_finding(settings: EvidenceSettings, checked: Any) -> EvidenceFinding:
    if not settings.require_timestamps:
        return EvidenceFinding(
            check="timestamps",
            ok=True,
            detail=f"{checked.verified_timestamps} of {checked.stamped_checkpoints} stamped "
            "checkpoints verified (not required)",
            standing="not-applicable"
            if checked.stamped_checkpoints == 0
            else None
            if checked.verified_timestamps == checked.stamped_checkpoints
            else "tolerated",
        )
    complete = (
        checked.checkpoints > 0
        and checked.stamped_checkpoints == checked.checkpoints
        and checked.verified_timestamps == checked.checkpoints
    )
    return EvidenceFinding(
        check="timestamps",
        ok=complete,
        detail=f"{checked.verified_timestamps} of {checked.checkpoints} checkpoints carry a "
        "verified trusted timestamp",
    )


def check_time_order(context: EvidenceContext) -> list[EvidenceFinding]:
    scan = context.scan
    reports = {
        "telemetry": find_time_regressions(scan.telemetry.times),
        "audit": find_time_regressions(scan.audit.times),
    }
    problems = [
        f"{name}: {item.total_regressions} regression(s), first at sequence "
        f"{item.regressions[0].sequence} ({item.regressions[0].seconds_back:.1f}s back)"
        for name, item in reports.items()
        if item.regressions
    ] + [
        f"{name}: {item.unparsable} time(s) that do not parse"
        for name, item in reports.items()
        if item.unparsable
    ]
    required = context.settings.require_ordered_time
    return [
        EvidenceFinding(
            check="time-order",
            ok=not problems or not required,
            detail="recorded times never run backwards"
            if not problems
            else "; ".join(problems) + ("" if required else " (reported, not required)"),
            standing="tolerated" if problems and not required else None,
        )
    ]


def check_recorder(context: EvidenceContext) -> list[EvidenceFinding]:
    settings, parts = context.settings, context.components
    reader, verifier = parts.reader, parts.recorder_verifier
    if reader is None or verifier is None:
        return [
            EvidenceFinding(
                check="recorder",
                ok=not settings.require_recorder,
                detail="no recorder read token and public key are configured, so the "
                "recorder's copy cannot be compared"
                + ("; the profile requires it" if settings.require_recorder else ""),
            )
        ]
    try:
        comparison = compare_with_recorder(
            context.telemetry, context.audit, context.run_id, reader, verifier
        )
        if all(item.verdict is RecorderVerdict.NO_RECORD for item in comparison.values()) and (
            before_evidence(context)
        ):
            return [
                EvidenceFinding(
                    check="recorder",
                    ok=True,
                    detail="the run says it began before evidence was kept outside, and the "
                    "recorder holds none of it; only the local checkpoints speak for it",
                    standing="not-applicable",
                )
            ]
        pruned = pruned_note(context, comparison)
        if pruned is not None:
            return [EvidenceFinding(check="recorder", ok=True, detail=pruned, standing="tolerated")]
        strict = settings.require_final_attestation
        unsent = [
            store
            for store, item in comparison.items()
            if strict and item.verdict is RecorderVerdict.ADVANCED
        ]
        findings = [
            EvidenceFinding(
                check="recorder",
                ok=all(item.ok for item in comparison.values()) and not unsent,
                detail="; ".join(
                    f"{store}: {item.verdict.value}" for store, item in comparison.items()
                )
                + (
                    f"; the {', '.join(unsent)} ledger holds records the recorder never "
                    "received, which a profile that requires a final attestation does not allow"
                    if unsent
                    else ""
                ),
                standing="tolerated"
                if all(item.ok for item in comparison.values())
                and not unsent
                and any(item.verdict is RecorderVerdict.ADVANCED for item in comparison.values())
                else None,
            )
        ]
        attested = verify_attestations(
            context.telemetry,
            context.audit,
            context.run_id,
            reader.attestation_lines(context.run_id),
            verifier,
            require_final=strict,
        )
        findings.append(
            EvidenceFinding(
                check="recorder-attestation",
                ok=attested.ok and not (strict and attested.verdict is AttestationVerdict.ADVANCED),
                detail=f"{attested.verdict.value}: {attested.detail}",
            )
        )
        findings.append(_receipt_finding(context))
    except AgentSdkError as error:
        return [
            EvidenceFinding(check="recorder", ok=False, detail=f"{error.code}: {error.message}")
        ]
    return findings


def _receipt_finding(context: EvidenceContext) -> EvidenceFinding:
    reader = context.components.reader
    assert reader is not None
    limit = context.settings.max_receipt_delay_seconds
    skew = context.settings.clock_skew_tolerance_seconds
    late = early = checked = 0
    worst = 0.0
    receipts: dict[str, list[tuple[int, str]]] = {}
    for store in ("telemetry", "audit"):
        entries = reader.entries(context.run_id, store, include_records=False)
        receipts[store] = [
            (item.sequence, item.received_at_utc) for item in entries if item.received_at_utc
        ]
        for item in entries:
            claimed = parse_utc(item.claimed_at_utc or "")
            received = parse_utc(item.received_at_utc or "")
            if claimed is None or received is None:
                continue
            checked += 1
            delay = (received - claimed).total_seconds()
            worst = max(worst, delay)
            late += limit is not None and delay > limit
            early += delay < -skew
    backwards = sum(
        find_time_regressions(items, tolerance_seconds=skew).total_regressions
        for items in receipts.values()
    )
    problems = []
    if late:
        problems.append(
            f"{late} record(s) reached the recorder more than {limit:g}s after they claim"
        )
    if early:
        problems.append(
            f"{early} record(s) claim a time later than the recorder's clock by over {skew:g}s"
        )
    if backwards:
        problems.append(f"the recorder's own receipt times ran backwards {backwards} time(s)")
    return EvidenceFinding(
        check="receipt-times",
        ok=not problems,
        detail="; ".join(problems)
        if problems
        else f"{checked} record(s) checked against the recorder's clock; the longest delay "
        f"between a record's claimed time and its receipt was {worst:.1f}s",
    )


def check_metrics(context: EvidenceContext) -> list[EvidenceFinding]:
    verdict = context.telemetry.verify_metrics(context.run_id)
    return [
        EvidenceFinding(
            check="metrics", ok=verdict.ok, detail=f"{verdict.verdict.value}: {verdict.detail}"
        )
    ]


def check_artifacts(context: EvidenceContext) -> list[EvidenceFinding]:
    workspace = context.run_root / "workspaces" / file_safe_name(context.run_id)
    sink, verifier = context.components.sink, context.verifier
    name = artifact_anchor_name(context.run_id)
    anchored = _anchors_exist(sink, name)
    stores, own_writes, problems = _declared_stores(context)
    if (workspace / ".agent-artifacts").is_dir():
        stores.setdefault(workspace.resolve(), ArtifactStore(workspace, read_only=True))
        own_writes[workspace.resolve()] = None
    elif anchored:
        problems.append(
            f'Anchors of "{name}" exist but the run has no artifact store at "{workspace}": the '
            "store was removed or moved."
        )
    if not stores and not problems:
        undeclared = (context.run_root / ".agent-artifacts").is_dir()
        return [
            EvidenceFinding(
                check="artifact-history",
                ok=True,
                detail="a store exists at the run root but this run declared no write to it, so "
                "none of it is checked as this run's"
                if undeclared
                else "the run wrote no artifact store, so there is nothing to check",
                standing="unsupported" if undeclared else "not-applicable",
            )
        ]
    for directory, store in stores.items():
        history = store.verify_history()
        if not history.ok:
            problems.append(f'the write log of the store at "{directory}": {history.reason}')
    findings = [
        EvidenceFinding(
            check="artifact-history",
            ok=not problems,
            detail="; ".join(problems[:3]) if problems else "intact",
        )
    ]
    if not stores:
        return findings
    findings.append(_deliverables_finding(stores, own_writes))
    anchor_store = stores.get(workspace.resolve())
    if sink is None or verifier is None or anchor_store is None:
        return findings
    result = verify_artifact_anchor(anchor_store, sink, name, verifier)
    writes = bool(anchor_store.paths())
    unanchored_ok = result.verdict is ArtifactAnchorVerdict.NO_ANCHOR and not writes
    findings.append(
        EvidenceFinding(
            check="artifact-anchor",
            ok=result.ok or unanchored_ok,
            detail=f"{result.verdict.value}: {result.detail}",
        )
    )
    return findings


def _declared_stores(
    context: EvidenceContext,
) -> tuple[dict[Path, ArtifactStore], dict[Path, set[int] | None], list[str]]:
    stores: dict[Path, ArtifactStore] = {}
    own_writes: dict[Path, set[int] | None] = {}
    problems: list[str] = []
    for event in context.telemetry.iter_events(context.run_id, event_types={STORES_DECLARED_EVENT}):
        for item in event.payload.get("stores", []):
            try:
                location = ArtifactStoreLocation.model_validate(item)
            except ValueError as error:
                problems.append(
                    f"event {event.sequence}: a declared store cannot be read ({error})"
                )
                continue
            directory = (context.run_root / location.store).resolve()
            if not (directory / ".agent-artifacts").is_dir():
                problems.append(
                    f'the store at "{location.store}" was declared by the run and is gone'
                )
                continue
            store = ArtifactStore(directory, read_only=True, files_root=Path(location.files_root))
            hashes = store.log_hashes()
            if len(hashes) < location.writes or hashes[location.writes - 1] != location.head:
                problems.append(
                    f'the log of the store at "{location.store}" no longer holds the '
                    f"{location.writes} write(s) declared when the run ended"
                )
            stores[directory] = store
            sequences, earlier = location.own_sequences(), own_writes.get(directory, set())
            own_writes[directory] = (
                None if sequences is None or earlier is None else earlier | sequences
            )
    return stores, own_writes, problems


def _deliverables_finding(
    stores: dict[Path, ArtifactStore], own_writes: dict[Path, set[int] | None]
) -> EvidenceFinding:
    """Compare the run's files with the disk; in a store several runs share, only its own."""

    compared = 0
    superseded: list[str] = []
    differences: list[DiskDifference] = []
    for directory, store in stores.items():
        sequences = own_writes.get(directory)
        if sequences is None:
            compared += len(store.paths(limit=sys.maxsize))
            differences.extend(store.verify_on_disk())
            continue
        checked = store.verify_writes(sequences)
        compared += checked.compared
        superseded.extend(checked.superseded)
        differences.extend(checked.differences)
    later = (
        f"{len(superseded)} file(s) this run wrote have a later recorded write and were left to it"
        if superseded
        else ""
    )
    if not compared:
        return EvidenceFinding(
            check="deliverables",
            ok=True,
            detail=later or "the run recorded no written file, so there is nothing to compare",
            standing="not-applicable",
        )
    if not differences:
        return EvidenceFinding(
            check="deliverables",
            ok=True,
            detail=f"{compared} file(s) on disk match the last write recorded for each"
            + (f"; {later}" if later else ""),
        )
    shown = "; ".join(item.detail for item in differences[:3])
    more = f" (and {len(differences) - 3} more)" if len(differences) > 3 else ""
    return EvidenceFinding(
        check="deliverables",
        ok=False,
        detail=f"{len(differences)} of {compared} file(s) differ from the record: {shown}{more} "
        "No recorded write explains this; an edit you made by hand reads the same as tampering."
        + (f" {later[0].upper()}{later[1:]}." if later else ""),
    )


def _anchors_exist(sink: Any, name: str) -> bool:
    if sink is None:
        return False
    try:
        return bool(sink.read_all(name))
    except (OSError, AgentSdkError):
        return False


def check_journal(context: EvidenceContext) -> list[EvidenceFinding]:
    journal_root = context.run_root.resolve() / ".agent-tool-results"
    committed: dict[str, str] = {}
    uncommitted = 0
    scan = context.scan
    results = (
        scan.tool_results
        if scan.audit.failure is None
        else [
            item
            for item in context.audit.iter_entries(context.run_id)
            if item.event_type == "tool-result"
        ]
    )
    for entry in results:
        handle = entry.payload.get("result_handle_id")
        digest = entry.payload.get("result_content_hash")
        if not isinstance(handle, str):
            continue
        if isinstance(digest, str):
            committed[handle] = digest
        else:
            uncommitted += 1
    problems: list[str] = []
    pruned = 0
    tombstoned: dict[str, Any] | None = None
    for handle, digest in committed.items():
        try:
            actual = journal_content_hash(journal_root, handle)
        except ValueError as error:
            if tombstoned is None:
                try:
                    tombstoned = tombstoned_handles(context.run_root)
                except AgentSdkError:
                    tombstoned = {}
            record = tombstoned.get(handle)
            if record is not None and record.content_hash == digest:
                pruned += 1
            else:
                problems.append(f'"{handle}": {error}')
            continue
        if actual != digest:
            problems.append(f'"{handle}" no longer hashes to what the ledger committed')
    note = (
        f"; {uncommitted} result(s) predate hash commitments and were not checked"
        if uncommitted
        else ""
    )
    detail = (
        "; ".join(problems[:3]) + (f" and {len(problems) - 3} more" if len(problems) > 3 else "")
        if problems
        else f"{len(committed) - pruned} committed result(s) match the journal, {pruned} "
        f"pruned under a tombstone{note}"
    )
    return [EvidenceFinding(check="tool-result-journal", ok=not problems, detail=detail)]


def check_model_record(context: EvidenceContext) -> list[EvidenceFinding]:
    from ...developer_tools.model_record import verify_model_record

    report = verify_model_record(context.run_root, context.run_id)
    if report.turns == 0 and report.failed_calls == 0:
        return []
    return [
        EvidenceFinding(
            check="model-record",
            ok=report.ok,
            detail=report.summary
            if report.ok
            else f"{len(report.problems)} problem(s); first: {report.problems[0].detail}",
        )
    ]


def check_approvals(context: EvidenceContext) -> list[EvidenceFinding]:
    from ...observability.ed25519 import Ed25519Signer
    from ...observability.signed_records import check_signature
    from ...observability.telemetry_models import TelemetryAuthority
    from ...tools.approvals import ApprovalEvent, ApprovalEventKind
    from ...tools.decision_signatures import request_decision_message

    events: list[tuple[int, ApprovalEvent]] = []
    stored_at: dict[int, str] = {}
    problems: list[str] = []
    after = 0
    while page := context.telemetry.list_events(
        context.run_id, after_sequence=after, limit=250, event_type_prefix="approval."
    ):
        for stored in page:
            after = stored.sequence
            if stored.event_type != f"approval.{stored.payload.get('kind')}" or stored.payload.get(
                "kind"
            ) not in {item.value for item in ApprovalEventKind}:
                continue
            try:
                events.append((stored.sequence, ApprovalEvent.model_validate(stored.payload)))
                stored_at[stored.sequence] = stored.occurred_at_utc
            except ValueError as error:
                problems.append(f"event {stored.sequence} is not an approval event: {error}")
    if not events and not problems:
        return []
    verifier = context.verifier
    signed = unsigned = 0
    for sequence, event in events:
        if event.signature is None or event.signer_id is None:
            unsigned += 1
            continue
        signed += 1
        if verifier is None:
            continue
        check = check_signature(cast(Any, event), verifier, claimed_utc=stored_at[sequence])
        if not check.ok:
            problems.append(
                f"event {sequence}: {check.failure.value if check.failure else ''} ({check.detail})"
            )
    if signed and unsigned:
        problems.append(f"{unsigned} approval event(s) are unsigned among {signed} signed")
    if context.settings.require_signed_approvals and unsigned:
        problems.append(f"{unsigned} approval event(s) are unsigned and signatures are required")
    if context.settings.require_signed_approvals and signed and verifier is None:
        problems.append("signatures are required but no host key is configured to verify them")
    findings = [
        EvidenceFinding(
            check="approval-signatures",
            ok=not problems,
            detail="; ".join(problems[:3])
            if problems
            else f"{signed} of {len(events)} approval events carry a host signature that "
            + ("holds" if verifier is not None else "was not checked: no host key is configured"),
        )
    ]
    keys = {
        who: Ed25519Signer(public_key=Path(path).read_text(encoding="utf-8").strip(), signer_id=who)
        for who, path in context.settings.approver_public_keys.items()
    }
    if keys:
        deciders: list[str] = []
        confirmed = 0
        for sequence, event in events:
            if (
                event.kind is not ApprovalEventKind.GRANTED
                or event.decision_authority is not TelemetryAuthority.HUMAN
            ):
                continue
            who = event.decided_by or ""
            key = keys.get(who)
            if key is None:
                deciders.append(f'event {sequence}: no key is registered for "{who}"')
            elif event.decision_signature is None:
                deciders.append(f'event {sequence}: the grant by "{who}" is not signed')
            else:
                request = _request_of(event)
                if key.verify(
                    request_decision_message(request, True, who), event.decision_signature
                ):
                    confirmed += 1
                else:
                    deciders.append(
                        f'event {sequence}: the signature of "{who}" does not match the grant'
                    )
        findings.append(
            EvidenceFinding(
                check="approver-signatures",
                ok=not deciders,
                detail="; ".join(deciders[:3])
                if deciders
                else f"{confirmed} human grant(s) carry their decider's own signature",
            )
        )
    return findings


def check_delegation_chains(context: EvidenceContext) -> list[EvidenceFinding]:
    from ...observability.keyring import KeyRing
    from ...tools.delegation_receipts import (
        DELEGATION_ACCEPTED_EVENT,
        DelegationReceipt,
        scope_problem,
        verify_chain,
    )
    from ...tools.registry import HarnessToolRegistry

    stored = [
        item
        for item in context.telemetry.list_events(
            context.run_id, limit=1_000, event_types=[DELEGATION_ACCEPTED_EVENT]
        )
    ]
    if not stored:
        return []
    problems: list[str] = []
    if context.settings.delegation_keyring_file is None:
        return [
            EvidenceFinding(
                check="delegation-chain",
                ok=False,
                detail="the run recorded a delegation chain but delegation_keyring_file is not "
                "set, so no signature can be checked",
            )
        ]
    ring = KeyRing.from_file(context.settings.delegation_keyring_file)
    leaves: list[DelegationReceipt] = []
    for item in stored:
        try:
            chain = [DelegationReceipt.model_validate(part) for part in item.payload["chain"]]
        except (KeyError, TypeError, ValueError) as error:
            problems.append(f"event {item.sequence}: the chain cannot be read ({error})")
            continue
        verdict = verify_chain(chain, ring, at=_moment(item.occurred_at_utc))
        problems.extend(f"event {item.sequence}: {text}" for text in verdict.problems[:3])
        if verdict.ok and verdict.leaf_sha256 != item.payload.get("leaf_sha256"):
            problems.append(f"event {item.sequence}: the recorded leaf digest is not the chain's")
        if verdict.ok:
            leaves.append(chain[-1])
    ran = skipped = 0
    if leaves and (context.run_root / ".agent-tool-results").is_dir():
        known = {tool.name: tool for tool in HarnessToolRegistry.default_tools()}
        scope = leaves[-1].scope
        calls, unreadable = context.journal_entries
        if unreadable is not None:
            problems.append(f"the journal cannot be read ({unreadable})")
        for entry in calls:
            registered = known.get(entry.tool)
            if registered is None:
                skipped += 1
                continue
            ran += 1
            targets = tuple(registered.target_arguments)
            paths = [
                value
                for name in targets
                if isinstance(value := entry.arguments.get(name), str) and value.strip()
            ]
            reason = scope_problem(
                scope,
                entry.tool,
                registered.capability,
                registered.side_effect.value,
                paths,
                bool(targets),
            )
            if reason is not None:
                problems.append(f'call "{entry.call_id}" is outside the delegation: {reason}')
        if scope.max_calls is not None and ran > scope.max_calls:
            problems.append(f"{ran} call(s) ran under a delegation of {scope.max_calls}")
    return [
        EvidenceFinding(
            check="delegation-chain",
            ok=not problems,
            detail="; ".join(problems[:3])
            if problems
            else f"{len(stored)} chain(s) verify; {ran} journaled call(s) within the last "
            f"receipt"
            + (f", {skipped} of tools the registry does not know not checked" if skipped else ""),
        )
    ]


def check_approval_plans(context: EvidenceContext) -> list[EvidenceFinding]:
    from ...observability.ed25519 import Ed25519Signer
    from ...tools.approval_plan import (
        PLAN_APPROVED_EVENT,
        ApprovalPlan,
        PlanDecision,
        plan_decision_message,
        rendered_sha256,
    )

    approved: dict[str, tuple[int, ApprovalPlan, PlanDecision]] = {}
    uses: list[tuple[int, str, dict[str, Any], str]] = []
    problems: list[str] = []
    after = 0
    while page := context.telemetry.list_events(
        context.run_id, after_sequence=after, limit=250, event_type_prefix="approval."
    ):
        for stored in page:
            after = stored.sequence
            if stored.event_type == PLAN_APPROVED_EVENT:
                try:
                    plan = ApprovalPlan.model_validate(stored.payload.get("plan"))
                    decision = PlanDecision.model_validate(stored.payload.get("decision"))
                except ValueError as error:
                    problems.append(f"event {stored.sequence} is not a plan approval: {error}")
                    continue
                approved.setdefault(plan.digest, (stored.sequence, plan, decision))
            elif stored.event_type.startswith("approval.") and isinstance(
                stored.payload.get("plan_sha256"), str
            ):
                uses.append(
                    (
                        stored.sequence,
                        stored.payload["plan_sha256"],
                        stored.payload,
                        stored.occurred_at_utc,
                    )
                )
    if not approved and not uses and not problems:
        return []
    keys = {
        who: Ed25519Signer(public_key=Path(path).read_text(encoding="utf-8").strip(), signer_id=who)
        for who, path in context.settings.approver_public_keys.items()
    }
    for digest, (sequence, plan, decision) in approved.items():
        label = f'plan "{plan.plan_id}" (event {sequence})'
        if decision.plan_sha256 != digest:
            problems.append(f"{label}: the approval names plan {decision.plan_sha256[:12]}")
        if decision.rendered_sha256 != rendered_sha256(plan):
            problems.append(f"{label}: the approver saw text other than the plan's rendering")
        if keys:
            key = keys.get(decision.decided_by)
            if key is None:
                problems.append(f'{label}: no key is registered for "{decision.decided_by}"')
            elif decision.signature is None:
                problems.append(f'{label}: the approval by "{decision.decided_by}" is not signed')
            elif not key.verify(
                plan_decision_message(digest, decision.rendered_sha256, decision.decided_by),
                decision.signature,
            ):
                problems.append(f'{label}: the signature of "{decision.decided_by}" does not match')
    granted: dict[str, dict[str, int]] = {}
    for sequence, digest, payload, when in uses:
        if digest not in approved:
            problems.append(f"event {sequence} cites plan {digest[:12]}, which no event approved")
            continue
        first, plan, _decision = approved[digest]
        if sequence < first:
            problems.append(f"event {sequence} uses plan {digest[:12]} before it was approved")
        step = next((item for item in plan.steps if item.id == payload.get("plan_step")), None)
        if step is None:
            problems.append(
                f'event {sequence} names step "{payload.get("plan_step")}" not in the plan'
            )
            continue
        if payload.get("kind") in {"consumed", "used"}:
            counts = granted.setdefault(digest, {})
            counts[step.id] = counts.get(step.id, 0) + 1
            if payload.get("tool") not in {None, step.tool}:
                problems.append(
                    f'event {sequence}: tool "{payload.get("tool")}" ran under step "{step.id}" '
                    f'of tool "{step.tool}"'
                )
            if plan.expires_at_utc is not None and _moment(when) is not None:
                ended = _moment(plan.expires_at_utc)
                if ended is not None and _moment(when) >= ended:
                    problems.append(
                        f"event {sequence}: used after plan expired at {plan.expires_at_utc}"
                    )
    for digest, counts in granted.items():
        plan = approved[digest][1]
        for step in plan.steps:
            if counts.get(step.id, 0) > step.max_calls:
                problems.append(
                    f'plan "{plan.plan_id}": step "{step.id}" used {counts[step.id]} call(s), '
                    f"at most {step.max_calls}"
                )
        if sum(counts.values()) > plan.total_calls:
            problems.append(
                f'plan "{plan.plan_id}": {sum(counts.values())} call(s) used, at most '
                f"{plan.total_calls}"
            )
    total = sum(sum(counts.values()) for counts in granted.values())
    return [
        EvidenceFinding(
            check="approval-plans",
            ok=not problems,
            detail="; ".join(problems[:3])
            if problems
            else f"{len(approved)} plan(s) approved; {total} call(s) used within their steps "
            "and counts",
        )
    ]


def check_verifier_calibration(context: EvidenceContext) -> list[EvidenceFinding]:
    from ...developer_tools.decision_records import verification_records
    from ...observability.signed_records import check_signature
    from ..verifier_calibration import (
        CalibrationRegistry,
        VerifierCalibration,
        calibration_problems,
    )

    settings = context.settings
    records = verification_records(context.run_root, context.run_id)
    if not records:
        return []
    registry = (
        CalibrationRegistry(settings.calibration_directory)
        if settings.calibration_directory is not None
        else None
    )
    required = settings.require_calibrated_verifiers
    problems: list[str] = []
    cited = uncited = 0
    loaded: dict[str, VerifierCalibration] = {}
    if required and (registry is None or settings.calibration_requirements is None):
        problems.append(
            "calibrated verifiers are required but calibration_directory or "
            "calibration_requirements is not set"
        )
    for record in records:
        who = record.gate_id or record.verifier_id or "a gate"
        if record.calibration_sha256 is None:
            uncited += 1
            if required:
                problems.append(f"verdict {record.sequence} by {who} cites no calibration record")
            continue
        cited += 1
        if registry is None:
            problems.append(
                f"verdict {record.sequence} cites calibration {record.calibration_sha256[:12]} "
                "but no calibration_directory is configured"
            )
            continue
        digest = record.calibration_sha256
        if digest not in loaded:
            try:
                loaded[digest] = registry.get(digest)
            except ValueError as error:
                problems.append(f"verdict {record.sequence} by {who}: {error}")
                continue
        found = loaded[digest]
        if settings.calibration_requirements is not None:
            when = _moment(record.occurred_at_utc)
            for reason in calibration_problems(
                found,
                settings.calibration_requirements,
                verifier_id=found.verifier_id,
                subject_sha256=found.subject_sha256,
                at=when,
            ):
                problems.append(f"verdict {record.sequence} by {who}: {reason}")
        if found.signature is None or found.signer_id is None:
            if settings.require_signed_calibrations:
                problems.append(f"calibration {digest[:12]} is not signed")
        elif context.verifier is not None:
            check = check_signature(
                cast(Any, found), context.verifier, claimed_utc=found.calibrated_at_utc
            )
            if not check.ok:
                problems.append(
                    f"calibration {digest[:12]}: "
                    f"{check.failure.value if check.failure else ''} ({check.detail})"
                )
        elif settings.require_signed_calibrations:
            problems.append("signed calibrations are required but no host key is configured")
    return [
        EvidenceFinding(
            check="verifier-calibration",
            ok=not problems,
            detail="; ".join(dict.fromkeys(problems[:3]))
            if problems
            else f"{cited} of {len(records)} verdict(s) cite a calibration record that meets the "
            f"standard{'' if not uncited else f'; {uncited} cite none'}",
        )
    ]


def _moment(value: str | None) -> Any:
    from datetime import datetime

    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def _request_of(event: Any) -> Any:
    from ...tools.approvals import ApprovalRequest

    return ApprovalRequest(
        approval_id=event.approval_id or "unknown",
        run_id=event.run_id,
        node_id=event.node_id,
        capability=event.capability,
        reason="recorded",
        arguments_digest=event.arguments_digest,
        required_class=event.required_class,
        required_rule=event.required_rule,
    )


CHECKS: tuple[Check, ...] = (
    check_ledger_chains,
    check_host_signed,
    check_time_order,
    check_recorder,
    check_metrics,
    check_artifacts,
    check_journal,
    check_model_record,
    check_approvals,
    check_approval_plans,
    check_delegation_chains,
    check_verifier_calibration,
)
