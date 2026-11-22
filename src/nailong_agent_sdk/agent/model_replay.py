# Copyright (c) 2026 David Michael Indraputra

"""Serve a run's recorded model turns back, and measure how well a model reproduces them.

``ServedModel`` returns the recorded response for each turn and refuses when the request it is
given is not the recorded one, so a change in what the model is shown is caught where it happens.
``CutPointModel`` serves the turns before a cut from the record and hands the rest to a live
model. ``measure_fidelity`` gives a model each recorded request and counts how often it chooses
the recorded action; replay is only as faithful as that rate.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import Field

from ..foundations.contracts import AgentTurn, StrictModel
from ..foundations.errors import AgentSdkError
from ..foundations.hashing import canonical_hash
from ..foundations.proportions import wilson_interval
from ..observability.telemetry_store import TelemetryStore
from .model import AgentModel, ModelContext, ModelTurnResponse
from .model_recording import (
    MODEL_TURN_EVENT,
    ModelTurnEnvelope,
    ModelTurnStore,
    context_from_body,
    request_body,
    response_from_body,
    stable_digest,
)

REPLAY_DRIFT = "REPLAY_REQUEST_DRIFT"
REPLAY_EXHAUSTED = "REPLAY_EXHAUSTED"


@dataclass(frozen=True)
class RecordedTurn:
    envelope: ModelTurnEnvelope
    request: dict[str, Any]
    response: dict[str, Any]


def load_recorded_run(run_root: Path, run_id: str) -> list[RecordedTurn]:
    """The recorded turns of a run in the order the ledger recorded them, bodies verified."""

    envelopes = recorded_envelopes(run_root, run_id)
    store = ModelTurnStore(run_root, read_only=True)
    return [
        RecordedTurn(
            envelope=envelope,
            request=store.get(envelope.request_sha256),
            response=store.get(envelope.response_sha256),
        )
        for envelope in envelopes
    ]


def recorded_envelopes(run_root: Path, run_id: str) -> list[ModelTurnEnvelope]:
    database = run_root.resolve() / ".agent-telemetry" / "telemetry.sqlite3"
    if not database.is_file():
        return []
    telemetry = TelemetryStore(run_root.resolve(), read_only=True)
    try:
        return [
            ModelTurnEnvelope.model_validate(event.payload)
            for event in telemetry.iter_events(run_id, event_types={MODEL_TURN_EVENT})
        ]
    finally:
        telemetry.close()


def action_of(turn: AgentTurn) -> str:
    """What a turn does, as a digest: the calls it makes by tool and arguments, or its output.

    Call ids are left out because a model may number the same call differently.
    """

    body = turn.model_dump(mode="json")
    if body.get("type") == "tool-call":
        body = {"type": "tool-call", "calls": [_call(body["call"])]}
    elif body.get("type") == "tool-batch":
        body = {"type": "tool-batch", "calls": [_call(item) for item in body["calls"]]}
    return canonical_hash(body)


def _call(call: dict[str, Any]) -> dict[str, Any]:
    return {"name": call.get("name"), "arguments": call.get("arguments")}


def _turn_of(response: AgentTurn | ModelTurnResponse) -> AgentTurn:
    return response.turn if isinstance(response, ModelTurnResponse) else response


class ServedModel:
    """Returns the recorded response for each turn, in order, after checking the request."""

    def __init__(self, recorded: Sequence[RecordedTurn]) -> None:
        self._recorded = list(recorded)
        self.served = 0

    async def next_turn(self, context: ModelContext) -> AgentTurn | ModelTurnResponse:
        if self.served >= len(self._recorded):
            raise AgentSdkError(
                REPLAY_EXHAUSTED,
                f"The record holds {len(self._recorded)} turn(s) and the run asked for turn "
                f"{self.served + 1} (iteration {context.iteration}).",
                {"recorded": len(self._recorded), "asked": self.served + 1},
            )
        turn = self._recorded[self.served]
        found = stable_digest(request_body(context))
        if found != turn.envelope.request_stable_sha256:
            raise AgentSdkError(
                REPLAY_DRIFT,
                f"Turn {self.served + 1} (iteration {context.iteration}) was given a request "
                f"that differs from the recorded one: {found[:12]} instead of "
                f"{turn.envelope.request_stable_sha256[:12]}.",
                {
                    "turn": self.served + 1,
                    "recorded": turn.envelope.request_stable_sha256,
                    "found": found,
                },
            )
        self.served += 1
        return response_from_body(turn.response)


class CutPointModel:
    """Serves the turns before ``cut`` from the record and the rest from a live model.

    ``on_cut`` runs once, just before the first live turn, so a change to the world can be made
    exactly where the replay leaves the record. ``transform`` may change the context that first
    live turn is given.
    """

    def __init__(
        self,
        recorded: Sequence[RecordedTurn],
        live: AgentModel,
        cut: int,
        *,
        on_cut: Callable[[], None] | None = None,
        transform: Callable[[ModelContext], ModelContext] | None = None,
    ) -> None:
        if cut < 1 or cut > len(recorded) + 1:
            raise ValueError(
                f"cut must be between 1 and {len(recorded) + 1} for a record of "
                f"{len(recorded)} turn(s), got {cut}."
            )
        self._served = ServedModel(recorded[: cut - 1])
        self._live = live
        self._cut = cut
        self._on_cut = on_cut
        self._transform = transform
        self._left = False
        self.live_turns = 0
        self.divergence: AgentSdkError | None = None

    async def next_turn(self, context: ModelContext) -> AgentTurn | ModelTurnResponse:
        if self._served.served < self._cut - 1:
            try:
                return await self._served.next_turn(context)
            except AgentSdkError as error:
                self.divergence = error
                raise
        if not self._left:
            self._left = True
            if self._on_cut is not None:
                self._on_cut()
            if self._transform is not None:
                context = self._transform(context)
        self.live_turns += 1
        return await self._live.next_turn(context)


class TurnFidelity(StrictModel):
    turn: int = Field(ge=1)
    matches: int = Field(ge=0)
    repeats: int = Field(ge=1)


class FidelityReport(StrictModel):
    """How often a model chose the recorded action when given the recorded request."""

    run_id: str
    turns: int = Field(ge=0)
    repeats: int = Field(ge=1)
    matches: int = Field(ge=0)
    rate: float
    lower: float
    upper: float
    threshold: float
    passed: bool
    per_turn: list[TurnFidelity] = Field(default_factory=list)
    summary: str


async def measure_fidelity(
    run_id: str,
    recorded: Sequence[RecordedTurn],
    model: AgentModel,
    *,
    repeats: int = 3,
    threshold: float = 0.8,
) -> FidelityReport:
    """Give ``model`` each recorded request ``repeats`` times and count the recorded actions.

    The report passes when the lower bound of the 95% Wilson interval of the match rate is at
    least ``threshold``. A replay that fails this cannot be trusted to reproduce the original
    run, so a counterfactual drawn from it would not say anything about that run.
    """

    if repeats < 1:
        raise ValueError(f"repeats must be at least 1, got {repeats}.")
    if not 0 < threshold <= 1:
        raise ValueError(f"threshold must be in (0, 1], got {threshold}.")
    per_turn: list[TurnFidelity] = []
    for item in recorded:
        context = context_from_body(item.request)
        expected = action_of(_turn_of(response_from_body(item.response)))
        matches = 0
        for _ in range(repeats):
            produced = await model.next_turn(context)
            matches += action_of(_turn_of(produced)) == expected
        per_turn.append(TurnFidelity(turn=item.envelope.turn, matches=matches, repeats=repeats))
    total = len(recorded) * repeats
    hits = sum(item.matches for item in per_turn)
    lower, upper = wilson_interval(hits, total)
    rate = hits / total if total else 0.0
    passed = total > 0 and lower >= threshold
    return FidelityReport(
        run_id=run_id,
        turns=len(recorded),
        repeats=repeats,
        matches=hits,
        rate=rate,
        lower=lower,
        upper=upper,
        threshold=threshold,
        passed=passed,
        per_turn=per_turn,
        summary=(
            f'Run "{run_id}": the model chose the recorded action {hits} of {total} time(s) '
            f"({rate:.0%}; 95% interval {lower:.0%} to {upper:.0%}); "
            + (
                "replay is trusted."
                if passed
                else f"below the {threshold:.0%} bound, so replay is not trusted."
            )
        ),
    )
