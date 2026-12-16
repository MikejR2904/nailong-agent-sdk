# Copyright (c) 2026 David Michael Indraputra

"""Independent witnesses that cosign a log's tree heads only if each extends the last they saw.

A signed tree head says what the log's operator claims. Nothing stops an operator who holds the
signing key from showing one head to one reader and a different head to another, or from rolling
the log back. A witness keeps the last head it cosigned for each ledger and cosigns a new one only
if it is the same head, or a larger one that a consistency proof shows extends it. A reader who
requires ``k`` witnesses then knows that ``k`` parties who do not share a key saw one history, so a
rollback, a rewrite or a fork after the cosignature shows up as a root that no longer matches.

A witness here is a local object with its own key and its own state directory; run it in another
account or on another host to make it independent. There is no network protocol in this module.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Sequence
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from pydantic import Field

from ..foundations.atomic_io import replace_atomic, unique_temporary_path
from ..foundations.contracts import StrictModel
from ..foundations.errors import AgentSdkError
from ..foundations.identifiers import file_safe_name
from ..foundations.jcs import schema_message
from .audit_log import AuditTranscriptStore
from .keyring import KeyRing
from .merkle import MerkleTree, verify_consistency
from .signed_records import check_signature
from .signers import CheckpointSigner
from .sinks import CheckpointSink, FileCheckpointSink
from .telemetry_store import TelemetryStore
from .transparency import (
    STORES,
    ConsistencyProof,
    MerkleTreeHead,
    leaf_data,
    prove_extension,
    run_hashes,
    sign_tree_head,
    tree_head_name,
)

COSIGNATURE_SCHEMA = "agent-sdk-tree-head-cosignature-v1"
WITNESS_STATE_SCHEMA = "agent-sdk-witness-state-v1"


class Cosignature(StrictModel):
    """One witness's signature over the name, size and root of a tree head it accepted."""

    schema_version: str = COSIGNATURE_SCHEMA
    name: str = Field(min_length=1)
    size: int = Field(ge=0)
    root: str = Field(min_length=64, max_length=64)
    cosigned_at_utc: str
    signer_id: str
    signature: str = ""

    def signed_message(self) -> bytes:
        unsigned = self.model_copy(update={"signature": ""}).model_dump(mode="json")
        return schema_message(self.schema_version, unsigned)


