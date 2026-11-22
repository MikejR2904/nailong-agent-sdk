# Copyright (c) 2026 David Michael Indraputra

"""Write approval lifecycle events into the telemetry ledger, which is hash-chained."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from ..observability.signers import CheckpointSigner
from ..observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
    TelemetrySeverity,
)
from ..observability.telemetry_store import TelemetryStore
from .approvals import ApprovalEvent, ApprovalEventKind

_SEVERITY = {
    ApprovalEventKind.REVOKED: TelemetrySeverity.WARNING,
    ApprovalEventKind.DENIED: TelemetrySeverity.WARNING,
    ApprovalEventKind.EXPIRED: TelemetrySeverity.WARNING,
}


class TelemetryApprovalSink:
    """One ``approval.<kind>`` telemetry event per approval event, under the run it belongs to.

    ``kinds`` limits which events are written, for a caller that already records some of them
    through its own events. The event's authority is the decider's when the approval names one
    (a human who granted or revoked it) and the system's otherwise. With a ``signer`` each event is
    signed before it is written, so ``verify_approval_signatures`` can later show that the decision
    was recorded by the holder of that key and not added or edited by anyone without it.
    """

    def __init__(
        self,
        telemetry: TelemetryStore,
        *,
        kinds: Collection[ApprovalEventKind] | None = None,
        signer: CheckpointSigner | None = None,
    ) -> None:
        self._telemetry = telemetry
        self._kinds = None if kinds is None else frozenset(kinds)
        self._signer = signer

    def record(self, event: ApprovalEvent) -> None:
        if self._kinds is not None and event.kind not in self._kinds:
            return
        if self._signer is not None:
            event = sign_approval_event(event, self._signer)
        self._telemetry.emit(
            f"approval.{event.kind.value}",
            TelemetryContext(run_id=event.run_id, node_id=event.node_id, task_id=event.node_id),
            actor=TelemetryActor(
                kind="approval-registry", identifier="approval-registry", role="runtime"
            ),
            authority=event.decision_authority or TelemetryAuthority.SYSTEM,
            status=event.kind.value,
            severity=_SEVERITY.get(event.kind, TelemetrySeverity.INFO),
            payload=event.model_dump(mode="json", exclude_none=True),
        )


def sign_approval_event(event: ApprovalEvent, signer: CheckpointSigner) -> ApprovalEvent:
    """The event with ``signer_id`` set and a signature over everything else."""

    named = event.model_copy(update={"signer_id": signer.signer_id, "signature": None})
    return named.model_copy(update={"signature": signer.sign(named.signed_message())})


@dataclass(frozen=True)
class ApprovalSignatureCheck:
    """One recorded approval event and whether its signature holds."""

    sequence: int
    kind: str
    tool_call_id: str | None
    ok: bool
    detail: str


def verify_approval_signatures(
    telemetry: TelemetryStore, run_id: str, signer: CheckpointSigner
) -> list[ApprovalSignatureCheck]:
    """Check the signature of every ``approval.*`` event of a run against ``signer``.

    An unsigned event, one signed by another signer, one whose payload is not an approval event
    and one whose fields were changed after signing each fail with a sentence saying which.
    """

    checks: list[ApprovalSignatureCheck] = []
    after = 0
    while True:
        events = telemetry.list_events(run_id, after_sequence=after, limit=250)
        if not events:
            return checks
        for stored in events:
            after = stored.sequence
            if stored.event_type.startswith("approval."):
                checks.append(_check(stored.sequence, stored.payload, signer))


def _check(
    sequence: int, payload: dict[str, Any], signer: CheckpointSigner
) -> ApprovalSignatureCheck:
    try:
        event = ApprovalEvent.model_validate(payload)
    except ValueError as error:
        return ApprovalSignatureCheck(
            sequence, "unknown", None, False, f"The payload is not an approval event: {error}"
        )
    kind, call = event.kind.value, event.tool_call_id
    if event.signature is None or event.signer_id is None:
        return ApprovalSignatureCheck(sequence, kind, call, False, "The event is not signed.")
    if event.signer_id != signer.signer_id:
        return ApprovalSignatureCheck(
            sequence,
            kind,
            call,
            False,
            f'The event was signed by "{event.signer_id}", not by "{signer.signer_id}".',
        )
    if not signer.verify(event.signed_message(), event.signature):
        return ApprovalSignatureCheck(
            sequence,
            kind,
            call,
            False,
            "The signature does not match the event: a field was changed after it was signed.",
        )
    return ApprovalSignatureCheck(sequence, kind, call, True, "The signature holds.")
