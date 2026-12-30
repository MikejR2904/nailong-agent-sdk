# Copyright (c) 2026 David Michael Indraputra

"""Decisions a decider signs with their own key, so who approved a call is shown, not claimed.

A host that registers its approvers' keys refuses an approval from a person unless the decision
carries that person's signature over exactly what was decided: the approval request (or the call)
and the answer. A key held only by the person means the host, the agent and anyone editing the
record later cannot produce the decision. Which class of decider must sign is the host's choice;
a person by default.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

from ..foundations.hashing import canonical_hash
from ..foundations.jcs import jcs_bytes
from ..observability.signers import CheckpointSigner
from ..observability.telemetry_models import DecisionSource, TelemetryAuthority
from .approvals import ApprovalRequest


def request_decision_message(request: ApprovalRequest, approved: bool, identifier: str) -> bytes:
    """The bytes a decider signs to decide an approval request."""

    return jcs_bytes(
        {
            "kind": "approval-request",
            "approval_id": request.approval_id,
            "run_id": request.run_id,
            "node_id": request.node_id,
            "capability": request.capability,
            "arguments_digest": request.arguments_digest,
            "required_class": request.required_class,
            "required_rule": request.required_rule,
            "approved": approved,
            "decided_by": identifier,
        }
    )


def call_decision_message(
    tool: str,
    arguments: Mapping[str, Any],
    call_id: str,
    approved: bool,
    identifier: str,
    *,
    run_id: str,
) -> bytes:
    """The bytes a decider signs to decide one tool call of one run directly."""

    return jcs_bytes(
        {
            "kind": "tool-call",
            "run_id": run_id,
            "tool": tool,
            "arguments_digest": canonical_hash({"tool": tool, "arguments": dict(arguments)}),
            "call_id": call_id,
            "approved": approved,
            "decided_by": identifier,
        }
    )


def signed_source(
    message: bytes,
    signer: CheckpointSigner,
    *,
    authority: TelemetryAuthority = TelemetryAuthority.HUMAN,
    rule: str | None = None,
) -> DecisionSource:
    """A decision source whose identity is the signer's and whose signature covers ``message``."""

    return DecisionSource(
        authority=authority,
        identifier=signer.signer_id,
        rule=rule,
        signature=signer.sign(message),
    )


@dataclass(frozen=True)
class ApproverKeys:
    """The keys a host trusts for its deciders, and which classes of decider must sign."""

    keys: Mapping[str, CheckpointSigner]
    must_sign: Collection[TelemetryAuthority] = field(
        default_factory=lambda: frozenset({TelemetryAuthority.HUMAN})
    )

    def problem(self, source: DecisionSource | None, message: bytes) -> str | None:
        """None when the decision needs no signature or carries a valid one; else why not.

        A decision that does not say who made it is refused, since it could be a person's.
        """

        if source is None:
            return "the decision does not say who made it, so no key can confirm it"
        if source.authority not in self.must_sign:
            return None
        who = source.identifier
        if who is None:
            return "the decision names no decider, so no key can confirm it"
        key = self.keys.get(who)
        if key is None:
            return f'no key is registered for "{who}", so the decision cannot be confirmed'
        if source.signature is None:
            return f'the decision by "{who}" is not signed'
        if not key.verify(message, source.signature):
            return f'the signature of "{who}" does not match this decision'
        return None