class CosigningWitness:
    """A witness: its signing key, the key of the log it watches, and where it remembers heads."""

    def __init__(
        self, signer: CheckpointSigner, log_verifier: CheckpointSigner, state_directory: Path
    ) -> None:
        self._signer = signer
        self._log_verifier = log_verifier
        self._directory = Path(state_directory)
        self._lock = threading.Lock()

    @property
    def witness_id(self) -> str:
        return self._signer.signer_id

    def last_seen(self, name: str) -> tuple[int, str] | None:
        """The size and root of the last head this witness cosigned for ``name``, if any."""

        path = self._state_path(name)
        if not path.is_file():
            return None
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
            return int(state["size"]), str(state["root"])
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise AgentSdkError(
                "COSIGN_STATE_UNREADABLE",
                f'The state of witness "{self.witness_id}" for "{name}" at "{path}" cannot be '
                f"read ({type(error).__name__}: {error}), so it will not cosign: a witness with "
                "no memory would accept a rollback.",
                {"path": str(path)},
            ) from error

    def cosign(
        self,
        head: MerkleTreeHead,
        proof: ConsistencyProof | None = None,
        *,
        now: datetime | None = None,
    ) -> Cosignature:
        """Cosign ``head`` if the log's key signed it and it follows what this witness last saw.

        The first head for a name is accepted on trust. A later head must have the same size and
        root, or be larger with a consistency proof from the last one; a smaller size is a
        rollback and a same size with another root is a fork, and each is refused and recorded.
        """

        check = check_signature(head, self._log_verifier, claimed_utc=head.published_at_utc)
        if not check.ok:
            raise AgentSdkError(
                "COSIGN_UNTRUSTED_HEAD",
                f'Witness "{self.witness_id}" refused the head of "{head.name}": its signature '
                f"does not verify under the log key ({check.failure.value if check.failure else ''}"
                f"{': ' + check.detail if check.detail else ''}).",
                {"name": head.name},
            )
        with self._lock:
            self._require_extension(head, proof)
            self._remember(head)
        cosignature = Cosignature(
            name=head.name,
            size=head.size,
            root=head.root,
            cosigned_at_utc=(now or datetime.now(UTC)).isoformat(),
            signer_id=self.witness_id,
        )
        return cosignature.model_copy(
            update={"signature": self._signer.sign(cosignature.signed_message())}
        )

    def _require_extension(self, head: MerkleTreeHead, proof: ConsistencyProof | None) -> None:
        seen = self.last_seen(head.name)
        if seen is None:
            return
        size, root = seen
        if head.size < size:
            self._record_refusal(head, size, root, "rollback")
            raise AgentSdkError(
                "COSIGN_ROLLBACK",
                f'Witness "{self.witness_id}" refused "{head.name}": the head has {head.size} '
                f"record(s) but this witness already cosigned {size}, so the log was rolled back.",
                {"name": head.name, "seen_size": size, "head_size": head.size},
            )
        if head.size == size:
            if head.root != root:
                self._record_refusal(head, size, root, "fork")
                raise AgentSdkError(
                    "COSIGN_EQUIVOCATION",
                    f'Witness "{self.witness_id}" refused "{head.name}": at {size} record(s) it '
                    f"cosigned root {root[:12]} and is now shown root {head.root[:12]}, so the "
                    "log has shown two histories.",
                    {"name": head.name, "size": size},
                )
            return
        if size == 0:
            return
        if proof is None:
            raise AgentSdkError(
                "COSIGN_NO_PROOF",
                f'Witness "{self.witness_id}" needs a consistency proof from {size} to '
                f'{head.size} record(s) of "{head.name}" and was given none.',
                {"name": head.name},
            )
        problem = _proof_problem(size, root, head, proof)
        if problem is not None:
            self._record_refusal(head, size, root, "inconsistent")
            raise AgentSdkError(
                "COSIGN_INCONSISTENT",
                f'Witness "{self.witness_id}" refused "{head.name}": {problem}',
                {"name": head.name},
            )

    def _remember(self, head: MerkleTreeHead) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        path = self._state_path(head.name)
        temporary = unique_temporary_path(path)
        temporary.write_text(
            json.dumps(
                {
                    "schema_version": WITNESS_STATE_SCHEMA,
                    "name": head.name,
                    "size": head.size,
                    "root": head.root,
                }
            ),
            encoding="utf-8",
        )
        replace_atomic(temporary, path)

    def _record_refusal(self, head: MerkleTreeHead, size: int, root: str, kind: str) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        path = self._directory / f"{file_safe_name(head.name)}.refusals.jsonl"
        line = json.dumps(
            {
                "kind": kind,
                "name": head.name,
                "seen": {"size": size, "root": root},
                "shown": {"size": head.size, "root": head.root, "signer_id": head.signer_id},
                "at": datetime.now(UTC).isoformat(),
            }
        )
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def _state_path(self, name: str) -> Path:
        return self._directory / f"{file_safe_name(name)}.witness.json"


def _proof_problem(
    size: int, root: str, head: MerkleTreeHead, proof: ConsistencyProof
) -> str | None:
    if (proof.first_size, proof.second_size) != (size, head.size):
        return (
            f"the proof is for sizes {proof.first_size} and {proof.second_size}, not {size} "
            f"and {head.size}."
        )
    try:
        good = verify_consistency(
            size,
            head.size,
            bytes.fromhex(root),
            bytes.fromhex(head.root),
            [bytes.fromhex(item) for item in proof.hashes],
        )
    except ValueError as error:
        return f"the proof or a root is not hexadecimal ({error})."
    return None if good else f"the head does not extend the {size} record(s) it cosigned."


