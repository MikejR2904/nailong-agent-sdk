# Copyright (c) 2026 David Michael Indraputra

"""Signed Merkle tree heads over a run's ledgers, with inclusion and extension proofs.

The telemetry and audit ledgers chain each record to the one before. A verifier holding a signed
head (size and Merkle root of the record hashes) can later check, without reading the whole log,
that one record is in the log (inclusion proof) and that a newer head extends an older one
(extension proof). Checking the log itself against a head detects a truncation, a rewrite and a
reseal. Heads are kept in a ``CheckpointSink`` outside the run root and signed with any
``CheckpointSigner``; an asymmetric signer lets a verifier hold no secret.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from pydantic import Field, ValidationError

from ..foundations.contracts import StrictModel
from ..foundations.errors import AgentSdkError
from ..foundations.jcs import schema_message
from .audit_log import AuditTranscriptStore
from .merkle import MerkleAccumulator, MerkleTree, verify_consistency, verify_inclusion
from .run_checkpoints import CheckpointSigner, CheckpointSink
from .signed_records import SignatureCheck, SignatureFailure, check_signature
from .telemetry_models import ChainBreak
from .telemetry_store import TelemetryStore
from .timestamp import (
    DEFAULT_MAX_SKEW_SECONDS,
    TimestampAuthority,
    TimestampToken,
    stamp_content,
)

if TYPE_CHECKING:
    from cryptography.x509 import Certificate

    from .ledger_scan import LedgerScan

TREE_HEAD_SCHEMAS = ("agent-sdk-merkle-tree-head-v1", "agent-sdk-merkle-tree-head-v2")
TREE_HEAD_SCHEMA = TREE_HEAD_SCHEMAS[-1]
STORES = ("telemetry", "audit")


def tree_head_name(run_id: str, store: str) -> str:
    return f"{run_id}.{store}.merkle"


class TreeHeadVerdict(StrEnum):
    MATCHES = "matches"
    ADVANCED = "advanced"
    TRUNCATED = "truncated"
    DIVERGED = "diverged"
    CHAIN_BROKEN = "chain-broken"
    SIGNATURE_INVALID = "signature-invalid"
    MISBOUND = "misbound"
    FORKED = "forked"
    NO_HEAD = "no-head"
    UNREADABLE = "unreadable"


class ConsistencyProof(StrictModel):
    first_size: int = Field(ge=1)
    second_size: int = Field(ge=1)
    hashes: list[str] = Field(default_factory=list)


class MerkleTreeHead(StrictModel):
    schema_version: str = TREE_HEAD_SCHEMA
    name: str = Field(min_length=1)
    size: int = Field(ge=0)
    root: str = Field(min_length=64, max_length=64)
    published_at_utc: str
    signer_id: str
    signature: str = ""
    timestamp: TimestampToken | None = None
    extension: ConsistencyProof | None = None

    def signed_message(self) -> bytes:
        unsigned = self.model_copy(update={"signature": ""}).model_dump(mode="json")
        if unsigned.get("timestamp") is None:
            unsigned.pop("timestamp", None)
        unsigned.pop("extension", None)
        return schema_message(self.schema_version, unsigned)

    def content(self) -> dict[str, Any]:
        """The record as a trusted timestamp covers it, without the extension proof.

        The proof is not signed. It does not need to be: it is checked against the roots of this
        head and of an earlier one, both signed, so a changed proof fails to verify.
        """

        content = self.model_dump(mode="json")
        content.pop("extension", None)
        return content


class TreeHeadVerification(StrictModel):
    verdict: TreeHeadVerdict
    heads: int = Field(default=0, ge=0)
    published_size: int = Field(default=0, ge=0)
    current_size: int = Field(default=0, ge=0)
    stamped_heads: int = Field(default=0, ge=0)
    verified_timestamps: int = Field(default=0, ge=0)
    extensions: int = Field(default=0, ge=0)
    detail: str

    @property
    def ok(self) -> bool:
        return self.verdict in {TreeHeadVerdict.MATCHES, TreeHeadVerdict.ADVANCED}


class InclusionProof(StrictModel):
    index: int = Field(ge=0)
    size: int = Field(ge=1)
    hashes: list[str] = Field(default_factory=list)


class ProofCheck(StrictModel):
    ok: bool
    detail: str


def leaf_data(record_hash: str) -> bytes:
    try:
        return bytes.fromhex(record_hash)
    except ValueError as error:
        raise ValueError(
            f"A record hash must be hexadecimal, got {record_hash[:20]!r}: {error}"
        ) from error


def run_hashes(
    telemetry: TelemetryStore, audit: AuditTranscriptStore, run_id: str
) -> dict[str, list[str]]:
    return {
        "telemetry": [event.integrity_hash for event in telemetry.iter_events(run_id)],
        "audit": [entry.integrity_hash for entry in audit.iter_entries(run_id)],
    }


def sign_tree_head(
    size: int,
    root: bytes,
    sink: CheckpointSink,
    name: str,
    signer: CheckpointSigner,
    *,
    now: datetime | None = None,
    timestamper: TimestampAuthority | None = None,
    trusted_roots: Sequence[Certificate] | None = None,
    extension: ConsistencyProof | None = None,
) -> MerkleTreeHead:
    draft = MerkleTreeHead(
        name=name,
        size=size,
        root=root.hex(),
        published_at_utc=(now or datetime.now(UTC)).isoformat(),
        signer_id=signer.signer_id,
        extension=extension,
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
    head = draft.model_copy(update={"signature": signer.sign(draft.signed_message())})
    sink.append(name, head.model_dump_json())
    return head


def publish_tree_head(
    hashes: Sequence[str],
    sink: CheckpointSink,
    name: str,
    signer: CheckpointSigner,
    *,
    now: datetime | None = None,
    timestamper: TimestampAuthority | None = None,
    trusted_roots: Sequence[Certificate] | None = None,
) -> MerkleTreeHead:
    accumulator = MerkleAccumulator()
    for item in hashes:
        accumulator.append(leaf_data(item))
    return sign_tree_head(
        accumulator.size,
        accumulator.root(),
        sink,
        name,
        signer,
        now=now,
        timestamper=timestamper,
        trusted_roots=trusted_roots,
        extension=_extension_from_last(sink, name, hashes, accumulator.size),
    )


def _extension_from_last(
    sink: CheckpointSink, name: str, hashes: Sequence[str], size: int
) -> ConsistencyProof | None:
    """The proof that a head of ``size`` records extends the last one published, if there is one.

    With it the published heads alone show the log only ever grew, so that stays checkable when
    the ledger itself has been pruned or is not at hand.
    """

    try:
        last = MerkleTreeHead.model_validate_json(sink.read_all(name)[-1])
    except (IndexError, ValueError, OSError, AgentSdkError):
        return None
    if not 0 < last.size < size <= len(hashes):
        return None
    return prove_extension(hashes, last.size, size)


def publish_run_tree_heads(
    telemetry: TelemetryStore,
    audit: AuditTranscriptStore,
    run_id: str,
    sink: CheckpointSink,
    signer: CheckpointSigner,
    *,
    now: datetime | None = None,
    timestamper: TimestampAuthority | None = None,
    trusted_roots: Sequence[Certificate] | None = None,
) -> dict[str, MerkleTreeHead]:
    telemetry_break = telemetry.chain_break(run_id)
    audit_break = audit.chain_break(run_id)
    for label, broken in (("telemetry", telemetry_break), ("audit", audit_break)):
        if broken is not None:
            raise AgentSdkError(
                "TREE_HEAD_CHAIN_BROKEN",
                f'The {label} chain of run "{run_id}" is broken at sequence {broken.sequence} '
                f"({broken.kind}): {broken.message} A broken ledger is never signed.",
                {"run_id": run_id, "store": label},
            )
    hashes = run_hashes(telemetry, audit, run_id)
    return {
        store: publish_tree_head(
            hashes[store],
            sink,
            tree_head_name(run_id, store),
            signer,
            now=now,
            timestamper=timestamper,
            trusted_roots=trusted_roots,
        )
        for store in STORES
    }


def verify_tree_heads(
    hashes: Sequence[str],
    sink: CheckpointSink,
    name: str,
    verifier: CheckpointSigner,
    *,
    trusted_roots: Sequence[Certificate] | None = None,
    max_skew_seconds: float = DEFAULT_MAX_SKEW_SECONDS,
) -> TreeHeadVerification:
    try:
        lines = sink.read_all(name)
    except (OSError, AgentSdkError) as error:
        return _verdict(
            TreeHeadVerdict.UNREADABLE,
            f'The tree heads of "{name}" cannot be read at {sink.location(name)}: '
            f"{type(error).__name__}: {error}",
        )
    if not lines:
        return _verdict(
            TreeHeadVerdict.NO_HEAD,
            f'No tree head of "{name}" exists at {sink.location(name)}, so the ledger is '
            "tamper-evident only: its tail and its whole chain can be rewritten undetected.",
        )
    heads: list[MerkleTreeHead] = []
    stamped = verified = 0
    for number, line in enumerate(lines, start=1):
        try:
            head = MerkleTreeHead.model_validate_json(line)
        except (ValueError, ValidationError) as error:
            return _verdict(
                TreeHeadVerdict.UNREADABLE,
                f'Tree head {number} of "{name}" is not a valid record: '
                f"{type(error).__name__}: {error}",
                heads=len(heads),
            )
        if head.schema_version not in TREE_HEAD_SCHEMAS:
            return _verdict(
                TreeHeadVerdict.SIGNATURE_INVALID,
                f'Tree head {number} of "{name}" has schema_version "{head.schema_version}", '
                f"expected one of {list(TREE_HEAD_SCHEMAS)}.",
                heads=len(heads),
            )
        check = check_signature(
            head,
            verifier,
            claimed_utc=head.published_at_utc,
            content=head.content(),
            trusted_roots=trusted_roots,
            max_skew_seconds=max_skew_seconds,
        )
        stamped += check.stamped
        verified += check.stamp_verified
        if not check.ok:
            return _head_refused(number, name, head, check, len(heads))
        mismatch = _binding_problem(head, name)
        if mismatch is not None:
            return _verdict(
                TreeHeadVerdict.MISBOUND,
                f'Tree head {number} of "{name}" is validly signed but {mismatch}: it '
                "was copied from another ledger or signer.",
                heads=len(heads),
            )
        heads.append(head)
    fork = _fork_problem(heads, verifier)
    if fork is not None:
        return _verdict(TreeHeadVerdict.FORKED, fork[0], heads=len(heads), extensions=fork[1])
    proven = _proven_extensions(heads)
    tree = MerkleTree([leaf_data(item) for item in hashes])
    current = tree.size
    for number, head in enumerate(heads, start=1):
        counts = {
            "extensions": proven,
            "heads": len(heads),
            "published_size": head.size,
            "current_size": current,
            "stamped_heads": stamped,
            "verified_timestamps": verified,
        }
        if current < head.size:
            return _verdict(
                TreeHeadVerdict.TRUNCATED,
                f"Tree head {number} covers {head.size} records but the ledger holds {current}: "
                f"{head.size - current} newest records were removed.",
                **counts,
            )
        if tree.root(head.size).hex() != head.root:
            return _verdict(
                TreeHeadVerdict.DIVERGED,
                f"The first {head.size} records of the ledger no longer hash to the root "
                f"{head.root[:12]} of tree head {number}: the ledger was rewritten or resealed "
                "after it was published.",
                **counts,
            )
    newest = max(heads, key=lambda item: item.size)
    counts = {
        "extensions": proven,
        "heads": len(heads),
        "published_size": newest.size,
        "current_size": current,
        "stamped_heads": stamped,
        "verified_timestamps": verified,
    }
    if current == newest.size:
        return _verdict(
            TreeHeadVerdict.MATCHES,
            f"The ledger holds exactly the {current} published records.",
            **counts,
        )
    return _verdict(
        TreeHeadVerdict.ADVANCED,
        f"The ledger extends the published {newest.size} records by {current - newest.size}; "
        "publish a new head to cover them.",
        **counts,
    )


def verify_run_tree_heads(
    telemetry: TelemetryStore,
    audit: AuditTranscriptStore,
    run_id: str,
    sink: CheckpointSink,
    verifier: CheckpointSigner,
    *,
    trusted_roots: Sequence[Certificate] | None = None,
    scan: LedgerScan | None = None,
) -> dict[str, TreeHeadVerification]:
    if scan is not None and scan.intact:
        chains: dict[str, ChainBreak | None] = {"telemetry": None, "audit": None}
        hashes = scan.hashes()
    else:
        chains = {"telemetry": telemetry.chain_break(run_id), "audit": audit.chain_break(run_id)}
        hashes = run_hashes(telemetry, audit, run_id)
    results: dict[str, TreeHeadVerification] = {}
    for store in STORES:
        outcome = verify_tree_heads(
            hashes[store],
            sink,
            tree_head_name(run_id, store),
            verifier,
            trusted_roots=trusted_roots,
        )
        broken = chains[store]
        if broken is not None and outcome.ok:
            outcome = _verdict(
                TreeHeadVerdict.CHAIN_BROKEN,
                f'The {store} chain of run "{run_id}" is broken at sequence {broken.sequence} '
                f"({broken.kind}): {broken.message}",
                heads=outcome.heads,
                published_size=outcome.published_size,
                current_size=outcome.current_size,
            )
        results[store] = outcome
    return results


def verify_head_history(
    sink: CheckpointSink,
    name: str,
    verifier: CheckpointSigner,
    *,
    trusted_roots: Sequence[Certificate] | None = None,
) -> ProofCheck:
    """Check that the heads published for a ledger are one history that only grew, with no ledger.

    Every head must verify under the key and name this ledger, no two heads of one size may have
    different roots, and each proof of extension a head carries must verify against the signed
    roots it joins. This is what remains checkable after retention has removed the ledger. A head
    with no proof is not held against the log, and the detail says how many were proven.
    """

    try:
        lines = sink.read_all(name)
    except (OSError, AgentSdkError) as error:
        return ProofCheck(ok=False, detail=f'The heads of "{name}" cannot be read: {error}')
    if not lines:
        return ProofCheck(ok=False, detail=f'No tree head of "{name}" has been published.')
    heads: list[MerkleTreeHead] = []
    for number, line in enumerate(lines, start=1):
        try:
            head = MerkleTreeHead.model_validate_json(line)
        except (ValueError, ValidationError) as error:
            return ProofCheck(ok=False, detail=f"Tree head {number} is not a valid record: {error}")
        check = check_signature(
            head,
            verifier,
            claimed_utc=head.published_at_utc,
            content=head.content(),
            trusted_roots=trusted_roots,
        )
        if not check.ok or _binding_problem(head, name) is not None:
            return ProofCheck(
                ok=False,
                detail=f'Tree head {number} of "{name}" cannot be trusted: {check.detail}.',
            )
        heads.append(head)
    fork = _fork_problem(heads, verifier)
    if fork is not None:
        return ProofCheck(ok=False, detail=fork[0])
    return ProofCheck(
        ok=True,
        detail=f'{len(heads)} head(s) of "{name}" are one history that only grew; '
        f"{_proven_extensions(heads)} proof(s) of extension verified.",
    )


def prove_extension(
    hashes: Sequence[str], first_size: int, second_size: int | None = None
) -> ConsistencyProof:
    tree = MerkleTree([leaf_data(item) for item in hashes])
    second = tree.size if second_size is None else second_size
    proof = tree.consistency_proof(first_size, second)
    return ConsistencyProof(
        first_size=first_size, second_size=second, hashes=[item.hex() for item in proof]
    )


def verify_extension(
    first: MerkleTreeHead,
    second: MerkleTreeHead,
    proof: ConsistencyProof,
    verifier: CheckpointSigner,
) -> ProofCheck:
    for label, head in (("older", first), ("newer", second)):
        check = check_signature(head, verifier, claimed_utc=head.published_at_utc)
        if check.failure is SignatureFailure.UNTRUSTED_KEY:
            return ProofCheck(
                ok=False, detail=f"The {label} head cannot be trusted: {check.detail}."
            )
        if not check.ok:
            return ProofCheck(
                ok=False,
                detail=f"The {label} head does not carry a valid signature from signer "
                f'"{check.detail}".',
            )
    if first.name != second.name:
        return ProofCheck(
            ok=False,
            detail=f'The older head is of "{first.name}" but the newer is of '
            f'"{second.name}"; an extension is only defined within one ledger.',
        )
    if (proof.first_size, proof.second_size) != (first.size, second.size):
        return ProofCheck(
            ok=False,
            detail=f"The proof is for sizes {proof.first_size} and {proof.second_size} but the "
            f"heads are {first.size} and {second.size}.",
        )
    try:
        steps = [bytes.fromhex(item) for item in proof.hashes]
        good = verify_consistency(
            first.size, second.size, bytes.fromhex(first.root), bytes.fromhex(second.root), steps
        )
    except ValueError as error:
        return ProofCheck(ok=False, detail=f"The proof or a root is not hexadecimal: {error}")
    if good:
        return ProofCheck(
            ok=True,
            detail=f"The newer head ({second.size} records) extends the older ({first.size}); "
            "no record before the older size was changed.",
        )
    return ProofCheck(
        ok=False,
        detail=f"The newer head ({second.size} records) does not extend the older "
        f"({first.size}): the log was rewritten or forked between them.",
    )


def prove_inclusion(hashes: Sequence[str], index: int, size: int | None = None) -> InclusionProof:
    tree = MerkleTree([leaf_data(item) for item in hashes])
    count = tree.size if size is None else size
    path = tree.inclusion_proof(index, count)
    return InclusionProof(index=index, size=count, hashes=[item.hex() for item in path])


def verify_event_inclusion(
    record_hash: str,
    proof: InclusionProof,
    head: MerkleTreeHead,
    verifier: CheckpointSigner,
) -> ProofCheck:
    check = check_signature(head, verifier, claimed_utc=head.published_at_utc)
    if check.failure is SignatureFailure.UNTRUSTED_KEY:
        return ProofCheck(ok=False, detail=f"The head cannot be trusted: {check.detail}.")
    if not check.ok:
        return ProofCheck(
            ok=False,
            detail=f'The head does not carry a valid signature from signer "{check.detail}".',
        )
    if proof.size != head.size:
        return ProofCheck(
            ok=False,
            detail=f"The proof is for a tree of {proof.size} records but the head covers "
            f"{head.size}.",
        )
    try:
        good = verify_inclusion(
            leaf_data(record_hash),
            proof.index,
            proof.size,
            [bytes.fromhex(item) for item in proof.hashes],
            bytes.fromhex(head.root),
        )
    except ValueError as error:
        return ProofCheck(ok=False, detail=f"The record hash, proof or root is invalid: {error}")
    if good:
        return ProofCheck(
            ok=True,
            detail=f"Record {proof.index} is in the {head.size} records covered by the head.",
        )
    return ProofCheck(
        ok=False,
        detail=f"Record {proof.index} with hash {record_hash[:12]} is not in the "
        f"{head.size} records covered by the head.",
    )


def _fork_problem(
    heads: Sequence[MerkleTreeHead], verifier: CheckpointSigner
) -> tuple[str, int] | None:
    """Why the published heads are not one history that only grew, or None if they are.

    Two heads of one size with different roots are two histories. A head that carries a proof of
    extension from an earlier published head must have it verify against the two signed roots.
    Heads that carry no proof are not held against the log: they were published before proofs were
    kept, or with no earlier head to extend.
    """

    by_size: dict[int, MerkleTreeHead] = {}
    for number, head in enumerate(heads, start=1):
        same = by_size.setdefault(head.size, head)
        if same.root != head.root:
            return (
                f'Tree heads of "{head.name}" show two different roots at {head.size} '
                f"records (head {number} and an earlier one): the log has shown two histories.",
                0,
            )
    for number, head in enumerate(heads, start=1):
        proof = head.extension
        earlier = None if proof is None else by_size.get(proof.first_size)
        if proof is None or earlier is None:
            continue
        outcome = verify_extension(earlier, head, proof, verifier)
        if not outcome.ok:
            return (
                f'Tree head {number} of "{head.name}" carries a proof that it extends the head '
                f"of {proof.first_size} records, and the proof fails: {outcome.detail}",
                0,
            )
    return None


def _proven_extensions(heads: Sequence[MerkleTreeHead]) -> int:
    sizes = {head.size for head in heads}
    return sum(
        1 for head in heads if head.extension is not None and head.extension.first_size in sizes
    )


def _binding_problem(head: MerkleTreeHead, name: str) -> str | None:
    if head.name != name:
        return f'names the ledger "{head.name}" instead of "{name}"'
    return None


def _head_refused(
    number: int, name: str, head: MerkleTreeHead, check: SignatureCheck, trusted_heads: int
) -> TreeHeadVerification:
    if check.failure in {SignatureFailure.UNTRUSTED_STAMP, SignatureFailure.UNTRUSTED_KEY}:
        return _verdict(
            TreeHeadVerdict.SIGNATURE_INVALID,
            f'Tree head {number} of "{name}" cannot be trusted: {check.detail}.',
            heads=trusted_heads,
        )
    if check.failure is SignatureFailure.WRONG_SIGNER:
        return _verdict(
            TreeHeadVerdict.MISBOUND,
            f'Tree head {number} of "{name}" is validly signed but names signer '
            f'"{head.signer_id}" instead of "{check.detail}": it was copied from another '
            "ledger or signer.",
            heads=trusted_heads,
        )
    return _verdict(
        TreeHeadVerdict.SIGNATURE_INVALID,
        f'Tree head {number} of "{name}" does not carry a valid signature from signer '
        f'"{check.detail}": it was edited or signed with another key.',
        heads=trusted_heads,
    )


def _verdict(kind: TreeHeadVerdict, detail: str, **counts: int) -> TreeHeadVerification:
    return TreeHeadVerification(verdict=kind, detail=detail, **counts)
