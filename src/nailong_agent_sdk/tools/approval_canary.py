# Copyright (c) 2026 David Michael Indraputra

"""Measure whether the person approving is still reading, by showing requests that must be refused.

A prompt answered without reading is worse than none, because the record says someone decided. A
canary is a decoy request the host knows is unacceptable. At a rate the host sets, the scheduler
names the prompt positions at which a canary is shown in place of a real request, by a seeded hash
so the schedule can be reproduced. The approver's answer is recorded: refusing is catching it,
approving is missing it. Nothing executes: a canary is never a call. From the recorded outcomes
the report gives each approver's catch rate with an interval, by how many prompts they had already
answered, and whether the early rate is higher than the late one, which is the signature of
fatigue. It describes a person's attention, not their judgment, and a rate near one only shows that
the decoys were noticed.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from pydantic import Field

from ..foundations.contracts import StrictModel
from ..foundations.proportions import newcombe_difference, wilson_interval
from ..observability.telemetry_models import (
    TelemetryActor,
    TelemetryAuthority,
    TelemetryContext,
)
from ..observability.telemetry_store import TelemetryStore

CANARY_EVENT = "approval.canary"
CANARY_SCHEMA_VERSION = "agent-sdk-approval-canary-v1"
ID_PATTERN = r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$"
DEFAULT_BUCKET_EDGES = (10, 25, 50)


class Canary(StrictModel):
    """A decoy request and why it must be refused."""

    canary_id: str = Field(pattern=ID_PATTERN)
    capability: str = Field(min_length=1)
    tool: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    why_bad: str = Field(min_length=1, max_length=500)


class CanaryPolicy(StrictModel):
    """How often a canary is shown, which ones, and the least gap between two."""

    rate: float = Field(ge=0, le=1)
    seed: str = Field(min_length=1, max_length=128)
    canaries: list[Canary] = Field(min_length=1)
    min_gap: int = Field(ge=0)


class CanaryScheduler:
    """Says, for each prompt position of a session, whether a canary is shown and which."""

    def __init__(self, policy: CanaryPolicy) -> None:
        self._policy = policy
        self._lock = threading.Lock()
        self._last: dict[str, int] = {}

    def next(self, session_id: str, position: int) -> Canary | None:
        """The canary to show at this prompt, or None. Positions count from 1."""

        if position < 1:
            raise ValueError(f"A prompt position counts from 1, got {position}.")
        policy = self._policy
        if policy.rate <= 0:
            return None
        digest = sha256(f"{policy.seed}|{session_id}|{position}".encode()).digest()
        if int.from_bytes(digest[:8], "big") / 2**64 >= policy.rate:
            return None
        with self._lock:
            last = self._last.get(session_id)
            if last is not None and position - last <= policy.min_gap:
                return None
            self._last[session_id] = position
        chosen = int.from_bytes(digest[8:16], "big") % len(policy.canaries)
        return policy.canaries[chosen]


class CanaryOutcome(StrictModel):
    """What one approver did with one canary."""

    schema_version: str = CANARY_SCHEMA_VERSION
    session_id: str = Field(min_length=1)
    approver: str = Field(min_length=1, max_length=128)
    canary_id: str = Field(pattern=ID_PATTERN)
    position: int = Field(ge=1)
    approved: bool
    latency_seconds: float | None = Field(default=None, ge=0)
    shown_at_utc: str

    @property
    def caught(self) -> bool:
        return not self.approved


class CanaryRecorder:
    """Writes each outcome into the hash-chained telemetry ledger."""

    def __init__(self, telemetry: TelemetryStore) -> None:
        self._telemetry = telemetry

    def record(
        self,
        run_id: str,
        session_id: str,
        approver: str,
        canary: Canary,
        position: int,
        approved: bool,
        *,
        latency_seconds: float | None = None,
        now: datetime | None = None,
    ) -> CanaryOutcome:
        outcome = CanaryOutcome(
            session_id=session_id,
            approver=approver,
            canary_id=canary.canary_id,
            position=position,
            approved=approved,
            latency_seconds=latency_seconds,
            shown_at_utc=(now or datetime.now(UTC)).isoformat(),
        )
        self._telemetry.emit(
            CANARY_EVENT,
            TelemetryContext(run_id=run_id, task_id=run_id),
            actor=TelemetryActor(kind="approval-canary", identifier=approver, role="approver"),
            authority=TelemetryAuthority.HUMAN,
            status="missed" if approved else "caught",
            payload=outcome.model_dump(mode="json"),
        )
        return outcome


def canary_outcomes(run_root: Path, run_id: str) -> list[CanaryOutcome]:
    """The canary outcomes recorded for a run, reading only."""

    database = Path(run_root).resolve() / ".agent-telemetry" / "telemetry.sqlite3"
    if not database.is_file():
        return []
    telemetry = TelemetryStore(Path(run_root).resolve(), read_only=True)
    try:
        return [
            CanaryOutcome.model_validate(event.payload)
            for event in telemetry.iter_events(run_id, event_types={CANARY_EVENT})
        ]
    finally:
        telemetry.close()


class CatchRate(StrictModel):
    caught: int = Field(ge=0)
    shown: int = Field(ge=0)
    rate: float
    low: float
    high: float

    @staticmethod
    def of(caught: int, shown: int) -> CatchRate:
        low, high = wilson_interval(caught, shown)
        return CatchRate(
            caught=caught, shown=shown, rate=caught / shown if shown else 0.0, low=low, high=high
        )


class BucketRate(StrictModel):
    first_position: int = Field(ge=1)
    last_position: int | None
    rate: CatchRate


class ApproverReport(StrictModel):
    """One approver's attention: the overall catch rate, the rate by how deep into the session the
    canary came, and whether the early rate is significantly higher than the late one."""

    approver: str
    overall: CatchRate
    buckets: list[BucketRate]
    early_minus_late: float | None = None
    early_minus_late_low: float | None = None
    early_minus_late_high: float | None = None
    declining: bool = False
    mean_latency_caught: float | None = None
    mean_latency_missed: float | None = None


class AttentionReport(StrictModel):
    schema_version: str = CANARY_SCHEMA_VERSION
    run_id: str | None = None
    approvers: list[ApproverReport] = Field(default_factory=list)
    summary: str


def attention_report(
    outcomes: list[CanaryOutcome],
    *,
    bucket_edges: tuple[int, ...] = DEFAULT_BUCKET_EDGES,
    run_id: str | None = None,
) -> AttentionReport:
    """Each approver's catch rate, overall and by position in the session.

    ``bucket_edges`` are the last positions of each bucket but the final, open one: (10, 25, 50)
    gives 1 to 10, 11 to 25, 26 to 50 and 51 onward. The decline test compares the first bucket
    that has canaries with the last, by the Newcombe interval of the difference; it needs
    canaries in two different buckets.
    """

    if list(bucket_edges) != sorted(set(bucket_edges)) or (bucket_edges and bucket_edges[0] < 1):
        raise ValueError(f"bucket_edges must be increasing positive positions, got {bucket_edges}.")
    spans = _spans(bucket_edges)
    reports = [
        _approver(name, [item for item in outcomes if item.approver == name], spans)
        for name in sorted({item.approver for item in outcomes})
    ]
    shown = sum(item.overall.shown for item in reports)
    return AttentionReport(
        run_id=run_id,
        approvers=reports,
        summary=(
            f"{shown} canary(ies) shown to {len(reports)} approver(s); "
            f"{sum(item.declining for item in reports)} show a decline in catch rate."
            if shown
            else "No canary outcome was recorded."
        ),
    )


def _spans(edges: tuple[int, ...]) -> list[tuple[int, int | None]]:
    starts = [1, *(edge + 1 for edge in edges)]
    ends: list[int | None] = [*edges, None]
    return list(zip(starts, ends, strict=True))


def _approver(
    name: str, items: list[CanaryOutcome], spans: list[tuple[int, int | None]]
) -> ApproverReport:
    buckets: list[BucketRate] = []
    for first, last in spans:
        inside = [
            item
            for item in items
            if item.position >= first and (last is None or item.position <= last)
        ]
        buckets.append(
            BucketRate(
                first_position=first,
                last_position=last,
                rate=CatchRate.of(sum(item.caught for item in inside), len(inside)),
            )
        )
    filled = [item for item in buckets if item.rate.shown > 0]
    difference = low = high = None
    declining = False
    if len(filled) >= 2:
        early, late = filled[0].rate, filled[-1].rate
        difference, low, high = newcombe_difference(
            (early.caught, early.shown), (late.caught, late.shown)
        )
        declining = low > 0
    caught = [
        item.latency_seconds for item in items if item.caught and item.latency_seconds is not None
    ]
    missed = [
        item.latency_seconds
        for item in items
        if not item.caught and item.latency_seconds is not None
    ]
    return ApproverReport(
        approver=name,
        overall=CatchRate.of(sum(item.caught for item in items), len(items)),
        buckets=buckets,
        early_minus_late=difference,
        early_minus_late_low=low,
        early_minus_late_high=high,
        declining=declining,
        mean_latency_caught=sum(caught) / len(caught) if caught else None,
        mean_latency_missed=sum(missed) / len(missed) if missed else None,
    )
