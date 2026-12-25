# Copyright (c) 2026 David Michael Indraputra

"""Check one run against the checkpoints its own services took, with no evidence profile."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ...foundations.errors import AgentSdkError
from ...observability.run_checkpoints import CheckpointSigner
from .assurance import Assurance, assurance_from, assurance_of
from .build import Components
from .checks import CHECKS, EvidenceContext, EvidenceReport
from .checks_continuity import CONTINUITY_CHECKS
from .settings import EvidenceSettings

if TYPE_CHECKING:
    from ..runtime import AgentRuntimeServices
    from .profile import EvidenceProfile


@dataclass(frozen=True)
class _LocalContext(EvidenceContext):
    local_verifier: CheckpointSigner | None = None

    @property
    def verifier(self) -> CheckpointSigner | None:
        return self.local_verifier


def local_assurance(services: AgentRuntimeServices) -> Assurance | None:
    checkpointer = services.checkpointer
    if checkpointer is None:
        return None
    return assurance_of(checkpointer.sink, checkpointer.signer)


def verify_local_run(
    services: AgentRuntimeServices, run_id: str, evidence: EvidenceProfile | None = None
) -> EvidenceReport:
    """Check a run against its services' checkpoints and, with ``evidence``, against the recorder
    and the model gateway that profile names."""

    checkpointer = services.checkpointer
    if checkpointer is None:
        raise AgentSdkError(
            "LOCAL_ANCHOR_MISSING",
            f'The run root "{services.run_root}" takes no checkpoints, so nothing kept outside it '
            "can be checked against.",
            {"run_root": str(services.run_root)},
        )
    recorded = (
        services.telemetry.run_snapshot_sequence(run_id) > 0
        or services.audit_logs.snapshot_sequence(run_id) > 0
    )
    outside = evidence.runs_held_outside(services.run_root) if evidence and not recorded else {}
    if not recorded and run_id not in outside and not checkpointer.sink.read_all(run_id):
        raise AgentSdkError(
            "RUN_NOT_FOUND",
            f'No run "{run_id}" has a record or a checkpoint under "{services.run_root}".',
            {"run_id": run_id},
        )
    parts = evidence.parts if evidence is not None else None
    components = Components(
        None,
        None,
        checkpointer.sink,
        None,
        parts.reader if parts else None,
        parts.recorder_verifier if parts else None,
        None,
        list(checkpointer.trusted_roots),
        parts.gateway if parts else None,
        parts.gateway_verifier if parts else None,
    )
    context = _LocalContext(
        evidence.settings if evidence is not None else EvidenceSettings(require_recorder=False),
        components,
        services.run_root,
        services.telemetry,
        services.audit_logs,
        run_id,
        local_verifier=checkpointer.verifier or checkpointer.signer,
    )
    findings = [finding for check in (*CHECKS, *CONTINUITY_CHECKS) for finding in check(context)]
    assurance = assurance_from(findings, checkpointer.sink, checkpointer.signer)
    return EvidenceReport(run_id=run_id, findings=findings, assurance=assurance)
