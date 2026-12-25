# Copyright (c) 2026 David Michael Indraputra

"""What a second writer changes: runs it holds that this machine lost, and model calls it saw."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from ...foundations.errors import AgentSdkError
from ...observability.model_gateway import entries_problem
from ...observability.recorder.models import RecorderComparison
from ..model_call_comparison import compare_model_calls
from ..model_replay import recorded_envelopes, recorded_failures
from ..retention import TERMINAL_EVENT_TYPE, pruned_heads_lookup
from ..run_checkpointer import run_origin

if TYPE_CHECKING:
    from .checks import EvidenceContext, EvidenceFinding


def before_evidence(context: EvidenceContext) -> bool:
    """Whether the run says it began before the settings' ``since_utc``."""

    since = context.settings.since_utc
    if since is None:
        return False
    first = next(iter(context.telemetry.iter_events(context.run_id)), None)
    if first is None:
        return False
    try:
        began = datetime.fromisoformat(first.occurred_at_utc)
    except ValueError:
        return False
    return began.astimezone(UTC) < since.astimezone(UTC)


def pruned_note(context: EvidenceContext, held: dict[str, RecorderComparison]) -> str | None:
    """Why a run that is gone here is not a loss: a trusted tombstone names the very records
    the recorder still holds. None when there is no such tombstone."""

    if context.verifier is None or any(item.local for item in held.values()):
        return None
    reader = context.components.reader
    assert reader is not None
    try:
        tombstones = pruned_heads_lookup(context.run_root, context.verifier)(context.run_id)
    except AgentSdkError:
        return None
    ends = {}
    for store in held:
        entries = reader.entries(context.run_id, store, include_records=False)
        ends[store] = (len(entries), entries[-1].hash if entries else None)
    for item in tombstones:
        named = {
            "telemetry": (item.telemetry_sequence, item.telemetry_head),
            "audit": (item.audit_sequence, item.audit_head),
        }
        if ends == named:
            return (
                f"removed here by retention at {item.pruned_at_utc}; the recorder still holds "
                "every record the tombstone names. If you did not remove it, the tombstone was "
                "made by something that can use this machine's key"
            )
    return None


def check_model_calls(context: EvidenceContext) -> list[EvidenceFinding]:
    from .checks import EvidenceFinding

    settings, reader = context.settings.model_gateway, context.components.gateway
    verifier = context.components.gateway_verifier
    if settings is None or reader is None or verifier is None:
        return []
    origin = run_origin(context.run_root)
    try:
        entries = reader.entries(origin, context.run_id)
        problem = entries_problem(entries, verifier, origin, context.run_id)
        if problem is not None:
            return [
                EvidenceFinding(
                    check="model-calls",
                    ok=False,
                    detail=f"the gateway's own ledger of this run does not verify: {problem}",
                )
            ]
        if not entries and before_evidence(context):
            return [
                EvidenceFinding(
                    check="model-calls",
                    ok=True,
                    detail="the run says it began before evidence was kept outside, and the "
                    "gateway saw none of its calls",
                    standing="not-applicable",
                )
            ]
        envelopes = recorded_envelopes(context.run_root, context.run_id)
        failures = recorded_failures(context.run_root, context.run_id)
        if entries and context.pruned:
            return [
                EvidenceFinding(
                    check="model-calls",
                    ok=True,
                    detail="the run was removed here by retention, so its calls cannot be "
                    "compared; the gateway still holds them",
                    standing="tolerated",
                )
            ]
        if not (entries or envelopes or failures):
            return []
        compared = compare_model_calls(
            context.run_id,
            envelopes,
            failures,
            entries,
            run_root=context.run_root,
            body=reader.body,
            check_answers=settings.check_answers,
        )
    except AgentSdkError as error:
        return [
            EvidenceFinding(check="model-calls", ok=False, detail=f"{error.code}: {error.message}")
        ]
    detail = compared.detail
    if compared.left_out and not _ended(context):
        detail += (
            ". The run has no recorded end, so a call left out may be one in progress or one the "
            "run was cut off in"
        )
    return [
        EvidenceFinding(
            check="model-calls",
            ok=compared.ok,
            detail=detail,
            standing="tolerated" if compared.ok and not compared.complete else None,
        )
    ]


def _ended(context: EvidenceContext) -> bool:
    ends = context.telemetry.iter_events(context.run_id, event_types={TERMINAL_EVENT_TYPE})
    return next(iter(ends), None) is not None