class CosignOutcome(StrictModel):
    """What one witness did with one head: its cosignature, or why it refused."""

    witness_id: str
    name: str
    cosignature: Cosignature | None = None
    refusal_code: str | None = None
    refusal: str | None = None


def request_cosignatures(
    head: MerkleTreeHead,
    hashes: Sequence[str],
    witnesses: Sequence[CosigningWitness],
    store: CheckpointSink | Path,
    *,
    now: datetime | None = None,
) -> list[CosignOutcome]:
    """Ask each witness to cosign ``head``, giving each the proof from what it last saw.

    ``hashes`` are the record hashes of the ledger the head is over. Every cosignature a witness
    gives is appended to ``store``; a refusal is returned, not raised, since one witness refusing
    is the finding.
    """

    sink = store if not isinstance(store, Path) else FileCheckpointSink(store)
    outcomes: list[CosignOutcome] = []
    for witness in witnesses:
        try:
            seen = witness.last_seen(head.name)
            proof = (
                prove_extension(hashes, seen[0], head.size)
                if seen is not None and 0 < seen[0] < head.size <= len(hashes)
                else None
            )
            cosignature = witness.cosign(head, proof, now=now)
        except AgentSdkError as error:
            outcomes.append(
                CosignOutcome(
                    witness_id=witness.witness_id,
                    name=head.name,
                    refusal_code=error.code,
                    refusal=error.message,
                )
            )
            continue
        sink.append(head.name, cosignature.model_dump_json())
        outcomes.append(
            CosignOutcome(witness_id=witness.witness_id, name=head.name, cosignature=cosignature)
        )
    return outcomes


def cosign_run(
    telemetry: TelemetryStore,
    audit: AuditTranscriptStore,
    run_id: str,
    log_signer: CheckpointSigner,
    witnesses: Sequence[CosigningWitness],
    store: CheckpointSink | Path,
    *,
    now: datetime | None = None,
) -> dict[str, list[CosignOutcome]]:
    """Sign the current head of each of a run's ledgers and have every witness cosign it."""

    hashes = run_hashes(telemetry, audit, run_id)
    memory = _MemorySink()
    results: dict[str, list[CosignOutcome]] = {}
    for kind in STORES:
        tree = MerkleTree([leaf_data(item) for item in hashes[kind]])
        name = tree_head_name(run_id, kind)
        head = sign_tree_head(tree.size, tree.root(), memory, name, log_signer, now=now)
        results[kind] = request_cosignatures(head, hashes[kind], witnesses, store, now=now)
    return results


class _MemorySink:
    def __init__(self) -> None:
        self._records: dict[str, list[str]] = {}

    def location(self, run_id: str) -> str:
        return f"memory:{run_id}"

    def read_all(self, run_id: str) -> list[str]:
        return list(self._records.get(run_id, []))

    def append(self, run_id: str, record: str) -> None:
        self._records.setdefault(run_id, []).append(record)

    def is_inside(self, root: Path) -> bool:
        return False


class CosignatureVerdict(StrEnum):
    COSIGNED = "cosigned"
    UNDER_COSIGNED = "under-cosigned"
    EQUIVOCATION = "equivocation"
    MISMATCH = "mismatch"
    NONE = "none"


class CosignatureCheck(StrictModel):
    """Whether enough independent witnesses cosigned a prefix of the ledger as it is now."""

    verdict: CosignatureVerdict
    required: int = Field(ge=1)
    cosigned_size: int | None = None
    witnesses: list[str] = Field(default_factory=list)
    invalid: int = Field(default=0, ge=0)
    detail: str

    @property
    def ok(self) -> bool:
        return self.verdict is CosignatureVerdict.COSIGNED


