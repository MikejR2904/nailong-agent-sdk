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


def verify_local_run(services: AgentRuntimeServices, run_id: str) -> EvidenceReport:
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
    if not recorded and not checkpointer.sink.read_all(run_id):
        raise AgentSdkError(
            "RUN_NOT_FOUND",
            f'No run "{run_id}" has a record or a checkpoint under "{services.run_root}".',
            {"run_id": run_id},
        )
    components = Components(
        None,
        None,
        checkpointer.sink,
        None,
        None,
        None,
        None,
        list(checkpointer.trusted_roots),
    )
    context = _LocalContext(
        EvidenceSettings(require_recorder=False),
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
