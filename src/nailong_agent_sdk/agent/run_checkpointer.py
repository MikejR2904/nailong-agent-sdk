# Copyright (c) 2026 David Michael Indraputra

"""Opt-in signed checkpoints of a run's chain heads, taken by the runtime when a run ends."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ..foundations.errors import AgentSdkError
from ..foundations.hashing import sha256_hex
from ..foundations.logging import get_logger
from ..observability.audit_log import AuditTranscriptStore
from ..observability.run_checkpoints import (
    CheckpointSigner,
    CheckpointSink,
    FileCheckpointSink,
    HmacSha256Signer,
    RunHeadCheckpoint,
    RunHeadReport,
    check_run_heads,
    export_run_head_checkpoint,
)
from ..observability.telemetry_store import TelemetryStore
from ..observability.timestamp import TimestampAuthority
from ..observability.transparency import publish_run_tree_heads
from .retention import pruned_heads_lookup

if TYPE_CHECKING:
    from cryptography.x509 import Certificate

_logger = get_logger("run-checkpointer")
ANCHOR_HOME_VARIABLE = "NAILONG_ANCHOR_HOME"
ANCHOR_KEY_FILE = "anchor.key"
ANCHOR_KEY_BYTES = 32


class _LocalAnchor:
    def __repr__(self) -> str:
        return "LOCAL_ANCHOR"


LOCAL_ANCHOR = _LocalAnchor()


@dataclass(frozen=True)
class RunHeadCheckpointer:
    """A signer and a sink: where the runtime writes and reads a run's signed head records."""

    signer: CheckpointSigner
    sink: CheckpointSink
    tree_heads: bool = False
    signed_tombstones: bool = False
    verifier: CheckpointSigner | None = None
    timestamper: TimestampAuthority | None = None
    trusted_roots: tuple[Certificate, ...] = ()

    @property
    def trusted(self) -> CheckpointSigner:
        return self.verifier or self.signer

    def require_outside(self, run_root: Path) -> None:
        if self.sink.is_inside(run_root):
            raise AgentSdkError(
                "RUN_CHECKPOINT_INSIDE_RUN_ROOT",
                f'The checkpoint sink stores its records inside the run root "{run_root}"; a '
                "checkpoint kept next to the run can be rewritten with it, so write it to "
                "another volume or host.",
                {"run_root": str(run_root)},
            )

    def export(
        self,
        run_root: Path,
        telemetry: TelemetryStore,
        audit: AuditTranscriptStore,
        run_id: str,
        *,
        incremental: bool = False,
    ) -> RunHeadCheckpoint:
        telemetry.commit_metrics(run_id)
        checkpoint = export_run_head_checkpoint(
            telemetry,
            audit,
            run_id,
            self.signer,
            self.sink,
            pruned_lookup=pruned_heads_lookup(
                run_root, self.trusted if self.signed_tombstones else None
            ),
            verifier=self.verifier,
            timestamper=self.timestamper,
            trusted_roots=self.trusted_roots or None,
            incremental=incremental,
        )
        if self.tree_heads:
            publish_run_tree_heads(
                telemetry,
                audit,
                run_id,
                self.sink,
                self.signer,
                timestamper=self.timestamper,
                trusted_roots=self.trusted_roots or None,
            )
        return checkpoint

    def check(
        self,
        run_root: Path,
        telemetry: TelemetryStore,
        audit: AuditTranscriptStore,
        run_id: str,
    ) -> RunHeadReport:
        return check_run_heads(
            telemetry,
            audit,
            run_id,
            self.sink,
            self.trusted,
            pruned_lookup=pruned_heads_lookup(
                run_root, self.trusted if self.signed_tombstones else None
            ),
            trusted_roots=self.trusted_roots or None,
        )

    @classmethod
    def local(cls, run_root: Path, home: Path | None = None) -> RunHeadCheckpointer:
        base = home or anchor_home()
        return cls(
            local_signer(base),
            FileCheckpointSink(base / "anchors" / run_origin(run_root)),
            tree_heads=True,
            signed_tombstones=True,
        )


def local_signer(home: Path | None = None) -> HmacSha256Signer:
    """The signer of this computer, with a new key when it has none yet."""

    base = home or anchor_home()
    key_path = base / ANCHOR_KEY_FILE
    base.mkdir(parents=True, exist_ok=True)
    if not key_path.is_file():
        _write_new_key(key_path)
    return HmacSha256Signer(key_path.read_text(encoding="utf-8").strip(), signer_id="local-anchor")


def run_origin(run_root: Path) -> str:
    """The short name a run root goes by outside itself: a digest of its resolved path."""

    return sha256_hex(str(run_root.resolve()))[:16]


def anchor_home() -> Path:
    """Where the local signing key and what is kept outside a run root live."""

    configured = os.environ.get(ANCHOR_HOME_VARIABLE, "").strip()
    return Path(configured) if configured else Path.home() / ".nailong-agent-sdk"


def _write_new_key(path: Path) -> None:
    material = secrets.token_hex(ANCHOR_KEY_BYTES)
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(material)


def resolve_checkpointer(
    value: RunHeadCheckpointer | None | _LocalAnchor, run_root: Path
) -> RunHeadCheckpointer | None:
    if not isinstance(value, _LocalAnchor):
        return value
    try:
        return RunHeadCheckpointer.local(run_root)
    except (OSError, ValueError, AgentSdkError) as error:
        _logger.warning(
            'No local anchor for run root "%s": %s: %s. Evidence is tamper-evident only; pass '
            "a RunHeadCheckpointer or set %s to a writable directory.",
            run_root,
            type(error).__name__,
            error,
            ANCHOR_HOME_VARIABLE,
        )
        return None