def verify_cosignatures(
    name: str,
    cosignatures: Sequence[str | Cosignature],
    ring: KeyRing,
    hashes: Sequence[str],
    required: int,
) -> CosignatureCheck:
    """Check that ``required`` distinct witnesses cosigned one root over a prefix of ``hashes``.

    A cosignature counts when it is for ``name`` and verifies under the witness ring. The largest
    size cosigned by enough witnesses is taken; two valid cosignatures of one size with different
    roots are an equivocation whether or not enough agree. The root over the first ``size``
    records of the ledger must be the cosigned root, so a ledger that was shortened or rewritten
    since is a mismatch, and one that has only grown is not.
    """

    if required < 1:
        raise ValueError("required must be at least 1.")
    verifier = ring.verifier()
    valid: list[Cosignature] = []
    invalid = 0
    for item in cosignatures:
        try:
            record = (
                item if isinstance(item, Cosignature) else Cosignature.model_validate_json(item)
            )
        except ValueError:
            invalid += 1
            continue
        if record.name != name:
            continue
        if check_signature(record, verifier, claimed_utc=record.cosigned_at_utc).ok:
            valid.append(record)
        else:
            invalid += 1
    roots: dict[int, dict[str, set[str]]] = {}
    for record in valid:
        roots.setdefault(record.size, {}).setdefault(record.root, set()).add(record.signer_id)
    for size, by_root in sorted(roots.items()):
        if len(by_root) > 1:
            return CosignatureCheck(
                verdict=CosignatureVerdict.EQUIVOCATION,
                required=required,
                cosigned_size=size,
                witnesses=sorted(w for group in by_root.values() for w in group),
                invalid=invalid,
                detail=f'Witnesses cosigned {len(by_root)} different roots of "{name}" at '
                f"{size} record(s): the log showed them different histories.",
            )
    enough = [
        (size, root, group)
        for size, by_root in roots.items()
        for root, group in by_root.items()
        if len(group) >= required
    ]
    if not enough:
        most = max((len(g) for by in roots.values() for g in by.values()), default=0)
        return CosignatureCheck(
            verdict=CosignatureVerdict.UNDER_COSIGNED if valid else CosignatureVerdict.NONE,
            required=required,
            witnesses=sorted({r.signer_id for r in valid}),
            invalid=invalid,
            detail=f'No head of "{name}" is cosigned by {required} witness(es); the most '
            f"agreeing on one is {most}"
            + (f" ({invalid} cosignature(s) invalid)." if invalid else "."),
        )
    size, root, group = max(enough, key=lambda item: item[0])
    if size > len(hashes):
        return CosignatureCheck(
            verdict=CosignatureVerdict.MISMATCH,
            required=required,
            cosigned_size=size,
            witnesses=sorted(group),
            invalid=invalid,
            detail=f'{len(group)} witness(es) cosigned {size} record(s) of "{name}" but the '
            f"ledger has {len(hashes)}: it was truncated after they saw it.",
        )
    actual = MerkleTree([leaf_data(item) for item in hashes[:size]]).root().hex()
    if actual != root:
        return CosignatureCheck(
            verdict=CosignatureVerdict.MISMATCH,
            required=required,
            cosigned_size=size,
            witnesses=sorted(group),
            invalid=invalid,
            detail=f"{len(group)} witness(es) cosigned root {root[:12]} over the first {size} "
            f'record(s) of "{name}" but the ledger\'s is {actual[:12]}: it was rewritten.',
        )
    return CosignatureCheck(
        verdict=CosignatureVerdict.COSIGNED,
        required=required,
        cosigned_size=size,
        witnesses=sorted(group),
        invalid=invalid,
        detail=f"{len(group)} witness(es) cosigned the first {size} of {len(hashes)} record(s) of "
        f'"{name}", and they are still the first {size}.',
    )
