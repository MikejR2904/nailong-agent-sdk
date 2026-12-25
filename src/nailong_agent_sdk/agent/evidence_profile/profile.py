# Copyright (c) 2026 David Michael Indraputra

"""One switch that turns on every independent piece of run evidence and checks them together."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from ...foundations.errors import AgentSdkError
from ...observability.audit_log import AuditTranscriptStore
from ...observability.model_gateway import is_generation
from ...observability.recorder import RecorderMirror
from ...observability.run_checkpoints import CheckpointSigner
from ...observability.telemetry_store import TelemetryStore
from ...observability.timestamp import TimestampAuthority
from ..run_checkpointer import RunHeadCheckpointer, run_origin
from .assurance import assurance_from
from .build import Components, build_components
from .checks import CHECKS, EvidenceContext, EvidenceReport
from .checks_continuity import CONTINUITY_CHECKS
from .settings import EvidenceSettings

if TYPE_CHECKING:
    from cryptography.x509 import Certificate

    from ..runtime import AgentRuntimeServices


class EvidenceProfile:
    """Writer and verifier sides of the evidence an operator keeps outside the agent's reach.

    Where to look: settings in ``settings.py``, how they become keys, sinks and clients in
    ``build.py``, and what is checked afterwards in ``checks.py``.
    """

    def __init__(
        self, settings: EvidenceSettings, environ: Mapping[str, str] | None = None
    ) -> None:
        self.settings = settings
        self._parts = build_components(settings, os.environ if environ is None else environ)
        self.sink = self._parts.sink
        self.roots: list[Certificate] = self._parts.roots
        self.timestamper: TimestampAuthority | None = self._parts.timestamper

    @property
    def verifier(self) -> CheckpointSigner | None:
        ring = self._parts.ring
        return ring.verifier() if ring is not None else None

    def checkpointer(self) -> RunHeadCheckpointer | None:
        signer = self._parts.signer
        if signer is None:
            if self._parts.writer is None and self._parts.gateway is None:
                raise AgentSdkError(
                    "EVIDENCE_PROFILE_CANNOT_SIGN",
                    "This evidence profile has neither a signing_key_file nor a recorder, so it "
                    "can verify evidence but not write it.",
                )
            return None
        assert self.sink is not None
        return RunHeadCheckpointer(
            signer=signer,
            sink=self.sink,
            tree_heads=True,
            signed_tombstones=True,
            verifier=self.verifier,
            timestamper=self.timestamper,
            trusted_roots=tuple(self.roots),
        )

    @property
    def parts(self) -> Components:
        return self._parts

    def require_reachable(self) -> None:
        """Fail now, naming what is down, rather than at the first record of the first run."""

        if self._parts.writer is not None and self.settings.require_recorder:
            self._parts.writer.ping()
        if self._parts.gateway is not None:
            self._parts.gateway.runs(origin="-")

    def runs_held_outside(self, run_root: Path) -> dict[str, list[str]]:
        """Every run of this run root a recorder or a model gateway knows, and which of them."""

        origin = run_origin(run_root)
        found: dict[str, list[str]] = {}
        if self._parts.reader is not None:
            for run in self._parts.reader.runs(origin):
                found.setdefault(run.run_id, []).append("recorder")
        if self._parts.gateway is not None:
            for seen in self._parts.gateway.runs(origin):
                if seen.run_id is not None and seen.calls:
                    found.setdefault(seen.run_id, []).append("model gateway")
        return found

    def unlabelled_model_calls(self, run_root: Path) -> int:
        """Model calls the gateway passed on that name no run, so no run answers for them."""

        gateway = self._parts.gateway
        if gateway is None:
            return 0
        return sum(
            entry.kind == "request" and is_generation(entry.path)
            for origin in (None, run_origin(run_root))
            for entry in gateway.entries(origin, None)
        )

    def mirror(self, run_root: Path | None = None) -> RecorderMirror | None:
        if self._parts.writer is None:
            return None
        return RecorderMirror(
            self._parts.writer,
            required=self.settings.require_recorder,
            origin=None if run_root is None else run_origin(run_root),
        )

    def apply(
        self,
        telemetry: TelemetryStore,
        audit: AuditTranscriptStore,
        run_root: Path | None = None,
    ) -> RecorderMirror | None:
        mirror = self.mirror(run_root)
        if mirror is not None:
            mirror.attach(telemetry, audit)
        return mirror

    def verify(self, services: AgentRuntimeServices, run_id: str) -> EvidenceReport:
        return self.verify_stores(
            services.run_root, services.telemetry, services.audit_logs, run_id
        )

    def verify_stores(
        self,
        run_root: Path,
        telemetry: TelemetryStore,
        audit: AuditTranscriptStore,
        run_id: str,
    ) -> EvidenceReport:
        context = EvidenceContext(self.settings, self._parts, run_root, telemetry, audit, run_id)
        findings = [
            finding for check in (*CHECKS, *CONTINUITY_CHECKS) for finding in check(context)
        ]
        parts = self._parts
        assurance = assurance_from(findings, parts.sink, parts.signer or self.verifier)
        return EvidenceReport(run_id=run_id, findings=findings, assurance=assurance)
