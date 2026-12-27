# Copyright (c) 2026 David Michael Indraputra

"""Turn the caller's own permission rules into a gate for calls of another SDK."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path

from ...tools.policy import CapabilityPolicy, SideEffectClass
from .gate import Gate, ProposedCall

ANY_AGENT = "*"


@dataclass(frozen=True)
class ToolCapability:
    """What a tool of another SDK does, in the terms of a ``CapabilityPolicy``. ``path_arguments``
    names the arguments that hold a path."""

    capability: str
    side_effect: SideEffectClass
    path_arguments: tuple[str, ...] = ()


def only_tools(allowed: Mapping[str, Collection[str]]) -> Gate:
    """Allow each agent the tools listed under its name and those listed under ``*``."""

    def gate(call: ProposedCall) -> str | None:
        if call.tool in {*allowed.get(call.agent, ()), *allowed.get(ANY_AGENT, ())}:
            return None
        return f'Agent "{call.agent}" may not use tool "{call.tool}".'

    return gate


def capability_gate(
    policy: CapabilityPolicy, tools: Mapping[str, ToolCapability], workspace: Path
) -> Gate:
    """Ask the policy with the agent's name as role. A tool the mapping does not describe is
    refused, and so is a call the policy would need an approval for."""

    def gate(call: ProposedCall) -> str | None:
        described = tools.get(call.tool)
        if described is None:
            return f'Tool "{call.tool}" has no declared capability.'
        paths = []
        for name in described.path_arguments:
            value = call.arguments.get(name)
            if not isinstance(value, str) or not value:
                return f'Argument "{name}" of tool "{call.tool}" holds no path.'
            paths.append(value)
        decision = policy.evaluate(
            role=call.agent,
            capability=described.capability,
            side_effect=described.side_effect,
            run_root=workspace,
            requested_paths=paths,
        )
        return None if decision.allowed else decision.reason

    return gate
