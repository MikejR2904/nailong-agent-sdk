"""Evidence kept outside this account: the profile the user's `evidence_profile` setting names."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from nailong_agent_sdk.agent.evidence_profile import EvidenceProfile, EvidenceSettings
from nailong_agent_sdk.agent.run_checkpointer import run_origin
from nailong_agent_sdk.foundations.errors import AgentSdkError

from .config import CliConfig, ConfigError


def evidence_settings(config: CliConfig) -> EvidenceSettings | None:
    """The settings in the named file; the local checkpoints are kept beside whatever it adds."""

    if not config.evidence_profile:
        return None
    path = Path(config.evidence_profile).expanduser()
    if not path.is_absolute():
        raise ConfigError(
            f'evidence_profile must be an absolute path or start with "~", not "{path}": a '
            "relative one would depend on where nailong was started."
        )
    try:
        settings = EvidenceSettings.load(path)
    except AgentSdkError as error:
        raise ConfigError(f"evidence_profile: {error}") from error
    return settings.model_copy(update={"keep_local_checkpoints": True})


def load_evidence(config: CliConfig, environ: Mapping[str, str]) -> EvidenceProfile | None:
    """The working profile, checked now so a recorder that is down is named before any run."""

    settings = evidence_settings(config)
    if settings is None:
        return None
    try:
        profile = EvidenceProfile(settings, environ)
        profile.require_reachable()
    except (AgentSdkError, ValueError, OSError) as error:
        raise ConfigError(
            f'The evidence profile "{config.evidence_profile}" cannot be used: {error}'
        ) from error
    return profile


def gateway_origin(config: CliConfig, base_url: str | None) -> str | None:
    """The name model calls carry to the gateway, or None without one; a model address that would
    go around the gateway is refused."""

    settings = evidence_settings(config)
    if settings is None or settings.model_gateway is None:
        return None
    wanted = settings.model_gateway.url
    if _place(base_url or "") != _place(wanted):
        raise ConfigError(
            f'evidence_profile names a model gateway at {wanted}, but base_url is "{base_url}", so '
            f"model calls would go around it; set base_url to {wanted}."
        )
    return run_origin(config.workspace)


def _place(url: str) -> tuple[str, str, int | None]:
    parts = urlsplit(url)
    return parts.scheme, (parts.hostname or "").lower(), parts.port
