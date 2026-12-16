# Copyright (c) 2026 David Michael Indraputra

"""A digest of the isolation a run was told to execute tools under.

What a sandbox enforces is a property of the host. What the ledger can hold is what the host
declared, in a form that two runs can be compared on: the backend, the container image, its
limits, whether the network is off, and the names (not the values) of the environment variables it
passes. The digest of that is recorded when a run starts, so a run whose tools were given more room
than the operator allowed is found by comparing digests, and an operator can name the profiles a
run may use. The record says what was declared; it does not show the process ran inside it.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_hash
from .sandbox_models import DockerSandboxOptions, EnvironmentPolicy

SANDBOX_PROFILE_SCHEMA = "agent-sdk-sandbox-profile-v1"
SANDBOX_PROFILE_EVENT = "sandbox.profile-declared"


class SandboxProfile(StrictModel):
    """The isolation settings a run's tools were declared to run under."""

    schema_version: str = SANDBOX_PROFILE_SCHEMA
    kind: Literal["native", "docker"]
    image: str | None = None
    network_disabled: bool | None = None
    read_only_root: bool | None = None
    memory_bytes: int | None = Field(default=None, ge=1)
    cpu_limit: float | None = Field(default=None, gt=0)
    pids_limit: int | None = Field(default=None, ge=1)
    drop_capabilities: bool | None = None
    no_new_privileges: bool | None = None
    user: str | None = None
    extra_binds: list[str] = Field(default_factory=list)
    environment_names: list[str] = Field(default_factory=list)
    literal_environment_names: list[str] = Field(default_factory=list)

    @property
    def digest(self) -> str:
        """The hash of the profile; two runs under the same settings have the same one."""

        return canonical_hash(self.model_dump(mode="json"))

    @classmethod
    def native(cls, environment: EnvironmentPolicy | None = None) -> SandboxProfile:
        """The profile of a native subprocess with this environment allowlist."""

        policy = environment or EnvironmentPolicy()
        return cls(
            kind="native",
            environment_names=sorted(policy.allowed_variable_names),
            literal_environment_names=sorted(policy.literal_variables),
        )

    @classmethod
    def docker(
        cls, options: DockerSandboxOptions, environment: EnvironmentPolicy | None = None
    ) -> SandboxProfile:
        """The profile of a container with these options and environment allowlist."""

        policy = environment or EnvironmentPolicy()
        return cls(
            kind="docker",
            image=options.image,
            network_disabled=options.network_disabled,
            read_only_root=options.read_only_root,
            memory_bytes=options.memory_bytes,
            cpu_limit=options.cpu_limit,
            pids_limit=options.pids_limit,
            drop_capabilities=options.drop_capabilities,
            no_new_privileges=options.no_new_privileges,
            user=options.user,
            extra_binds=sorted(options.extra_binds),
            environment_names=sorted(policy.allowed_variable_names),
            literal_environment_names=sorted(policy.literal_variables),
        )
