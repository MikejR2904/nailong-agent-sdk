# Copyright (c) 2026 David Michael Indraputra

"""Remove the reasoning bodies of a finished run that nothing is likely to need, and say so.

Reasoning is the largest thing the model-turn record keeps that no check reads. The rule follows
how observability systems keep traces: decide once the whole run is known, keep what a person
debugging would ask for, drop the rest. A run that did not finish cleanly keeps all of its
reasoning. For a run that did, a turn keeps its reasoning when it is among the first or last turns,
issued a declaration, issued a call that failed or left no result, or issued a call an approval was
recorded for. Other turns lose the body.

Nothing is summarised: there is no evidence that a summary keeps what debugging needs, and the
excerpt kept is the opening of the text, chosen by a fixed rule. Each removal is first written to
the telemetry ledger as ``model.reasoning-pruned``, naming the digest, kind and length of what is
removed, so the chain and its checkpoints show it and ``verify-model-record`` can tell a pruned
body from a missing or tampered one. A dry run, the default, changes nothing.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import Field

from ..agent.model_recording import (
    REASONING_PRUNED_EVENT,
    ModelTurnEnvelope,
    ModelTurnStore,
    ReasoningPruned,
)
from ..agent.model_replay import recorded_envelopes, recorded_prunes
from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_hash
from ..memory.context_projection import FileToolResultJournal
from ..observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from ..observability.telemetry_store import TelemetryStore
from .attribute_lineage import _entries
from .decision_records import approval_records
from .diagnose import diagnose_run
from .model_record import verify_model_record
from .reasoning_trace import MAX_REF_EXCERPT_CHARS, excerpt_of

REASONING_RETENTION_SCHEMA_VERSION = "agent-sdk-reasoning-retention-v1"
DEFAULT_KEEP_TOOLS = ("declare_decision", "declare_support")


class ReasoningRetentionPolicy(StrictModel):
    """Which turns of a finished run keep their reasoning.

    ``older_than_seconds`` is the idle time since the run's last telemetry event below which the
    run is left alone. ``keep_first_turns`` and ``keep_last_turns`` protect the turns at either
    end. ``keep_tools`` names the tools whose calls make their turn worth keeping (by default the
    declaration tools). ``keep_failed_runs`` keeps every turn of a run that did not finish
    cleanly. ``excerpt_chars`` bounds the opening kept in the ledger for each removal.
    """

    older_than_seconds: float = Field(default=0.0, ge=0, le=3_153_600_000)
    keep_first_turns: int = Field(default=0, ge=0, le=10_000)
    keep_last_turns: int = Field(default=1, ge=0, le=10_000)
    keep_tools: list[str] = Field(default_factory=lambda: list(DEFAULT_KEEP_TOOLS), max_length=200)
    keep_failed_runs: bool = True
    excerpt_chars: int = Field(default=MAX_REF_EXCERPT_CHARS, ge=0, le=4_000)

    @property
    def digest(self) -> str:
        return canonical_hash(self.model_dump(mode="json"))


class KeptTurn(StrictModel):
    turn: int = Field(ge=1)
    reasons: list[str]


class PrunedTurn(StrictModel):
    turn: int = Field(ge=1)
    sha256: str
    kind: str
    chars: int = Field(ge=0)
    bytes_freed: int = Field(ge=0)
    excerpt: str | None = None


class ReasoningRetentionReport(StrictModel):
    schema_version: str = REASONING_RETENTION_SCHEMA_VERSION
    run_id: str
    applied: bool
    policy_sha256: str
    skipped_because: str | None = None
    kept: list[KeptTurn] = Field(default_factory=list)
    pruned: list[PrunedTurn] = Field(default_factory=list)
    already_pruned: list[int] = Field(default_factory=list)
    bytes_freed: int = Field(default=0, ge=0)
    summary: str


def prune_reasoning(
    run_root: Path,
    run_id: str,
    policy: ReasoningRetentionPolicy | None = None,
    *,
    apply: bool = False,
    now: datetime | None = None,
) -> ReasoningRetentionReport:
    """Decide which reasoning bodies of a run to remove and, with ``apply``, remove them.

    The run is left alone when it has no recorded turns, when its model record is not intact (the
    evidence is not thinned out of a record that already fails), when it did not finish cleanly
    and the policy keeps failed runs, or when it is not yet old enough.
    """

    chosen = policy or ReasoningRetentionPolicy()
    digest = chosen.digest
    envelopes = recorded_envelopes(run_root, run_id)
    reason = _skip_reason(run_root, run_id, chosen, envelopes, now)
    if reason is not None:
        return _report(run_id, False, digest, reason, [], [], [])
    store = ModelTurnStore(run_root, read_only=not apply)
    prunes = recorded_prunes(run_root, run_id)
    keeps = _keep_reasons(run_root, run_id, chosen, envelopes, store)
    kept: list[KeptTurn] = []
    already: list[int] = []
    candidates: list[ModelTurnEnvelope] = []
    for envelope in envelopes:
        if envelope.reasoning_sha256 is None:
            continue
        if not store.has(envelope.reasoning_sha256):
            if envelope.turn in prunes:
                already.append(envelope.turn)
            continue
        reasons = keeps.get(envelope.turn, [])
        if reasons:
            kept.append(KeptTurn(turn=envelope.turn, reasons=reasons))
        else:
            candidates.append(envelope)
    held = {item.reasoning_sha256 for item in envelopes if item.turn in {k.turn for k in kept}}
    pruned: list[PrunedTurn] = []
    for envelope in candidates:
        if envelope.reasoning_sha256 in held:
            kept.append(
                KeptTurn(turn=envelope.turn, reasons=["its body is shared with a kept turn"])
            )
            continue
        pruned.append(_removal(store, envelope, chosen.excerpt_chars))
    kept.sort(key=lambda item: item.turn)
    if apply and pruned:
        _apply(run_root, run_id, store, pruned, digest)
    return _report(run_id, apply, digest, None, kept, pruned, already)


def _skip_reason(
    run_root: Path,
    run_id: str,
    policy: ReasoningRetentionPolicy,
    envelopes: list[ModelTurnEnvelope],
    now: datetime | None,
) -> str | None:
    if not envelopes:
        return "no model turn was recorded for this run"
    record = verify_model_record(run_root, run_id)
    if not record.ok:
        return (
            "the model record does not verify, so nothing is removed from it: "
            f"{record.problems[0].detail if record.problems else record.summary}"
        )
    if policy.keep_failed_runs and not diagnose_run(run_root, run_id).ok:
        return "the run did not finish cleanly and the policy keeps the reasoning of failed runs"
    if policy.older_than_seconds > 0:
        idle = _idle_seconds(run_root, run_id, now)
        if idle is None or idle < policy.older_than_seconds:
            seen = "unknown" if idle is None else f"{idle:.0f} s"
            return (
                f"the run is not old enough: idle {seen}, the policy needs "
                f"{policy.older_than_seconds:.0f} s"
            )
    return None


def _idle_seconds(run_root: Path, run_id: str, now: datetime | None) -> float | None:
    telemetry = TelemetryStore(run_root.resolve(), read_only=True)
    try:
        last = telemetry.run_snapshot_sequence(run_id)
        for event in telemetry.iter_events(run_id, after_sequence=max(last - 1, 0)):
            latest = datetime.fromisoformat(event.occurred_at_utc)
            return ((now or datetime.now(UTC)) - latest).total_seconds()
    finally:
        telemetry.close()
    return None


def _keep_reasons(
    run_root: Path,
    run_id: str,
    policy: ReasoningRetentionPolicy,
    envelopes: list[ModelTurnEnvelope],
    store: ModelTurnStore,
) -> dict[int, list[str]]:
    journal = (
        FileToolResultJournal(run_root, read_only=True)
        if (run_root / ".agent-tool-results").is_dir()
        else None
    )
    outcomes = (
        {}
        if journal is None
        else {item.call_id: item.succeeded for item in _entries(journal, run_id)}
    )
    approved = {
        item.tool_call_id for item in approval_records(run_root, run_id) if item.tool_call_id
    }
    tools = set(policy.keep_tools)
    keeps: dict[int, list[str]] = {}
    last = len(envelopes)
    for index, envelope in enumerate(envelopes, start=1):
        reasons: list[str] = []
        if index <= policy.keep_first_turns:
            reasons.append("one of the first turns")
        if index > last - policy.keep_last_turns:
            reasons.append("one of the last turns")
        for call_id, name in _calls(store, envelope):
            if name in tools:
                reasons.append(f"issued a {name} call")
            if call_id not in outcomes:
                reasons.append(f"call {call_id} left no recorded result")
            elif not outcomes[call_id]:
                reasons.append(f"call {call_id} did not succeed")
            if call_id in approved:
                reasons.append(f"call {call_id} has an approval record")
        if reasons:
            keeps[envelope.turn] = list(dict.fromkeys(reasons))
    return keeps


def _calls(store: ModelTurnStore, envelope: ModelTurnEnvelope) -> list[tuple[str, str]]:
    try:
        response = store.get(envelope.response_sha256)
    except ValueError:
        return []
    turn = response.get("turn") if isinstance(response, dict) else None
    if not isinstance(turn, dict):
        return []
    items = [turn["call"]] if isinstance(turn.get("call"), dict) else turn.get("calls") or []
    return [
        (item["id"], str(item.get("name")))
        for item in items
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    ]


def _removal(store: ModelTurnStore, envelope: ModelTurnEnvelope, excerpt_chars: int) -> PrunedTurn:
    assert envelope.reasoning_sha256 is not None
    body = store.get(envelope.reasoning_sha256)
    text = str(body.get("text", ""))
    excerpt = excerpt_of(text, [], excerpt_chars)[0] if text and excerpt_chars else None
    return PrunedTurn(
        turn=envelope.turn,
        sha256=envelope.reasoning_sha256,
        kind=str(body.get("kind", "reported")),
        chars=len(text),
        bytes_freed=store.size(envelope.reasoning_sha256),
        excerpt=excerpt,
    )


def _apply(
    run_root: Path,
    run_id: str,
    store: ModelTurnStore,
    pruned: list[PrunedTurn],
    policy_digest: str,
) -> None:
    telemetry = TelemetryStore(run_root.resolve())
    try:
        for item in pruned:
            record: dict[str, Any] = ReasoningPruned(
                run_id=run_id,
                turn=item.turn,
                reasoning_sha256=item.sha256,
                reasoning_kind="opaque" if item.kind == "opaque" else "reported",
                reasoning_chars=item.chars,
                excerpt=item.excerpt,
                bytes_freed=item.bytes_freed,
                policy_sha256=policy_digest,
            ).model_dump(mode="json")
            telemetry.emit(
                REASONING_PRUNED_EVENT,
                TelemetryContext(run_id=run_id, task_id=run_id),
                actor=TelemetryActor(
                    kind="system", identifier="reasoning-retention", role="retention"
                ),
                authority=TelemetryAuthority.SYSTEM,
                status="pruned",
                payload=record,
            )
            store.remove(item.sha256)
    finally:
        telemetry.close()


def _report(
    run_id: str,
    applied: bool,
    digest: str,
    skipped: str | None,
    kept: list[KeptTurn],
    pruned: list[PrunedTurn],
    already: list[int],
) -> ReasoningRetentionReport:
    freed = sum(item.bytes_freed for item in pruned)
    if skipped is not None:
        summary = f'Run "{run_id}": nothing pruned, because {skipped}.'
    else:
        verb = "pruned" if applied else "would prune"
        summary = (
            f'Run "{run_id}": {verb} the reasoning of {len(pruned)} turn(s), freeing {freed} '
            f"byte(s); {len(kept)} turn(s) keep theirs"
            f"{f', {len(already)} were pruned before' if already else ''}."
        )
    return ReasoningRetentionReport(
        run_id=run_id,
        applied=applied and skipped is None,
        policy_sha256=digest,
        skipped_because=skipped,
        kept=kept,
        pruned=pruned,
        already_pruned=already,
        bytes_freed=freed,
        summary=summary,
    )
