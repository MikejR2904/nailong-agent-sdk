# Copyright (c) 2026 David Michael Indraputra

"""What an evidence profile is told: where evidence is kept, who signs it and what is required."""

from __future__ import annotations

from pathlib import Path

from pydantic import AwareDatetime, Field

from ...foundations.contracts import StrictModel
from ...foundations.errors import AgentSdkError
from ..verifier_calibration import CalibrationRequirements

PROFILE_SCHEMA = "agent-sdk-evidence-profile-v1"
DEFAULT_CLOCK_SKEW_SECONDS = 5.0


class WitnessSettings(StrictModel):
    url: str = Field(min_length=1)
    append_token_variable: str = Field(min_length=1)
    read_token_variable: str | None = None
    allow_insecure_http: bool = False


class RecorderSettings(StrictModel):
    host: str = Field(min_length=1)
    port: int = Field(ge=1, le=65_535)
    append_token_variable: str | None = None
    read_token_variable: str | None = None
    append_token_file: Path | None = None
    read_token_file: Path | None = None
    scoped_append: bool = False
    public_key_file: Path | None = None
    signer_id: str = "recorder"
    tls_ca_file: Path | None = None
    tls_client_certificate_file: Path | None = None
    tls_client_key_file: Path | None = None
    tls_server_hostname: str | None = None
    allow_remote_plaintext: bool = False


class ModelGatewaySettings(StrictModel):
    """Where a model gateway's own ledger is read. Set ``check_answers`` to false when the model
    adapter turns plain text into an answer in its own way, which a verifier cannot repeat."""

    url: str = Field(min_length=1)
    read_token_variable: str | None = None
    read_token_file: Path | None = None
    public_key_file: Path
    signer_id: str = "model-gateway"
    tls_ca_file: Path | None = None
    allow_remote_plaintext: bool = False
    check_answers: bool = True


class EvidenceSettings(StrictModel):
    schema_version: str = PROFILE_SCHEMA
    signing_key_file: Path | None = None
    keyring_file: Path | None = None
    signer_id: str | None = None
    checkpoint_directory: Path | None = None
    witness: WitnessSettings | None = None
    recorder: RecorderSettings | None = None
    model_gateway: ModelGatewaySettings | None = None
    since_utc: AwareDatetime | None = None
    keep_local_checkpoints: bool = False
    timestamp_authority_url: str | None = None
    trusted_roots: list[Path] = Field(default_factory=list)
    require_recorder: bool = True
    require_timestamps: bool = False
    require_final_attestation: bool = False
    require_ordered_time: bool = False
    require_signed_approvals: bool = False
    approver_public_keys: dict[str, Path] = Field(default_factory=dict)
    delegation_keyring_file: Path | None = None
    calibration_directory: Path | None = None
    calibration_requirements: CalibrationRequirements | None = None
    require_calibrated_verifiers: bool = False
    require_signed_calibrations: bool = False
    resume_from_checkpoint: bool = True
    require_write_ahead_calls: bool = False
    require_heartbeat: bool = False
    heartbeat_max_gap_seconds: float | None = Field(default=None, gt=0)
    require_sandbox_profile: bool = False
    allowed_sandbox_profile_sha256: list[str] = Field(default_factory=list)
    minimum_retention_seconds: float | None = Field(default=None, gt=0)
    cosignature_directory: Path | None = None
    cosigner_keyring_file: Path | None = None
    required_cosignatures: int = Field(default=0, ge=0)
    max_receipt_delay_seconds: float | None = Field(default=None, gt=0)
    clock_skew_tolerance_seconds: float = Field(default=DEFAULT_CLOCK_SKEW_SECONDS, ge=0)

    @classmethod
    def load(cls, path: Path) -> EvidenceSettings:
        try:
            return cls.model_validate_json(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise AgentSdkError(
                "EVIDENCE_PROFILE_UNREADABLE",
                f'The evidence profile "{path}" cannot be read: {type(error).__name__}: {error}',
                {"path": str(path)},
            ) from error
