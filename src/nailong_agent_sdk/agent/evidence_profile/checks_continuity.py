# Copyright (c) 2026 David Michael Indraputra

"""Evidence checks for what a hash chain cannot show by itself: calls written down before they ran,
beats written while the run was alive, the isolation declared, how long records were kept, and
whether independent witnesses saw the same history.

Each check reports nothing when the run carries none of its records and the settings do not ask
for them, so a run recorded before these existed is not failed for lacking them.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ...foundations.hashing import canonical_hash
from ...observability.cosigning import verify_cosignatures
from ...observability.item_status import (
    STATUS_CLOSED_EVENT,
    STATUS_EVENT,
    status_problems,
)
from ...observability.keyring import KeyRing
from ...observability.sinks import FileCheckpointSink
from ...observability.transparency import STORES, run_hashes, tree_head_name
from ...tools.sandbox_profile import SANDBOX_PROFILE_EVENT, SandboxProfile
from ..continuity import (
    COMPLETED_EVENT,
    HEARTBEAT_EVENT,
    INTENT_EVENT,
    UNKNOWN_OUTCOME,
    arguments_digest,
)
from ..run_recording import RECORDING_FAILED_EVENT
from .checks import Check, EvidenceContext, EvidenceFinding
from .checks_outside import check_model_calls

_TERMINAL = frozenset({"agent.terminated", "run.completed", "run.terminated"})


def _events(context: EvidenceContext, *types: str) -> list[Any]:
    return list(context.telemetry.iter_events(context.run_id, event_types=set(types)))


def _moment(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def check_write_ahead(context: EvidenceContext) -> list[EvidenceFinding]:
    intents = {item.payload.get("tool_call_id"): item for item in _events(context, INTENT_EVENT)}
    done = {item.payload.get("tool_call_id"): item for item in _events(context, COMPLETED_EVENT)}
    if not intents and not done and not context.settings.require_write_ahead_calls:
        return []
    entries, unreadable = context.journal_entries
    if not intents and not done:
        if entries:
            return [
                EvidenceFinding(
                    check="write-ahead-calls",
                    ok=False,
                    detail=f"{len(entries)} call(s) are journaled and none was written down "
                    "before it ran",
                )
            ]
        return []
    unknown = [
        call_id
        for call_id, item in done.items()
        if item.payload.get("result_status") == UNKNOWN_OUTCOME
    ]
    problems: list[str] = []
    if unreadable is not None:
        problems.append(f"the journal cannot be read ({unreadable})")
    for call_id, intent in intents.items():
        outcome = done.get(call_id)
        if outcome is None:
            problems.append(
                f'call "{call_id}" ({intent.payload.get("tool")}) was intended at sequence '
                f"{intent.sequence} and has no outcome: it may have had an effect"
            )
        elif outcome.sequence < intent.sequence:
            problems.append(f'call "{call_id}" has an outcome before its intent')
    checked = 0
    for entry in entries:
        intent, outcome = intents.get(entry.call_id), done.get(entry.call_id)
        if intent is None:
            if entry.result.get("status") == "succeeded":
                problems.append(f'call "{entry.call_id}" succeeded with no intent written ahead')
            continue
        checked += 1
        if intent.payload.get("arguments_sha256") != arguments_digest(entry.arguments):
            problems.append(f'call "{entry.call_id}" has arguments other than those written ahead')
        if entry.call_id in unknown:
            if entry.result.get("status") == "succeeded":
                problems.append(
                    f'call "{entry.call_id}" is journaled as succeeded but was recorded as '
                    "stopped before it gave a result"
                )
            continue
        if outcome is not None and outcome.payload.get("result_sha256") != canonical_hash(
            entry.result
        ):
            problems.append(f'call "{entry.call_id}" has a result other than the one recorded')
    return [
        EvidenceFinding(
            check="write-ahead-calls",
            ok=not problems,
            detail="; ".join(problems[:3])
            + (f" (and {len(problems) - 3} more)" if len(problems) > 3 else "")
            if problems
            else f"{len(intents)} call(s) written ahead, {checked} matched to the journal"
            + (
                f"; {len(unknown)} stopped before giving a result and may have had an effect: "
                + ", ".join(sorted(str(item) for item in unknown)[:3])
                if unknown
                else ""
            ),
        )
    ]


def check_heartbeat(context: EvidenceContext) -> list[EvidenceFinding]:
    beats = _events(context, HEARTBEAT_EVENT)
    if not beats:
        if context.settings.require_heartbeat:
            return [
                EvidenceFinding(check="heartbeat", ok=False, detail="the run recorded no heartbeat")
            ]
        return []
    skew = context.settings.clock_skew_tolerance_seconds
    interval = max(float(item.payload.get("interval_seconds") or 0) for item in beats)
    bound = context.settings.heartbeat_max_gap_seconds or (2 * interval + skew)
    problems: list[str] = []
    segments: list[list[Any]] = [[]]
    for item in beats:
        segments[-1].append(item)
        if item.payload.get("final"):
            segments.append([])
    for segment in filter(None, segments):
        numbers = [item.payload.get("beat") for item in segment]
        if numbers != list(range(1, len(segment) + 1)):
            problems.append(f"beats are numbered {numbers[:6]}, not 1 to {len(segment)}")
        times = [_moment(item.occurred_at_utc) for item in segment]
        for before, after, first, second in zip(
            times, times[1:], segment, segment[1:], strict=False
        ):
            if before and after and (after - before).total_seconds() > bound:
                problems.append(
                    f"no beat for {(after - before).total_seconds():.1f}s between sequences "
                    f"{first.sequence} and {second.sequence} (more than {bound:g}s)"
                )
    others = [
        item
        for item in context.telemetry.iter_events(context.run_id)
        if item.event_type != HEARTBEAT_EVENT
    ]
    last_beat = _moment(beats[-1].occurred_at_utc)
    last_other = _moment(others[-1].occurred_at_utc) if others else None
    finished = any(item.event_type in _TERMINAL for item in others)
    final = bool(beats[-1].payload.get("final"))
    if finished and not final:
        problems.append("the run finished but its beats did not end with a final beat")
    if not final and last_beat and last_other and (last_other - last_beat).total_seconds() > bound:
        problems.append(
            f"records continue {(last_other - last_beat).total_seconds():.1f}s after the last beat"
        )
    return [
        EvidenceFinding(
            check="heartbeat",
            ok=not problems,
            detail="; ".join(problems[:3])
            if problems
            else f"{len(beats)} beat(s), none more than {bound:g}s apart"
            + ("" if final else " (the run has not ended)"),
        )
    ]


def check_recording_complete(context: EvidenceContext) -> list[EvidenceFinding]:
    """Report the parts of the record the run itself said it could not write."""

    failed = _events(context, RECORDING_FAILED_EVENT)
    if not failed:
        return []
    shown = "; ".join(
        f"{item.payload.get('part')} ({item.payload.get('error_type')}: "
        f"{item.payload.get('error')})"
        for item in failed[:3]
    )
    more = f" (and {len(failed) - 3} more)" if len(failed) > 3 else ""
    return [
        EvidenceFinding(
            check="recording-complete",
            ok=False,
            detail=f"the run could not write {len(failed)} part(s) of its record: {shown}{more}",
        )
    ]


def check_sandbox_profile(context: EvidenceContext) -> list[EvidenceFinding]:
    declared = _events(context, SANDBOX_PROFILE_EVENT)
    allowed = {item.lower() for item in context.settings.allowed_sandbox_profile_sha256}
    if not declared:
        if context.settings.require_sandbox_profile or allowed:
            return [
                EvidenceFinding(
                    check="sandbox-profile",
                    ok=False,
                    detail="the run declared no sandbox profile",
                )
            ]
        return []
    problems: list[str] = []
    for item in declared:
        try:
            profile = SandboxProfile.model_validate(item.payload["profile"])
        except (KeyError, ValueError) as error:
            problems.append(f"event {item.sequence}: the profile cannot be read ({error})")
            continue
        if profile.digest != item.payload.get("profile_sha256"):
            problems.append(f"event {item.sequence}: the recorded digest is not the profile's")
        elif allowed and profile.digest not in allowed:
            problems.append(
                f"event {item.sequence}: profile {profile.digest[:12]} is not one of the "
                f"{len(allowed)} allowed"
            )
    return [
        EvidenceFinding(
            check="sandbox-profile",
            ok=not problems,
            detail="; ".join(problems[:3])
            if problems
            else f"{len(declared)} declaration(s)"
            + (", each an allowed profile" if allowed else " (no allowed profiles are set)"),
        )
    ]


def check_retention_minimum(context: EvidenceContext) -> list[EvidenceFinding]:
    from ..retention import read_tombstones

    minimum = context.settings.minimum_retention_seconds
    if minimum is None:
        return []
    young: list[str] = []
    stones = read_tombstones(context.run_root)
    for stone in stones:
        pruned, last = _moment(stone.pruned_at_utc), _moment(stone.last_event_at)
        if pruned and last and (pruned - last).total_seconds() < minimum:
            young.append(
                f'run "{stone.run_id}" was pruned {(pruned - last).total_seconds():.0f}s after '
                "its last event"
            )
    return [
        EvidenceFinding(
            check="retention-minimum",
            ok=not young,
            detail="; ".join(young[:3]) + f" (minimum {minimum:g}s)"
            if young
            else f"{len(stones)} tombstone(s), none for a run pruned within {minimum:g}s of its "
            "last event",
        )
    ]


def check_cosignatures(context: EvidenceContext) -> list[EvidenceFinding]:
    required = context.settings.required_cosignatures
    if required < 1:
        return []
    directory: Path | None = context.settings.cosignature_directory
    ring_file = context.settings.cosigner_keyring_file
    if directory is None or ring_file is None:
        return [
            EvidenceFinding(
                check="witness-cosignatures",
                ok=False,
                detail="required_cosignatures is set but cosignature_directory or "
                "cosigner_keyring_file is not, so no cosignature can be checked",
            )
        ]
    ring = KeyRing.from_file(ring_file)
    sink = FileCheckpointSink(directory)
    hashes = run_hashes(context.telemetry, context.audit, context.run_id)
    findings: list[EvidenceFinding] = []
    for store in STORES:
        name = tree_head_name(context.run_id, store)
        verdict = verify_cosignatures(name, sink.read_all(name), ring, hashes[store], required)
        findings.append(
            EvidenceFinding(
                check=f"witness-cosignatures-{store}", ok=verdict.ok, detail=verdict.detail
            )
        )
    return findings


def check_item_status(context: EvidenceContext) -> list[EvidenceFinding]:
    """The verdicts of a team: each one its closing entry counted is still here and unchanged."""

    events = _events(context, STATUS_EVENT, STATUS_CLOSED_EVENT)
    if not events:
        return []
    problems = status_problems(events)
    entries = sum(event.event_type == STATUS_EVENT for event in events)
    return [
        EvidenceFinding(
            check="item-status",
            ok=not problems,
            detail="; ".join(problems[:3])
            + (f" (and {len(problems) - 3} more)" if len(problems) > 3 else "")
            if problems
            else f"{entries} verdict(s), release(s) and withdrawal(s) are all present",
        )
    ]


CONTINUITY_CHECKS: tuple[Check, ...] = (
    check_item_status,
    check_write_ahead,
    check_heartbeat,
    check_recording_complete,
    check_sandbox_profile,
    check_retention_minimum,
    check_cosignatures,
    check_model_calls,
)
